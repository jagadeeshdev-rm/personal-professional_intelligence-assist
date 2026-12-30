import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { ApiError, api } from '../shared/api'

type Card =
  | { type: 'task_created' | 'routine_created' | 'task_updated' | 'routine_updated' | 'task_completed' | 'routine_completed' | 'task_deleted' | 'routine_deleted'; id: number; title: string; undo?: string; undone?: boolean }
type Candidates = { document: string; items: { title: string; quote: string }[]; accepted: number[] }
type Meta = {
  cards?: Card[]; citations?: { document: string; quote: string }[]; navigate?: string; panel?: string
  candidates?: Candidates; grounded?: string; suggestions?: string[]
}
type Msg = { id: number | string; role: 'user' | 'assistant'; text: string; meta?: Meta }
type Conv = { id: number; title: string; updated_at: string }
type Doc = { id: number; name: string; kind: string; chars: number }
type Mode = 'workspace' | 'public'
type Tab = 'chat' | 'history' | 'docs'

// Web Speech API (Chrome/Edge/Safari). Not in TS lib types.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const SR: any = typeof window !== 'undefined' ? (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition : null

const CARD_LABEL: Record<Card['type'], string> = {
  task_created: '✓ Task added to your dashboard', routine_created: '✓ Routine added to your dashboard',
  task_updated: '✎ Task updated', routine_updated: '✎ Routine updated',
  task_completed: '✓ Task marked done', routine_completed: '✓ Routine done for today',
  task_deleted: '🗑 Task deleted', routine_deleted: '🗑 Routine deleted',
}
const EXAMPLES_WS = ['add task buy groceries tomorrow at 5pm', 'create routine morning walk every day at 6am', "what's due today?", 'rename task buy groceries to buy fruit', 'delete task buy fruit', 'open calendar']
const EXAMPLES_PUBLIC = ['What is Falcon Intelligence?', 'Can my manager see my personal data?', 'How do I create an account?']

