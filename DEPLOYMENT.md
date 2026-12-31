# BrewNest deployment guide

This guide covers local testing, MongoDB Atlas, Render (backend) and Vercel (static frontend). Do not commit `.env` or paste secrets into the frontend.

The running application uses:

- MongoDB Atlas database `brewnest` for customers, orders, items, refunds and conversation ownership
- MongoDB Atlas database `brewnest_checkpointing` for LangGraph checkpoints
- ChromaDB on the backend filesystem for the policy knowledge base

Legacy SQLite files and `scripts/seed_db.py` remain as backups. Do not delete `data/orders.db`. Do not rerun Atlas seed scripts unless you intend to insert missing records with `$setOnInsert`.

## Local setup

1. Use Python 3.11.
2. Create a virtual environment and install the project:

```bash
python -m venv .venv
source .venv/Scripts/activate
pip install -e ".[dev]"
```

3. Copy `.env.example` to `.env` and fill in real values. Required names:

- `OPENAI_API_KEY`
- `MONGODB_URI`
- `BREWNEST_ADMIN_ID`
- `BREWNEST_ADMIN_PASSWORD`
- `BREWNEST_SESSION_SECRET`

4. Confirm Atlas already contains the application seed. If you are setting up a new empty cluster, run `python scripts/seed_mongodb.py` once. That script inserts missing documents only and does not overwrite existing records.

5. Build the policy index if `data/chroma_db` is missing:

```bash
python scripts/build_index.py
```

6. Start the app from the project root:

```bash
python -m uvicorn app.api:app --host 127.0.0.1 --port 8000
```

- Customer chat: http://127.0.0.1:8000
- Admin dashboard: http://127.0.0.1:8000/admin
- Health check: http://127.0.0.1:8000/health

7. Run offline tests:

```bash
pytest
```

Automated tests use the isolated database `brewnest_pytest`. They must not write to the Atlas application database `brewnest`.

## MongoDB Atlas

1. Create or reuse a cluster and a database user with read/write access to `brewnest` and `brewnest_checkpointing`.
2. Allow the Render service IP addresses, or `0.0.0.0/0` if you accept Atlas network access from Render's dynamic IPs.
3. Put the connection string in `MONGODB_URI`. Never expose it in frontend files.
4. Keep application data and checkpoints in separate databases:
   - `MONGODB_APP_DB_NAME=brewnest`
   - `MONGODB_DB_NAME=brewnest_checkpointing`
5. Unique indexes required at runtime:
   - `customers.customer_id`, `customers.email`
   - `orders.order_id`
   - `order_items.id`
   - `refunds.refund_id`, `refunds.order_id`
   - `conversation_owners.thread_id`

## Render backend

Recommended instance: **Starter** or larger. Render Free and Starter instances provide limited RAM. ChromaDB, LangChain and the OpenAI clients can exceed 512 MB. If the service restarts with an out-of-memory error, move to a larger instance. Do not switch to another vector database unless that change is explicitly approved.

Render's filesystem is ephemeral. The Chroma index is rebuilt on startup only when the collection is missing. Existing chunk IDs are reused, so embeddings are not regenerated on every request or every restart if the files survived.

### Render settings

| Setting | Value |
|---|---|
| Root directory | repository root |
| Runtime | Python 3.11.9 |
| Build command | `pip install -e .` |
| Start command | `python -m uvicorn app.api:app --host 0.0.0.0 --port $PORT` |
| Health check path | `/health` |

### Render environment variables

| Name | Required | Notes |
|---|---|---|
| `OPENAI_API_KEY` | yes | Used by chat and Chroma embeddings |
| `MONGODB_URI` | yes | Atlas URI |
| `MONGODB_APP_DB_NAME` | yes | `brewnest` |
| `MONGODB_DB_NAME` | yes | `brewnest_checkpointing` |
| `BREWNEST_ADMIN_ID` | yes | Admin login ID |
| `BREWNEST_ADMIN_PASSWORD` | yes | Admin login password |
| `BREWNEST_SESSION_SECRET` | yes | Long random string; required in production |
| `BREWNEST_ENV` | yes | `production` |
| `BREWNEST_COOKIE_SECURE` | yes | `true` |
| `FRONTEND_ORIGINS` | yes | Comma-separated Vercel origins, for example `https://your-app.vercel.app` |
| `CHROMA_DB_PATH` | no | Defaults to `data/chroma_db` |
| `OPENAI_CHAT_MODEL` | no | Defaults in code if omitted |
| `LANGSMITH_TRACING` | no | `true` only if tracing is enabled |
| `LANGSMITH_API_KEY` | if tracing | LangSmith key |
| `LANGSMITH_ENDPOINT` | if tracing | LangSmith endpoint |
| `LANGSMITH_AGENT_ID` | if tracing | Agent ID |
| `LANGSMITH_AGENT_ENVIRONMENT` | if tracing | `production` |

After the first successful deploy, copy the Render URL, for example `https://brewnest-api.onrender.com`.

## Vercel frontend

The customer chat and admin dashboard stay as static HTML, CSS and JavaScript. Browser requests continue to use relative `/api/...` paths. Vercel rewrites those requests to Render so cookies remain same-origin.

### Vercel settings

| Setting | Value |
|---|---|
| Framework preset | Other |
| Root directory | `frontend` |
| Build command | leave empty |
| Output directory | leave empty / `.` |
| Install command | leave empty |

`frontend/vercel.json` currently points API traffic at the placeholder:

```text
https://YOUR-RENDER-BACKEND.onrender.com
```

Replace every `YOUR-RENDER-BACKEND.onrender.com` value with the real Render hostname before deploying. Do not put MongoDB credentials, OpenAI keys or the admin password in Vercel environment variables.

`/admin` is rewritten to `/admin.html`. CSS and JavaScript keep the existing `/css` and `/js` paths.

After Vercel is live:

1. Set Render `FRONTEND_ORIGINS` to the Vercel production origin.
2. Redeploy Render if that value changed.
3. Open the Vercel URL, start a chat, then log in at `/admin`.
4. Confirm the admin session cookie is stored for the Vercel domain.

## Security notes

- Admin routes require a signed session cookie and a CSRF token for state-changing requests.
- Session cookies are `HttpOnly`, `SameSite=Lax`, and `Secure` in production.
- CORS allows only the configured frontend origins and does not use `*` with credentials.
- Customers still do not have accounts. Conversation access is bound to an HttpOnly owner cookie, so a guessed thread ID is not enough to open another browser's chat.
- Order lookup by order ID remains possible without customer login. Deploy this mock-data application only for authenticated demo users, or keep it private until customer authentication is added.
- Refund issuance records a simulated refund. No real money is transferred.

## Remaining manual steps

1. Replace the Render URL placeholder in `frontend/vercel.json`.
2. Create the Render and Vercel services.
3. Set production environment variables.
4. Confirm Atlas network access from Render.
5. Confirm the selected Render instance has enough memory for ChromaDB.
6. Restrict access to demo users until customer authentication exists.
