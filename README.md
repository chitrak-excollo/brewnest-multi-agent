# BrewNest Support Desk

A multi-agent customer support desk for BrewNest, a fictional coffee brand. A Supervisor routes each customer message to one of three specialist agents, which can hand the conversation to each other. Refunds above ₹2,000 pause until an admin approves them.

All customers, orders and refunds are mock data. No real money moves.

| Agent | Handles |
|---|---|
| Supervisor | Greetings, out-of-scope refusals, and choosing the right specialist |
| Order Agent | Order status, tracking, address changes |
| Refund Agent | Refund eligibility, amounts and requests |
| Knowledge Agent | Store policy questions, answered from `data/brewnest_policy.md` |

**Built with:** LangGraph, LangChain, OpenAI, MongoDB Atlas (orders, refunds and saved conversations), Chroma (policy search), FastAPI, HTML/CSS/JS and LangSmith.

## Setup

You need Python 3.11+, an OpenAI API key, and MongoDB (through Docker or installed locally). Run every command from the project root.

### 1. Install

```bash
python -m venv .venv
source .venv/Scripts/activate      # Windows, Git Bash
# .venv\Scripts\Activate.ps1       # Windows, PowerShell
# source .venv/bin/activate        # macOS or Linux

pip install -e ".[dev]"
```

### 2. Start MongoDB

Skip this if MongoDB is already running on port 27017.

```bash
docker run -d --name brewnest-mongo -p 27017:27017 -v brewnest-mongo:/data/db mongo:8
```

### 3. Create `.env`

Create a file named `.env` in the project root. Never commit it.

```ini
# Required
OPENAI_API_KEY=your-openai-key
MONGODB_URI=mongodb://localhost:27017
BREWNEST_ADMIN_ID=admin
BREWNEST_ADMIN_PASSWORD=choose-a-password

# Optional: these are the defaults
OPENAI_CHAT_MODEL=gpt-6-luna
MONGODB_DB_NAME=brewnest_checkpointing

# Optional: LangSmith tracing
LANGSMITH_TRACING=false
# LANGSMITH_API_KEY=your-langsmith-key
# LANGSMITH_ENDPOINT=https://api.smith.langchain.com
# LANGSMITH_AGENT_ID=brewnest
# LANGSMITH_AGENT_ENVIRONMENT=local
```

To turn tracing on, set `LANGSMITH_TRACING=true` and uncomment the lines below it. Don't also set `LANGSMITH_PROJECT`: it conflicts with the two `LANGSMITH_AGENT_*` settings, and runs may not be traced.

### 4. Create the data

```bash
python scripts/seed_mongodb.py  # inserts missing Atlas application records
python scripts/build_index.py   # indexes the policy document (calls the OpenAI API)
```

`scripts/seed_db.py` remains available as a legacy SQLite backup and is not used by the running app. Deployment steps are in `DEPLOYMENT.md`.

## Run

Activate the virtual environment, then start the web app from the project root.

```bash
python -m uvicorn app.api:app --host 127.0.0.1 --port 8000
```

- Customer chat: http://127.0.0.1:8000
- Admin dashboard: http://127.0.0.1:8000/admin (log in with the admin ID and password from `.env`)

To chat in the terminal and see which agents handled each message, run `python scripts/chat_demo.py`.

## Try it

| Send this in the chat | What should happen |
|---|---|
| `Where is my order BN1023?` | The Order Agent gives the status (shipped) |
| `What's your return policy?` | The Knowledge Agent answers from the policy |
| `I want a refund for order BN1026. It arrived damaged.` | After you confirm, ₹848 is issued straight away |
| `I want a refund for order BN1032. I received the wrong item.` | After you confirm, ₹4,398 waits for admin approval |

**Approve a refund:** open the admin dashboard, tick the review box, and choose **Approve Refund** or **Reject Refund**. Then click **Refresh Conversation** in the chat.

**Test a restart:**

1. Request a refund for `BN1017` (wrong item) and confirm it.
2. Stop the web app, start it again, and approve the refund in the dashboard.
3. Return to the same browser tab and click **Refresh Conversation** to see the finished conversation. The chat keeps the conversation ID in the browser, so you do not need to start a new conversation.

**Reset the data:** each order can be refunded only once, and delivery dates are set relative to the day the data was created. Do not reset the Atlas application database as part of normal app startup.

## Tests

```bash
pytest            # offline tests, no model calls
pytest -m eval    # routing eval, makes paid OpenAI calls
```

The offline tests use an isolated MongoDB database named `brewnest_pytest`. They do not modify Atlas application seed data.

The eval runs scenarios 1–17 from `tests/conversations.yaml` with the real agents and prints a routing score. The pass mark is 15 out of 17. It also checks the final order and refund data for the scenarios that list expected values. It uses temporary databases, so your own order data is not changed. Scenario 18 is the manual restart test above.

## How it works

```mermaid
flowchart TD
    C([Customer]) --> CHAT[frontend/index.html]
    CHAT --> API[app/api.py]
    API --> S{Supervisor}
    S --> O[Order Agent]
    S --> R[Refund Agent]
    S --> K[Knowledge Agent]
    O <-->|handoff| R
    R <-->|handoff| K
    K <-->|handoff| O
    S -->|greeting or out of scope| REPLY[Reply]
    O --> REPLY
    K --> REPLY
    R --> REPLY
    R -->|refund proposed| CONF{Customer confirms?}
    CONF -->|no| REPLY
    CONF -->|"yes, up to ₹2,000"| ISSUE[Issue mock refund]
    CONF -->|"yes, above ₹2,000"| WAIT[Pause for approval]
    ADMIN([Admin: frontend/admin.html]) --> API
    API --> WAIT
    WAIT -->|approved| ISSUE
    WAIT -->|rejected| REPLY
    ISSUE --> REPLY
```

Address changes also need the customer's confirmation. MongoDB saves every conversation, so a paused refund survives a restart.

These rules are enforced in code, not only in prompts:

- Only delivered orders can be refunded, within 7 days of delivery.
- Each order can have one refund record.
- The refund amount is always the stored order total, whatever the customer asks for.
- Refunds above ₹2,000 can't be issued without a recorded approval.
- Addresses can be changed only while an order is `placed` or `packed`.
- A message can trigger at most 3 handoffs between specialists.

## Project structure

```
app/              FastAPI server for the chat and admin pages
frontend/         HTML, CSS and JavaScript customer chat and admin dashboard
src/brewnest/     Graph, agents, prompts, tools and database code
scripts/          Database seeding, policy indexing, terminal demos
tests/            Offline tests, test conversations and routing eval
data/             Policy document, plus the generated database and index
docs/             Original design documents
```

The files in `docs/` were written before the build, so some details differ from the code.

## Known limitations

- **Opened coffee:** the rule that opened, undamaged coffee can't be refunded is not enforced in code. The refund check doesn't look at the reason, so such a request may be offered for confirmation (scenario 13).
- **Rejection reason:** the admin can't add a note when rejecting a refund, so the customer isn't told why (scenario 11).
- **Customer identity:** customers don't log in, so anyone with an order ID can ask about that order. Conversation history is bound to a browser owner cookie, but order lookup is still unauthenticated. Deploy mock data only for authenticated demo users.
- **Human follow-up:** the chat may say a person needs to help, but no ticket or notification is created.
