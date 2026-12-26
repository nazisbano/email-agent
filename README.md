# AI Email Triage and Reply Assistant for Gmail and Outlook

An open-source, human-reviewed email assistant that triages unread Gmail and
Outlook messages, drafts and reviews replies with an AI model, and waits for
your approval before sending. Built with Python, FastAPI, LangGraph,
PostgreSQL, and Streamlit.

## Features

- Classifies unread inbox messages as support, sales, personal, spam, or other.
- Creates concise reply drafts and reviews them for tone and unsupported claims.
- Lets a person review, edit, approve, or reject each draft in a Streamlit dashboard.
- Connects to Gmail and Outlook; replies are sent only after approval.
- Provides a FastAPI backend, PostgreSQL persistence, and a Docker-based setup.

## Architecture

The API owns the workflow and database. The Streamlit dashboard is a separate
review client: it calls the API and does not access the database directly.

| File or folder | Responsibility |
| --- | --- |
| `app/main.py` | FastAPI routes, authentication, startup, and database readiness |
| `app/email_service.py` | Sync orchestration, duplicate prevention, and email status changes |
| `app/email_workflow.py` | Triage, draft, review, human approval, and send workflow |
| `app/email_providers.py` | Gmail and Outlook adapters for fetching and replying |
| `app/llm.py` | Structured LLM setup and ordered model fallbacks |
| `app/models.py` | SQLAlchemy email model |
| `app/config.py` | Environment-based application settings |
| `streamlit_app.py` | Human review UI; talks to FastAPI over HTTP |
| `migrations/` | Database schema history |
| `tests/test_app.py` | API workflow tests using fake mail and LLM providers |

### Email lifecycle

1. `POST /sync/{provider}` fetches unread Inbox messages through a provider adapter.
2. `app.email_service` stores each message once, then invokes the graph in
   `app.email_workflow`.
3. The graph classifies the message, drafts a reply, and reviews it. Messages that
   need a reply wait in `pending_approval`; others are marked `ignored`.
4. The dashboard lists pending messages. Approval resumes the graph and sends
   the edited reply; rejection ends the workflow without sending.
5. A failed operation is recorded as `failed` or `send_failed`; check the API
   logs and, for uncertain sends, the mailbox's Sent folder before retrying.

## Local (Windows PowerShell)
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
Copy-Item .env.example .env   # then edit
docker compose up -d db
alembic upgrade head
python -m uvicorn app.main:app --reload
python -m pytest -q
```
If activation is blocked: `Set-ExecutionPolicy -Scope Process RemoteSigned`
Generate a strong `API_KEY` with:
```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
```
Copy the result into `.env` before starting the API.

## Streamlit dashboard
Start the API with Uvicorn, then open a second PowerShell terminal in the project
folder and run:
```powershell
.\.venv\Scripts\Activate.ps1
python -m streamlit run streamlit_app.py
```
Open http://localhost:8501. The dashboard reads `API_KEY` from `.env`, lets you
sync Gmail or Outlook, review and edit pending drafts, and approve or reject
them. Approving sends the edited reply. The dashboard is intended for local use;
do not expose it to the public internet without adding user authentication and
HTTPS.

## OAuth
- Gmail: enable Gmail API, create a Desktop OAuth client, download the JSON,
  run `python scripts/get_oauth_token.py gmail client_secret.json`.
  Copy its client ID and secret into `.env`. Apps left in "Testing" get short-lived refresh tokens.
- Outlook: register an Entra app, allow public client flows, add delegated
  Mail.Read and Mail.Send, run `python scripts/get_oauth_token.py outlook <client_id>`.

## Approve drafts
```powershell
$h = @{ "x-api-key" = "your-key" }
$api = "http://localhost:8000"
Invoke-RestMethod -Method Post "$api/sync/gmail" -Headers $h   # or /sync/outlook
Invoke-RestMethod "$api/emails" -Headers $h
$b = @{ action = "approve"; body = "Optional edited text" } | ConvertTo-Json
Invoke-RestMethod -Method Post "$api/emails/1/decision" -Headers $h -ContentType "application/json" -Body $b
```
Omit `body` to send the draft as is; use `action = "reject"` to discard.
Interactive docs: http://localhost:8000/docs

## Deploy (Linux VM with Docker)
1. Copy the project and `.env`; set a strong `API_KEY`, and `DB_PASSWORD` (URL-safe) in `.env` before first start.
2. `docker compose up -d --build`
3. Put HTTPS in front, e.g. Caddy: `caddy reverse-proxy --from mail.example.com --to 127.0.0.1:8000`
4. Schedule `POST /sync/{provider}` with cron. Back up Postgres.

## Before real production use
- The Streamlit UI has no user login. Keep it private or add authentication
  before exposing it beyond localhost.
- Use a secret manager, TLS, per-user authorization, rate limiting, and backups.
- `send_failed` or stuck `sending`: check the Sent folder before doing anything, to avoid duplicates.
- Stuck `processing` rows (crash mid-run) need manual reset to `failed`.
- Add a durable job queue and data retention policy.
- Microsoft may rotate refresh tokens; this version does not persist new ones.
- Email content is sent to your LLM provider(s).
