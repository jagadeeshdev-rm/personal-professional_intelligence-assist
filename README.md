# Falcon Intelligence (Unified Personal & Professional Intelligence Platform)

Modular Django monolith (`backend/`) + React/Vite/TS (`frontend/`). Spec: see project docs.
Privacy invariant: Personal Dashboard data is owner-only. See `docs/privacy-threat-model.md`.

## Prerequisites (Windows 11, PowerShell, no Docker)
- Python 3.13, Node.js LTS, MySQL 8 (service `MySQL80`), Git
- Phase 3+: Memurai (Redis for Windows). Phase 4+: Gemini API key, Qdrant (local mode).

## Backend
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy ..\.env.example .env      # then edit .env: secret key, DB_PASSWORD, MYSQL_ROOT_PASSWORD
```

Create DB + app user (uses `MYSQL_ROOT_PASSWORD` from `.env`; clear it afterwards):
```powershell
.\scripts\create_db.ps1
```
Or manually in MySQL as root:
```sql
CREATE DATABASE upi_platform_dev CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'upi_app'@'localhost' IDENTIFIED BY 'your-password';
GRANT ALL PRIVILEGES ON upi_platform_dev.* TO 'upi_app'@'localhost';
GRANT ALL PRIVILEGES ON test_upi_platform_dev.* TO 'upi_app'@'localhost';
```

Run:
```powershell
python manage.py migrate
python manage.py runserver        # http://127.0.0.1:8000/api/v1/health/
```
API docs: http://127.0.0.1:8000/api/v1/docs/

Test / lint:
```powershell
pytest
pytest -m privacy                 # release-blocking privacy suite
ruff check . ; ruff format --check .
```

## Frontend
```powershell
cd frontend
npm install
npm run dev                       # http://localhost:5173 (proxies /api to :8000)
npm run build ; npm run lint
```

## Pre-commit
```powershell
pre-commit install
```

## Layout
`backend/apps/{identity,workspaces,personal,organizations,access_control,projects,professional_tasks,scheduling,integrations,intelligence,reporting,notifications,audit}`;
`frontend/src/{app,personal,professional,shared}` (shared = design system only).

## Status
Phases 0-6 done (foundation, identity + two workspaces, core features, Google/Microsoft read-only integrations, AI email-to-task proposals, scheduling automation + approvals + notifications, professional reporting + insights).

Phase 1 bootstrap: register + verify (verification link prints to the server console in dev), then
```powershell
python manage.py create_organization --name "Acme" --admin-email you@example.com
```
Admin selects Professional, invites employees via `POST /api/v1/org/invites/`; invitee opens the emailed
`/accept-invite?token=...` link while signed in with the invited email.

## Background jobs and integrations (Phase 3)
Needs Redis-compatible broker (Memurai, `redis://127.0.0.1:6379/0`). In two terminals from `backend/`:
```powershell
celery -A config worker --pool=solo -l info
```
```powershell
celery -A config beat -l info
```
Beat runs `integrations.reconcile` every 15 min (missed-event safety net), token refresh every 10 min and
a `hello_world` heartbeat. Tests run Celery eagerly and need no broker.

Provider setup (you must create these; set values in `backend/.env`, see `.env.example`):
- Google: OAuth client (Web), redirect URI = `GOOGLE_REDIRECT_URI`. Gmail read scope is *restricted*: production use needs Google verification.
- Microsoft: Azure app registration, delegated `Calendars.Read`, `Mail.Read`, `offline_access`, redirect = `MS_REDIRECT_URI`.
- Webhooks (Gmail Pub/Sub, Calendar channels, Graph subscriptions) are off by default (`WEBHOOKS_ENABLED=False`); polling works without them.

