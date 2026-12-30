// In-app dialogs and toasts. Replaces window.confirm / prompt / alert so nothing pops up from the browser chrome.
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'

type ConfirmOpts = { title: string; message?: string; confirmLabel?: string; danger?: boolean }
type PromptOpts = { title: string; message?: string; placeholder?: string; type?: 'text' | 'date' | 'number'; initial?: string; confirmLabel?: string }
type Toast = { id: number; title: string; body?: string; tone: 'info' | 'success' | 'alert' }
type Ctx = {
  confirm: (o: ConfirmOpts) => Promise<boolean>
  prompt: (o: PromptOpts) => Promise<string | null>
  toast: (title: string, body?: string, tone?: Toast['tone']) => void
}
const DialogCtx = createContext<Ctx | null>(null)

export function useDialogs(): Ctx {
  const c = useContext(DialogCtx)
  if (!c) throw new Error('DialogProvider missing')
  return c
}

type Open =
  | { kind: 'confirm'; o: ConfirmOpts; done: (v: boolean) => void }
  | { kind: 'prompt'; o: PromptOpts; done: (v: string | null) => void }

export function DialogProvider({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState<Open | null>(null)
  const [toasts, setToasts] = useState<Toast[]>([])
  const [text, setText] = useState('')
  const seq = useRef(0)

  const confirm = useCallback((o: ConfirmOpts) => new Promise<boolean>((done) => setOpen({ kind: 'confirm', o, done })), [])
  const prompt = useCallback((o: PromptOpts) => new Promise<string | null>((done) => { setText(o.initial ?? ''); setOpen({ kind: 'prompt', o, done }) }), [])
  const toast = useCallback((title: string, body?: string, tone: Toast['tone'] = 'info') => {
    const id = ++seq.current
    setToasts((t) => [...t.slice(-3), { id, title, body, tone }])
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 7000)
  }, [])

  const close = (v: boolean | string | null) => {
    if (!open) return
    if (open.kind === 'confirm') open.done(v === true)
    else open.done(typeof v === 'string' ? v : null)
    setOpen(null)
  }
  useEffect(() => {
    if (!open) return
    const k = (e: KeyboardEvent) => { if (e.key === 'Escape') { open.kind === 'confirm' ? open.done(false) : open.done(null); setOpen(null) } }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [open])

  const tone = { info: 'border-indigo-300', success: 'border-emerald-400', alert: 'border-amber-400' }
  return (
    <DialogCtx.Provider value={{ confirm, prompt, toast }}>
      {children}
      {open && (
        <div className="fixed inset-0 z-[100] flex items-center justify-center bg-slate-950/50 p-4 backdrop-blur-sm" onMouseDown={(e) => { if (e.target === e.currentTarget) close(open.kind === 'confirm' ? false : null) }}>
          <div role="dialog" aria-modal="true" aria-label={open.o.title} className="w-full max-w-sm rounded-2xl bg-white p-5 shadow-2xl">
            <h3 className="text-lg font-semibold text-slate-900">{open.o.title}</h3>
            {open.o.message && <p className="mt-1 text-sm text-slate-600">{open.o.message}</p>}
            {open.kind === 'prompt' && (
              <input autoFocus type={open.o.type ?? 'text'} value={text} placeholder={open.o.placeholder} onChange={(e) => setText(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter' && text) close(text) }}
                className="mt-3 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200" />
            )}
            <div className="mt-5 flex justify-end gap-2">
              <button onClick={() => close(open.kind === 'confirm' ? false : null)} className="rounded-lg bg-slate-100 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-200">Cancel</button>
              <button autoFocus={open.kind === 'confirm'} disabled={open.kind === 'prompt' && !text}
                onClick={() => close(open.kind === 'confirm' ? true : text)}
                className={`rounded-lg px-4 py-2 text-sm font-medium text-white disabled:opacity-50 ${open.kind === 'confirm' && open.o.danger ? 'bg-rose-600 hover:bg-rose-700' : 'bg-indigo-600 hover:bg-indigo-700'}`}>
                {open.o.confirmLabel ?? 'OK'}
              </button>
            </div>
          </div>
        </div>
      )}
      <div className="pointer-events-none fixed right-3 top-3 z-[110] flex w-80 max-w-[calc(100vw-1.5rem)] flex-col gap-2" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} role="status" className={`pointer-events-auto rounded-xl border-l-4 bg-white p-3 shadow-lg ${tone[t.tone]}`}>
            <div className="flex items-start justify-between gap-2">
              <p className="text-sm font-semibold text-slate-900">{t.title}</p>
              <button aria-label="Dismiss" onClick={() => setToasts((x) => x.filter((y) => y.id !== t.id))} className="text-slate-400 hover:text-slate-700">✕</button>
            </div>
            {t.body && <p className="mt-0.5 text-sm text-slate-600">{t.body}</p>}
          </div>
        ))}
      </div>
    </DialogCtx.Provider>
  )
}
