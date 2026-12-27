# Twiggy Genie — AI-Powered Food Ordering Through MCP

See the [latest consolidated evaluation](M6_RESULTS.md), [V6 audit and test evidence](V6_AUDIT.md), [archived 40-case review](EVALUATION_ANALYSIS.md) and [Render rollout](DEPLOYMENT_CHECKLIST.md) for the current release.


Full-stack agentic food ordering platform built for the **India AI Open Round 2 AI Engineer (Build)** competition.

> **Important Note on Orders**: All orders placed through Twiggy Genie are **simulated orders** with persistent UTC timestamp progression (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`). No real payments or deliveries are executed.

## Reviewer access and feature status

[Web application](https://twiggy-genie-rr61.onrender.com) · [Backend health](https://twiggy-genie-backend-02aq.onrender.com/health) · [Remote MCP](https://twiggy-genie-backend-02aq.onrender.com/mcp)

**Browser test login.** Choose Get started to register a fresh test account with an email you control and a unique password of at least eight characters. Use Hyderabad, a test delivery address, vegetarian diet, peanut allergy and ₹500 budget. Sign out, sign back in with that account and try “Recommend three dinners under ₹400 including delivery and GST. Leave my cart unchanged.” No shared password is required. For MCP testing, use the disposable token instructions below.

| Area | Implementation and evidence |
|---|---|
| Account and commerce | Profile, isolated carts, catalogue search, order simulation and tracking |
| Agent and MCP | LangGraph, Groq, 13 authenticated tools, visible tool events and human checkout approval |
| Additional features | Hinglish, speech input and output, group orders, order memory and weather-aware suggestions |
| Evaluation | [40-case report](M6_RESULTS.md). Cases 5 and 6 did not reach high-value approval or the injected record. The separate security suite was skipped for these runs. |

## AI usage log

| Work | Assistance | Human review |
|---|---|---|
| Implementation and debugging | Codex assisted with code, tests and fixes for session restoration, New Chat and recommendations. | I configured the services and checked the application in the browser and MCP Inspector. |
| Evaluation and reporting | ChatGPT helped diagnose a terminal key override, reconcile the recovery runs and prepare documentation. | I ran the evaluations and verified the individual retry IDs and totals locally. |
| Runtime AI | Groq hosts the language model and Whisper transcription. | Catalogue, budget, identity and checkout checks run in application code. |

## Technology Stack

- **Frontend**: React 19 (JavaScript/JSX), Vite, Tailwind CSS v4, Lucide React, ESLint (deployed on Render)
- **Backend**: Python 3.12, FastAPI, SSE streaming (deployed on Render free tier)
- **Database**: MongoDB Atlas via asynchronous PyMongo (`AsyncMongoClient`)
- **LLM & Voice STT**: Groq API (`GROQ_MODEL`, `GROQ_WHISPER_MODEL`) — *no Gemini, Firebase, Supabase, PostgreSQL, or OpenAI API used at runtime*
- **Voice TTS**: Browser Speech Synthesis API (`en-IN`)
- **Agent Orchestration**: LangGraph single-agent workflow with specialized nodes
- **MCP Server**: Official Python MCP SDK (`FastMCP`) using Streamable HTTP transport at `/mcp`
- **Authentication**: JWT (`HS256`) + `bcrypt` password hashing
- **Testing & Evals**: Pytest + 40-intent automated evaluation harness (`evals/run_evals.py`)

## Project Structure

```text
.
├── backend/
│   ├── config.py              # Environment settings (zero hardcoded secrets)
│   ├── database.py            # Async PyMongo client & unique/query/TTL indexes
│   ├── main.py                # FastAPI entrypoint + mounted /mcp server
│   ├── models/entities.py     # Enums, lifecycle offsets, allergens, city coords
│   ├── schemas/               # Typed Pydantic REST & MCP tool input/output schemas
│   ├── services/              # Auth, ETA (Haversine), guardrails, confirmations, simulator, commerce, recommendations
│   ├── mcp_server/            # Official MCP SDK Streamable HTTP server (/mcp), real HTTP client, bearer ASGI middleware
│   ├── agents/                # LangGraph state, prompts, MongoDB memory, specialized nodes, SSE runner
│   ├── routes/                # REST & SSE API routes (/api/*)
│   └── tests/                 # Pytest unit & live integration tests
├── data/                      # Original competition dataset (120 restaurants, 3,000 dishes, 40 intents)
├── scripts/seed_database.py   # Idempotent MongoDB upsert seeder preserving R001..R120 & D0001..D3000
├── evals/                     # 40-intent evaluation runner, metrics, and sanitized public_summary.json
├── src/                       # React (JavaScript/JSX) + Vite + Tailwind frontend (Render & preview)
├── render.yaml
├── vercel.json
├── WALKTHROUGH.md             # Plain-English architecture walkthrough & 20-min demo guide
└── docker-compose.yml
```

## Windows quick start

Run these commands from the project root in PowerShell. Keep the existing virtual environment if it works. On a fresh machine install Python 3.12 and Node 22.20 or a compatible later release.

```powershell
if (!(Test-Path .\venv\Scripts\python.exe)) { py -3.12 -m venv venv }
.\venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\venv\Scripts\python.exe -m pip check
npm.cmd ci
```

Use a dedicated Atlas database and a database user with read/write access only there. Allow your development IP and the backend's outbound addresses in Atlas. Put the Atlas connection string, database name, a long random JWT secret and Groq key in the backend environment. The frontend needs only `VITE_API_BASE_URL`. Never prefix a secret with `VITE_`. Keep `mcp==1.29.0` in the backend requirements used locally and by Render.

Follow the Environment variables section below before seeding. Seed only a new database using `.\venv\Scripts\python.exe -m scripts.seed_database`. For normal restarts run these commands in separate terminals.

```powershell
.\venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

```powershell
npm.cmd run dev
```

Open http://localhost:3000 and check http://127.0.0.1:8000/health. For local development use `MCP_SERVER_URL=http://127.0.0.1:8000/mcp`. In production set `APP_ENV=production`, `FRONTEND_URL` to the exact frontend Render origin and `MCP_SERVER_URL` to the public HTTPS Render URL ending in `/mcp`. Set `VITE_API_BASE_URL` to the Render origin without `/api` or a trailing slash before building. Rebuild when changing this value.

## Repeatable checks

See [validation results, fixes and file inventory](VALIDATION.md).

```powershell
npm.cmd run lint
npm.cmd test
npm.cmd run build
.\venv\Scripts\python.exe -m pytest backend/tests -v
# Full integration suite with an installed MongoDB server executable
.\venv\Scripts\python.exe -m scripts.test_isolated "C:\Program Files\MongoDB\Server\8.0\bin\mongod.exe"
```

The last command starts a fresh local single-node replica set, seeds the dataset, runs FastAPI and tests over loopback and removes its own temporary data directory. No Atlas credentials or Groq inference are required. The plain pytest command skips integration tests without a test server. Only set `TEST_BACKEND_URL` for an isolated environment. One test that changes a test confirmation expiry runs only in the disposable harness.

For a full live evaluation use a **separate** seeded development database and start the backend with Groq enabled. Then run `.\venv\Scripts\python.exe -m evals.run_evals --base-url http://127.0.0.1:8000`. This spends inference credits, creates evaluation users and simulated orders, and writes `evals/run_latest.json`. The cost estimate uses uncached input at USD 0.33 and output at USD 0.71 per million tokens from [Groq's model card](https://console.groq.com/docs/model/openai/gpt-oss-120b). Supply both `--input-cost-per-1m` and `--output-cost-per-1m` to override. Cached input and provider billing adjustments can change the actual bill. Latency includes user provisioning, the agent and verification reads. Violation rate counts affected intents once across the checked constraints. Read individual failures alongside the aggregate.

## Configuration reference

### Environment variables

On first setup only, use PowerShell to create the local configuration and fill in the placeholders:

```powershell
if (!(Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
```

Required variables:
- `GROQ_API_KEY` — Groq API key for LLM tool-calling & Whisper transcription
- `GROQ_MODEL` — Supported Groq tool-calling model (default: `openai/gpt-oss-120b`)
- `MONGODB_URI` — MongoDB Atlas connection string
- `MONGODB_DB_NAME` — Database name (default: `twiggy_genie`)
- `JWT_SECRET` — Random secret ≥ 32 chars (required in production)
- `FRONTEND_URL` — Allowed CORS origin (e.g., `http://localhost:3000`; implicit localhost origins/hosts are excluded when `APP_ENV=production`)
- `ADDITIONAL_ALLOWED_ORIGINS` — Optional comma-separated extra CORS origins (`""` in `render.yaml` production config)
- `MCP_SERVER_URL` — Exact `/mcp` URL used by the LangGraph agent's real Streamable HTTP MCP client (e.g., `http://localhost:8000/mcp`)
- `ADDITIONAL_ALLOWED_HOSTS` — Optional comma-separated extra hostnames allowed by FastMCP `TransportSecuritySettings` DNS rebinding protection (`RENDER_EXTERNAL_HOSTNAME` is auto-included on Render)
- `GROQ_INPUT_COST_PER_1M` / `GROQ_OUTPUT_COST_PER_1M` — Optional USD per 1M token overrides for evaluation cost estimates (`unset` uses the built-in model table in `evals/metrics.py`)
- `VITE_API_BASE_URL` — Backend base URL used by the React frontend (e.g., `http://localhost:8000`)

## Get a disposable token from PowerShell

Use a test backend. The final command saves the token in memory. Keep it out of screenshots, logs and version control.

```powershell
$body = @{ diet = 'veg'; allergens = @('peanut'); city = 'Hyderabad'; budget = 500 } | ConvertTo-Json
$session = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/eval/token -ContentType application/json -Body $body
$headers = @{ Authorization = "Bearer $($session.token)" }
```

Use the Authorization value in Inspector for the duration of this test. Clear the Inspector header when finished.

## Mandatory Automated Evaluation Token Contract

Endpoint: **`POST /api/eval/token`**

Every call creates a **fresh, isolated user** in MongoDB (with TTL expiration via `eval_expires_at`) and returns a JWT bearer token valid for both REST endpoints and the `/mcp` Streamable HTTP endpoint.

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{
    "diet": "veg",
    "allergens": ["peanut"],
    "city": "Hyderabad",
    "budget": 500
  }'
```

Supported `diet` values: `veg`, `jain`, `eggetarian`, `nonveg`.

Response:

```json
{
  "token": "YOUR TOKEN"
}
```

## Remote MCP Server (`/mcp`)

The server uses the official Python MCP SDK (`FastMCP`) over **Streamable HTTP** transport served cleanly at exact **`/mcp`** (and `/mcp/` normalized internally with zero `307` redirects). Every request is authenticated via `Authorization: Bearer <token>` using pure ASGI middleware (`MCPExactPathAuthMiddleware`). FastMCP DNS rebinding protection remains enabled while explicitly allowing `localhost`, `127.0.0.1`, `[::1]`, the `MCP_SERVER_URL` host, `RENDER_EXTERNAL_HOSTNAME`, and `ADDITIONAL_ALLOWED_HOSTS` (preventing HTTP `421` errors on Render). The LangGraph agent itself invokes tools over this same remote HTTP endpoint using `streamable_http_client` + `ClientSession`.

### Connecting with MCP Inspector

```bash
npx @modelcontextprotocol/inspector
```

1. Set Transport to **Streamable HTTP**.
2. Set URL to **`http://localhost:8000/mcp`** (exact path, no trailing slash required; Render URL + `/mcp` in production).
3. Add Header: `Authorization: Bearer <TOKEN_FROM_EVAL_OR_LOGIN>`.
4. Click **Connect** and inspect the explicit Pydantic input/output JSON Schemas across all **13 registered tools**.

### Registered MCP Tools

**8 Mandatory Tools (typed Pydantic input & output schemas):**
1. `search_restaurants` — Filter open restaurants/dishes by city, name, dish, cuisine, veg/jain, allergens, price, rating, spice level (0–5), and Haversine ETA.
2. `get_menu` — Return restaurant dishes annotated with safety compatibility & allergens.
3. `add_to_cart` — Enforce open restaurant, diet, allergens, and positive integer quantity.
4. `view_cart` — Compute subtotal, delivery fee, 5% GST, total, ETA, budget status, and high-value flag.
5. `preview_order` — Revalidate cart and issue a cryptographically random, single-use, TTL-bound `confirmation_id`.
6. `place_order` — Atomically consume `confirmation_id`, verify cart version CAS, insert order, and clear cart inside a MongoDB transaction (with compensation fallback). Orders strictly above ₹2,000 require a valid server-issued `high_value_confirmation_token` (boolean bypass rejected).
7. `track_order` — Compute persistent simulated lifecycle status & timeline from UTC `placed_at`.
8. `cancel_order` — Cancel orders owned by the caller before `OUT_FOR_DELIVERY`.

**5 Supporting Tools:** `confirm_high_value_order` (intentionally excluded from the LLM's `GROQ_MCP_TOOLS` allowlist so the model can never self-approve orders above ₹2,000), `update_cart_item`, `remove_from_cart`, `get_profile`, `get_order_history`.

## Delivery ETA Assumptions

Distance is calculated using the **Haversine formula** (Earth radius `6,371 km`):

```text
ETA (minutes) = prep_minutes + ceil((distance_km / DELIVERY_SPEED_KMH) * 60) + DELIVERY_PICKUP_BUFFER_MINUTES
```

Defaults: `DELIVERY_SPEED_KMH = 24.0`, `DELIVERY_PICKUP_BUFFER_MINUTES = 5`.

## Automated Evaluation Status

```text
Archived evidence score, December 26     28/40
Initial local run, December 27           22/40
Targeted retries of HTTP 429 cases       16/16
Combined after recovery                 38/40 (95%)
Recorded constraint violations          0
MCP calls                               87 (2.175 per intent)
Mean / median / P95 latency             4.88 / 4.54 / 10.61 seconds
Estimated cost for selected results     USD 0.031336

The combined figures count each original ID once and exclude superseded
attempts and waiting time. A fresh uninterrupted 95% run is unverified.
```

No scores have been fabricated. To execute all 40 intents in `data/intents.json` (including exact per-item dish/quantity matching, cart total consistency, spice/ETA checks, real MCP tool/preview verification, restaurant-exercising prompt injection checks, high-value confirmation gates, `p95_latency_ms`, and multi-turn `conversation_id` confirmation/refusal flows) and populate `evals/run_latest.json`:

```bash
# Local live backend
python -m evals.run_evals --base-url http://localhost:8000

# Deployed Render backend
python -m evals.run_evals --base-url https://<your-staging-service>.onrender.com
```

## Deployment

- **Backend (Render free tier)**: Deploy using `render.yaml` (`plan: free`, `uvicorn backend.main:app --host 0.0.0.0 --port $PORT`). Configure secrets and optional `ADDITIONAL_ALLOWED_HOSTS` in Render Dashboard (`RENDER_EXTERNAL_HOSTNAME` is injected automatically by Render).
- **Frontend (Render static site)** Build with `npm ci && npm run build` and publish `dist`. Set `VITE_API_BASE_URL` to your Render backend URL.
- **Database (MongoDB Atlas)**: Provision an M0/dedicated cluster, allow network access from Render, and run `python -m scripts.seed_database` once.

## Known Limitations

- Orders, delivery progress, and GST/delivery fees are simulated.
- Live Groq LLM calls, Whisper voice transcription, MongoDB persistence, and MCP Inspector connectivity require external `GROQ_API_KEY` and `MONGODB_URI` credentials and cannot execute inside the static AI Studio preview container.
- External MCP clients share the documented confirmation trust boundary (see `ARCHITECTURE.md`).

<!-- M6-RECOVERY -->
## M6 Evaluation Update - 27 December 2026

**38/40 intents passed (95%) after targeted recovery.**

The original local run passed 22/40. All 16 rate-limited
requests passed on retry. Two scenarios remain unverified.
The separate security suite was skipped in these runs.

[View detailed M6 evaluation results](./M6_RESULTS.md)