## AI (Phase 4)
Set `GEMINI_API_KEY` in `backend/.env` to enable it (off otherwise; the app works without it). Beat sweeps new emails every
5 min (`intelligence.process_pending`). Flow: email metadata -> Gemini (schema-validated JSON only, no tools) -> proposal
with source link, quote evidence and confidence -> you approve/reject at `/personal/suggestions` or `/professional/suggestions`.
Auto-create is personal-only, off by default, and skips low-confidence or flagged items. Professional proposals are private to
the member and need `professional.manage_tasks` plus a project you choose. Qdrant runs in local mode (single process: the
Celery worker); set `QDRANT_URL` for a server. Only subject, sender and a 200-char snippet are ever sent to the model.

## Scheduling, approvals, notifications (Phase 5)
- Personal: imported calendar events become fixed blocks; flexible blocks that overlap them are moved to the next
  engine-validated slot (never fixed/protected time; original time kept; owner notified). Beat: `personal.refresh_schedules` (15 min).
- Professional: admin sets `PUT /api/v1/org/scheduling-policy/` (`deadline_approval_threshold_hours`, `auto_schedule_on_assign`).
  Employee deadline moves over the threshold become requests; in-scope approvers (`professional.approve`, now also team leads)
  approve / reject / request revision at `/professional/approvals`. Original due date and every revision stay in history.
- Notifications are in-app and scoped per workspace and recipient (personal ones can only ever go to the owner).
  Only professional approval notices are emailed (set `EMAIL_BACKEND`; the default prints to the console).
  Beat: reminders every minute, daily summaries (personal, `notification_settings.daily_summary_time`) every 5 min.
- Existing databases: run `python manage.py shell -c "from apps.organizations.seed import ensure_system_roles; ensure_system_roles()"` to pick up the team-lead approve permission.

## Reporting (Phase 6)
`GET /api/v1/reports/{team,insights,weekly}/`, `/reports/project/<id>/`, `/reports/member/<membership_id>/`, `/reports/team/export/` (CSV).
Scope-bound (reporting line, department, led projects, org-wide), professional records only; the reporting code cannot import
personal/integration/vector modules (tests enforce this statically and by inspecting its SQL). Every figure links to task ids and each
report states its data sources and definitions. No ranking of people. Insights separate observed facts, suggestions (never applied) and an
optional AI interpretation. Weekly in-app summaries run Mondays 07:00 UTC (`reporting.weekly_summaries`).

## Dev demo data (local only)
```powershell
cd backend
python manage.py shell -c "exec(open('scripts/seed_dev_demo.py').read())"
```
Creates `manager@demo.test` (team lead) and `emp@demo.test` (employee) with a demo password printed in the script. Never run against a real database.

Running a second dev stack on other ports (e.g. when 8000/5173 are busy): set `API_TARGET` for Vite and `CSRF_TRUSTED_ORIGINS` / `CORS_ALLOWED_ORIGINS` for Django.

## Run order (local)
1. MySQL running, `backend/.env` filled (see `.env.example`); `python manage.py migrate`; on existing DBs also `python manage.py shell -c "from apps.organizations.seed import ensure_system_roles; ensure_system_roles()"`.
2. `python manage.py runserver` (API on 8000) and `npm run dev` in `frontend/` (Vite proxies `/api`).
3. Optional background work: Memurai/Redis on 6379, then `celery -A config worker -l info` (-P solo on Windows) and `celery -A config beat -l info`. Without them nothing runs automatically; the API still works.
4. Stop old dev servers before restarting: a stale `runserver` on the same port serves old routes (404s on new endpoints).

## Final status and known gaps
- Verified: full pytest suite, 14 privacy tests, ruff, `manage.py check`, `tsc`, `vite build`, and a live API walkthrough (assign, notify, start, submit, review, postpone, reports, personal isolation).
- Not verified live: real Google/Microsoft OAuth, Gemini calls, Qdrant on disk, Beat schedule (Memurai + Celery worker verified live: tasks run through the broker).
- Not built: provider write-back (read-only scopes), AI schedule recommendations, natural-language control, professional daily summaries, calendar events as professional scheduling constraints, emailed weekly summary.
- Needs you: Google OAuth client + Gmail restricted-scope verification, Azure app registration, Gemini API key, Memurai: done.