export function Chatbot({ mode }: { mode: Mode }) {
  const [open, setOpen] = useState(false)
  const [tab, setTab] = useState<Tab>('chat')
  const [msgs, setMsgs] = useState<Msg[]>([])
  const [cid, setCid] = useState<number | null>(null)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [listening, setListening] = useState(false)
  const [speak, setSpeak] = useState(() => localStorage.getItem('falcon.speak') === 'on') // off unless the user turns it on
  const fileRef = useRef<HTMLInputElement>(null)
  const silence = useRef<ReturnType<typeof setTimeout> | null>(null)
  const [convs, setConvs] = useState<Conv[]>([])
  const [docs, setDocs] = useState<Doc[]>([])
  const [note, setNote] = useState('')
  const endRef = useRef<HTMLDivElement>(null)
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const recRef = useRef<any>(null)
  const nav = useNavigate()
  const qc = useQueryClient()
  const ws = mode === 'workspace'

  // Closing the assistant silences it immediately: speech out and mic in.
  useEffect(() => {
    if (open) return
    if (window.speechSynthesis?.speaking && spoken.current) resume.current = spoken.current.text.slice(spoken.current.pos).trim()
    window.speechSynthesis?.cancel()
    if (silence.current) clearTimeout(silence.current)
    const r = recRef.current; recRef.current = null; r?.abort?.(); setListening(false)
  }, [open])
  useEffect(() => { endRef.current?.scrollIntoView({ behavior: 'smooth' }) }, [msgs, open, tab])
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    window.addEventListener('keydown', onKey); return () => window.removeEventListener('keydown', onKey)
  }, [open])

  const openRef = useRef(false)
  const spoken = useRef<{ text: string; pos: number } | null>(null) // what is being read and how far it got
  const resume = useRef('') // the unread rest, kept while the assistant is closed
  useEffect(() => { openRef.current = open }, [open])
  const say = (t: string, force = false) => {
    if (!openRef.current || (!speak && !force) || !('speechSynthesis' in window)) return
    const clean = t.replace(/[“”"]/g, '').replace(/[•*_`#]/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 600)
    if (!clean) return
    const u = new SpeechSynthesisUtterance(clean)
    spoken.current = { text: clean, pos: 0 }
    u.onboundary = (e) => { if (spoken.current?.text === clean) spoken.current.pos = e.charIndex }
    u.onend = () => { if (spoken.current?.text === clean) spoken.current = null } // finished: nothing to resume
    window.speechSynthesis.cancel(); window.speechSynthesis.speak(u)
  }
  // Reopening continues reading from where closing cut it off.
  useEffect(() => {
    if (!open || !resume.current) return
    const rest = resume.current; resume.current = ''
    const t = setTimeout(() => say(rest, true), 250)
    return () => clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])
  const toggleSpeak = () => {
    const next = !speak; setSpeak(next); localStorage.setItem('falcon.speak', next ? 'on' : 'off')
    if (!next) window.speechSynthesis?.cancel()
  }

  const loadConvs = useCallback(async () => { if (ws) setConvs(await api<Conv[]>('/assistant/conversations/')) }, [ws])
  const loadDocs = useCallback(async () => { if (ws) setDocs(await api<Doc[]>('/assistant/documents/')) }, [ws])
  useEffect(() => { if (open && ws && tab === 'history') void loadConvs(); if (open && ws && tab === 'docs') void loadDocs() }, [open, tab, ws, loadConvs, loadDocs])

  const send = async (raw: string) => {
    const t = raw.trim(); if (!t || busy) return
    setText(''); setBusy(true); setNote('')
    setMsgs((m) => [...m, { id: `u${Date.now()}`, role: 'user', text: t }])
    try {
      if (!ws) {
        const r = await api<{ text: string; suggestions: string[] }>('/public/assistant/', { method: 'POST', json: { text: t } })
        setMsgs((m) => [...m, { id: `a${Date.now()}`, role: 'assistant', text: r.text, meta: { suggestions: r.suggestions } }]); say(r.text)
      } else {
        const r = await api<{ conversation_id: number; reply: Msg }>('/assistant/chat/', { method: 'POST', json: { text: t, ...(cid ? { conversation_id: cid } : {}) } })
        setCid(r.conversation_id); setMsgs((m) => [...m, r.reply]); say(r.reply.text)
        const meta = r.reply.meta
        if (meta?.cards?.length) void qc.invalidateQueries({ queryKey: ['personal'] })
        if (meta?.panel === 'documents') setTab('docs')
        if (meta?.navigate) { nav(meta.navigate); if (window.innerWidth < 640) setOpen(false) }
      }
    } catch (e) {
      const m = e instanceof ApiError ? (e.status === 429 ? 'Too many messages. Wait a moment.' : e.status === 403 ? 'Your session ended. Sign in again.' : String(e.body.detail ?? 'Something went wrong.')) : 'Cannot reach the server.'
      setMsgs((x) => [...x, { id: `e${Date.now()}`, role: 'assistant', text: m }])
    } finally { setBusy(false) }
  }

  const SILENCE_MS = 2000 // the mic stays on until you have been quiet for 2 seconds
  const mic = () => {
    if (!SR) { setNote('Voice input is not supported in this browser. Use Chrome or Edge.'); return }
    if (listening) { recRef.current?.stop(); return }
    const r = new SR(); r.lang = navigator.language || 'en-US'; r.interimResults = true; r.continuous = true
    let heard = ''
    const armSilence = () => { if (silence.current) clearTimeout(silence.current); silence.current = setTimeout(() => r.stop(), SILENCE_MS) }
    r.onresult = (ev: { results: ArrayLike<{ 0: { transcript: string } }> }) => {
      heard = Array.from(ev.results).map((x) => x[0].transcript).join(' ').trim()
      setText(heard); armSilence()
    }
    r.onerror = (e: { error?: string }) => {
      if (e.error === 'no-speech') return // keep waiting; the silence timer ends the session
      setNote(e.error === 'not-allowed' ? 'Microphone blocked. Allow it in the address bar.' : 'Could not hear you. Check the microphone.')
      r.stop()
    }
    r.onend = () => { if (silence.current) clearTimeout(silence.current); setListening(false); if (heard && recRef.current === r) void send(heard) }
    recRef.current = r; setListening(true); setNote('Listening… stops after 2 seconds of silence.'); armSilence(); r.start()
  }
  useEffect(() => () => { window.speechSynthesis?.cancel(); if (silence.current) clearTimeout(silence.current); recRef.current?.abort?.() }, [])

  const undo = async (mi: number, ci: number, c: Card) => {
    if (!c.undo) return
    try {
      await api(c.undo, { method: 'DELETE' }); void qc.invalidateQueries({ queryKey: ['personal'] })
      setMsgs((m) => m.map((x, i) => i !== mi ? x : { ...x, meta: { ...x.meta, cards: x.meta?.cards?.map((k, j) => j === ci ? { ...k, undone: true } : k) } }))
    } catch { setNote('Could not undo.') }
  }
  const accept = async (mi: number, m: Msg, picked: number[]) => {
    if (!picked.length || typeof m.id !== 'number') return
    try {
      const r = await api<{ created: unknown[]; accepted: number[] }>(`/assistant/messages/${m.id}/accept/`, { method: 'POST', json: { indices: picked } })
      void qc.invalidateQueries({ queryKey: ['personal'] })
      setMsgs((x) => x.map((k, i) => i !== mi || !k.meta?.candidates ? k : { ...k, meta: { ...k.meta, candidates: { ...k.meta.candidates, accepted: r.accepted } } }))
      setNote(`Added ${r.created.length} task(s) to your dashboard.`)
    } catch { setNote('Could not add tasks.') }
  }

  const openConv = async (id: number) => {
    const c = await api<{ id: number; messages: Msg[] }>(`/assistant/conversations/${id}/`); setCid(c.id); setMsgs(c.messages); setTab('chat')
  }
  const delConv = async (id: number) => { await api(`/assistant/conversations/${id}/`, { method: 'DELETE' }); if (id === cid) { setCid(null); setMsgs([]) } void loadConvs() }
  const newChat = () => { setCid(null); setMsgs([]); setTab('chat'); setNote('') }
  const upload = async (f: File | undefined) => {
    if (!f) return
    const fd = new FormData(); fd.append('file', f); setNote('Uploading…')
    try {
      const csrf = document.cookie.match(/csrftoken=([^;]+)/)?.[1] ?? ''
      const res = await fetch('/api/v1/assistant/documents/', { method: 'POST', body: fd, credentials: 'include', headers: { 'X-CSRFToken': csrf } })
      const body = await res.json().catch(() => ({}))
      setNote(res.ok ? `Added “${body.name}”. Ask me about it.` : String(body.detail ?? 'Upload failed.')); void loadDocs()
      if (res.ok) setMsgs((m) => [...m, { id: `d${Date.now()}`, role: 'assistant', text: `Got “${body.name}”. Ask me anything about it, or say “create tasks from my document”.` }])
    } catch { setNote('Upload failed.') }
  }
  const delDoc = async (id: number) => { await api(`/assistant/documents/${id}/`, { method: 'DELETE' }); void loadDocs() }

  const examples = ws ? EXAMPLES_WS : EXAMPLES_PUBLIC
  const lastSuggest = msgs.length ? msgs[msgs.length - 1].meta?.suggestions : undefined

  return (
    <>
      {!open && (
        <button aria-label="Open Falcon assistant" onClick={() => setOpen(true)}
          className="fixed right-4 bottom-4 z-50 h-16 w-16 overflow-hidden rounded-full border-2 border-violet-400 bg-white shadow-[0_0_24px_rgba(139,92,246,0.55)] transition hover:scale-105 focus:ring-4 focus:ring-sky-300 focus:outline-none">
          <img src="/falcon-icon.webp" alt="" className="h-full w-full object-cover" />
        </button>
      )}
      {open && (
        <section role="dialog" aria-label="Falcon assistant"
          className="fixed inset-0 z-50 flex flex-col bg-white shadow-2xl sm:inset-auto sm:right-4 sm:bottom-4 sm:h-[640px] sm:max-h-[calc(100vh-2rem)] sm:w-[400px] sm:rounded-2xl sm:border sm:border-slate-200">
          <header className="flex items-center gap-3 bg-gradient-to-r from-slate-950 via-indigo-950 to-slate-900 px-4 py-3 text-white sm:rounded-t-2xl">
            <img src="/falcon-icon.webp" alt="" className="h-10 w-10 rounded-full border border-violet-300 bg-white object-cover" />
            <div className="min-w-0 flex-1 leading-tight"><p className="font-semibold">Falcon Assistant</p></div>
            {ws && <button aria-label="New chat" title="New chat" onClick={newChat} className="rounded-lg px-2 py-1 text-lg hover:bg-white/10">＋</button>}
            {ws && <button aria-label="Chat history" title="History" aria-pressed={tab === 'history'} onClick={() => setTab(tab === 'history' ? 'chat' : 'history')} className={`rounded-lg px-2 py-1 hover:bg-white/10 ${tab === 'history' ? 'bg-white/15 text-amber-300' : 'text-slate-200'}`}>🕘</button>}
            <button aria-label={speak ? 'Turn voice replies off' : 'Turn voice replies on'} title={speak ? 'Voice replies on' : 'Voice replies off'} aria-pressed={speak} onClick={toggleSpeak} className={`rounded-lg px-2 py-1 hover:bg-white/10 ${speak ? 'text-amber-300' : 'text-slate-400'}`}>{speak ? '🔊' : '🔇'}</button>
            <button aria-label="Close assistant" onClick={() => setOpen(false)} className="rounded-lg px-2 py-1 text-lg hover:bg-white/10">✕</button>
          </header>
          {tab === 'chat' && (<>
            <div className="flex-1 space-y-3 overflow-y-auto bg-slate-50 p-3" aria-live="polite">
              {msgs.length === 0 && (
                <div className="space-y-2 text-sm text-slate-600">
                  {!ws && <p>Hi! Ask me about Falcon Intelligence.</p>}
                  <div className="flex flex-wrap gap-2">{examples.map((e) => <button key={e} onClick={() => void send(e)} className="rounded-full border border-indigo-200 bg-white px-3 py-1 text-xs text-indigo-700 hover:bg-indigo-50">{e}</button>)}</div>
                </div>
              )}
              {msgs.map((m, mi) => (
                <div key={m.id} className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                  <div className={`max-w-[88%] whitespace-pre-wrap rounded-2xl px-3 py-2 text-sm ${m.role === 'user' ? 'bg-indigo-600 text-white' : 'border border-slate-200 bg-white text-slate-800'}`}>
                    {m.text}
                    {m.role === 'assistant' && 'speechSynthesis' in window && <button aria-label="Read this aloud" title="Read aloud" onClick={() => say(m.text, true)} className="ml-2 align-middle text-xs text-slate-400 hover:text-indigo-600">🔊</button>}
                    {m.meta?.cards?.map((c, ci) => (
                      <div key={ci} className="mt-2 rounded-lg border border-emerald-200 bg-emerald-50 p-2 text-emerald-900">
                        <p className="text-xs font-medium">{c.undone ? 'Removed' : CARD_LABEL[c.type]}</p>
                        <p className="font-medium">{c.title}</p>
                        {!c.undone && !c.type.endsWith('deleted') && <div className="mt-1 flex gap-3 text-xs">
                          <button className="underline" onClick={() => { nav(c.type.startsWith('task') ? '/personal/tasks' : '/personal/routines'); if (window.innerWidth < 640) setOpen(false) }}>Open</button>
                          {c.undo && <button className="underline" onClick={() => void undo(mi, ci, c)}>Undo</button>}</div>}
                      </div>
                    ))}
                    {m.meta?.candidates && <Candidates c={m.meta.candidates} onAdd={(p) => void accept(mi, m, p)} />}
                    {m.meta?.citations?.length ? (
                      <div className="mt-2 border-t border-slate-200 pt-1 text-xs text-slate-500">
                        {m.meta.citations.slice(0, 2).map((c, i) => <p key={i}>📄 {c.document}: “{c.quote.slice(0, 160)}”</p>)}
                      </div>) : null}
                  </div>
                </div>
              ))}
              {busy && <p className="text-xs text-slate-400">Thinking…</p>}
              {!busy && lastSuggest && lastSuggest.length > 0 && <div className="flex flex-wrap gap-2">{lastSuggest.map((s) => <button key={s} onClick={() => void send(s)} className="rounded-full border border-indigo-200 bg-white px-3 py-1 text-xs text-indigo-700">{s}</button>)}</div>}
              <div ref={endRef} />
            </div>
            {note && <p role="status" className="bg-amber-50 px-3 py-1 text-xs text-amber-900">{note}</p>}
            <form className="flex items-center gap-2 border-t border-slate-200 p-2 sm:rounded-b-2xl" onSubmit={(e: FormEvent) => { e.preventDefault(); void send(text) }}>
              <button type="button" onClick={mic} aria-label={listening ? 'Stop listening' : 'Speak'} title="Speak"
                className={`h-10 w-10 shrink-0 rounded-full text-lg ${listening ? 'animate-pulse bg-rose-600 text-white' : 'bg-slate-100 text-slate-700 hover:bg-slate-200'}`}>🎤</button>
              <input aria-label="Message" value={text} onChange={(e) => setText(e.target.value)} placeholder={listening ? 'Listening…' : 'Type or tap the mic'} maxLength={2000}
                className="min-w-0 flex-1 rounded-full border border-slate-300 px-4 py-2 text-sm focus:border-indigo-500 focus:ring-2 focus:ring-indigo-200 focus:outline-none" />
              {ws && <>
                <input ref={fileRef} type="file" className="sr-only" tabIndex={-1} accept=".txt,.md,.csv,.pdf,.docx" onChange={(e) => { void upload(e.target.files?.[0]); e.target.value = '' }} />
                <button type="button" aria-label="Add a document" title="Add a document" onClick={() => fileRef.current?.click()} className="h-10 w-10 shrink-0 rounded-full bg-slate-100 text-lg text-slate-700 hover:bg-slate-200">📎</button>
              </>}
              <button type="submit" disabled={busy || !text.trim()} className="h-10 shrink-0 rounded-full bg-indigo-600 px-4 text-sm font-medium text-white disabled:opacity-40">Send</button>
            </form>
          </>)}

          {tab === 'history' && (
            <div className="flex-1 overflow-y-auto p-3">
              <button className="mb-2 text-xs text-indigo-700 underline" onClick={() => setTab('chat')}>← Back to chat</button>
              <p className="mb-2 text-xs text-slate-500">Your 20 most recent conversations. Older ones are removed automatically. <button className="underline" onClick={() => setTab('docs')}>Manage documents</button></p>
              <ul className="space-y-2">
                {convs.map((c) => (
                  <li key={c.id} className="flex items-center gap-2 rounded-lg border border-slate-200 p-2">
                    <button className="min-w-0 flex-1 text-left" onClick={() => void openConv(c.id)}><p className="truncate text-sm font-medium text-slate-800">{c.title || 'Conversation'}</p><p className="text-xs text-slate-400">{new Date(c.updated_at).toLocaleString()}</p></button>
                    <button aria-label={`Delete conversation ${c.title}`} className="text-xs text-rose-600" onClick={() => void delConv(c.id)}>Delete</button>
                  </li>
                ))}
                {convs.length === 0 && <li className="text-sm text-slate-500">No conversations yet.</li>}
              </ul>
            </div>
          )}

          {tab === 'docs' && (
            <div className="flex-1 overflow-y-auto p-3">
              <button className="mb-2 text-xs text-indigo-700 underline" onClick={() => setTab('chat')}>← Back to chat</button>
              <p className="mb-2 text-xs text-slate-500">Upload .txt, .md, .csv, .pdf or .docx (max 5 MB). Only you can see them. I answer from them and quote the source; I say so when it is not there.</p>
              <label className="mb-3 block cursor-pointer rounded-lg border-2 border-dashed border-indigo-300 p-4 text-center text-sm text-indigo-700 hover:bg-indigo-50">
                Choose a document
                <input type="file" className="sr-only" accept=".txt,.md,.csv,.pdf,.docx" onChange={(e) => { void upload(e.target.files?.[0]); e.target.value = '' }} />
              </label>
              {note && <p role="status" className="mb-2 text-xs text-amber-800">{note}</p>}
              <ul className="space-y-2">
                {docs.map((d) => (
                  <li key={d.id} className="flex items-center gap-2 rounded-lg border border-slate-200 p-2 text-sm">
                    <span className="min-w-0 flex-1 truncate">📄 {d.name}<span className="ml-2 text-xs text-slate-400">{Math.round(d.chars / 1000)}k chars</span></span>
                    <button aria-label={`Delete ${d.name}`} className="text-xs text-rose-600" onClick={() => void delDoc(d.id)}>Delete</button>
                  </li>
                ))}
                {docs.length === 0 && <li className="text-sm text-slate-500">No documents yet.</li>}
              </ul>
              {docs.length > 0 && <p className="mt-3 text-xs text-slate-500">Try: “create tasks from my document” (lines like “- [ ] item” or “TODO: item”).</p>}
            </div>
          )}
        </section>
      )}
    </>
  )
}

function Candidates({ c, onAdd }: { c: Candidates; onAdd: (p: number[]) => void }) {
  const [sel, setSel] = useState<number[]>(() => c.items.map((_, i) => i).filter((i) => !c.accepted.includes(i)))
  return (
    <div className="mt-2 rounded-lg border border-indigo-200 bg-indigo-50 p-2">
      <ul className="space-y-1">
        {c.items.map((it, i) => {
          const done = c.accepted.includes(i)
          return (
            <li key={i}><label className="flex items-start gap-2 text-xs text-slate-800">
              <input type="checkbox" disabled={done} checked={done || sel.includes(i)} onChange={(e) => setSel(e.target.checked ? [...sel, i] : sel.filter((x) => x !== i))} />
              <span><b>{it.title}</b>{done && ' ✓ added'}<br /><span className="text-slate-500">“{it.quote}”</span></span></label></li>
          )
        })}
      </ul>
      <button className="mt-2 rounded bg-indigo-600 px-3 py-1 text-xs text-white disabled:opacity-40" disabled={!sel.filter((i) => !c.accepted.includes(i)).length}
        onClick={() => onAdd(sel.filter((i) => !c.accepted.includes(i)))}>Add selected to dashboard</button>
    </div>
  )
}