## Account types
Each email is **one** account type, chosen at registration (Personal or Professional) and chosen again at sign-in.
A Personal account only reaches the Personal workspace; a Professional account only the Professional one
(`authorize()` denies the other with `wrong_account_type`). Professional accounts see data only after an admin invites
them (or `create_organization` for the first admin). Rows with `account_type = NULL` are legacy/unrestricted.
Dev shortcut: `REQUIRE_EMAIL_VERIFICATION=False` in `backend/.env` skips email verification at login.

## Falcon assistant (chatbot)
Floating bot on every page (bottom-right; full-screen on phones). Backend: `apps/assistant`.
- **Signed out (landing/login):** answers only from a fixed FAQ (`faq.py`); no user data reachable.
- **Signed in:** typed or spoken (browser Web Speech API, Chrome/Edge) commands: `add task buy milk tomorrow at 5pm`,
  `create routine morning walk every day at 6am`, `open calendar`, `what's due today?`, `my progress`.
  Creates tasks/routines in the **Personal** workspace only, with provenance in the notes and an Undo button.
  Professional workspace: navigation, questions and document answers only.
- **History:** the 20 most recent conversations per user and workspace type; older ones are deleted automatically.
- **Documents (RAG):** upload .txt/.md/.csv/.pdf/.docx (5 MB, 20 docs). Only extracted text is kept, owner-only.
  Answers are verbatim sentences from your documents with the source shown; if the documents do not cover the
  question the bot says so. "create tasks from my document" lists lines the document itself marks
  (`- [ ] item`, `TODO:`, `Task:`, `Action:`) and you tick which to add.
- **No hallucination by design:** commands come from a deterministic parser; data answers come from the database;
  document answers are quoted. With `AI_ENABLED` + a Gemini key, a model may phrase the answer, but it is accepted
  only if every quote it cites is found verbatim in the retrieved text; otherwise the plain quote is shown.
- Retrieval is lexical (no embeddings needed). Scanned/image-only PDFs are not supported.

## Live behaviour (auto-sync, reminders, in-app popups)

- **Auto-sync:** while the app is open it asks `POST /personal/connections/sync-all/` (and the professional twin) on load, when the tab regains focus, and every 2 minutes. Only connections not synced in the last `AUTOSYNC_MIN_SECONDS` (default 120) are synced, in a background thread. Celery beat (`integrations.reconcile`) still covers a closed app.
- **Tasks and routines from the calendar:** after every successful personal sync, synced calendar events become tasks, and a clearly repeating series (3+ days, same time, daily/weekdays/weekly) becomes one routine. `ImportedItem` remembers each event, so nothing is duplicated and a task you delete is not re-created.
- **No refresh needed:** all data re-fetches every 30 s and right after a sync; counts on the dashboard follow.
- **Reminders:** the app calls `POST /notifications/tick/` each minute (own personal workspace only); Celery beat does the same when running. Fires reminder times, tasks due within 30 min and routines about to start (deduplicated). "Remind me now" on a reminder fires one manually. New notifications appear as in-app popups.
- **Tasks / Routines / Reminders lists** are paginated and filterable: `GET /personal/tasks/?page=1&q=&status=&priority=&sort=`. Without `page` the old plain array is returned.
- **Chatbot** can also rename, reschedule, complete and delete existing tasks/routines by title ("delete task X" asks for a yes first). Mic stops after 2 s of silence; replies are read aloud (toggle in the header).

## What makes Falcon different

- **Plan my day** (dashboard button, or say "plan my day" to the assistant): the deterministic slot engine places today's open tasks into free time, highest priority first. It never touches fixed meetings or protected time, never moves anything, and is idempotent. Planned tasks show on the calendar as 🗓 blocks.
- **Falcon Score**: XP and level are *derived* from your real completions (10 per task, 5 per routine day, 3 per habit), so they cannot drift or be faked. Achievements (First step, On a roll, Week warrior …) are computed the same way.
- **Focus mode** (`/personal/focus`): one task, one timer (15/25/50 min), survives navigation, offers to mark the task done at the end.
- **Privacy by construction**: personal data is owner-only, AI only proposes, nothing outward happens without a yes.
