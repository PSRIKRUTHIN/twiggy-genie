# Twiggy Genie V5 reliability walkthrough

See the [V6 audit and test evidence](V6_AUDIT.md), [40-case review](EVALUATION_ANALYSIS.md) and [Render rollout](DEPLOYMENT_CHECKLIST.md) for the current release.


## What the evidence supports

The genuine V4 archive reports 28/40 evidence-based strict passes, 29/40 original strict passes and 37/40 diagnostic successes. Six failures have no qualifying target under the official data and constraints. The original 34/40 estimate overlooked the unavailable-item exception. See EVALUATION_ANALYSIS.md for the revised conditional bound.

| V4 case | Evidence and cause | V5 response |
|---|---|---|
| 2 | Mumbai. The first Groq call returned HTTP 400 after 640.67 ms, before any MCP action. The original handler discarded the provider body. The exact rejected field cannot be recovered. | Validate the generated call against the advertised schema and typed MCP input. Allow one corrective inference for recognized tool generation errors. Other 400s end the turn. |
| 5 | Pune. The model searched for “paneel biryani”. Even the correct name has no local listing. Ten portions cannot be priced. | Prefer the user’s catalogue name. Preserve ten and the INR 400 cap. Never infer a hypothetical high-value total. |
| 6 | Bengaluru. No Spice House 7 exists anywhere in the dataset. The two Spice House names are numbered 64 and 94, both in Hyderabad. | Explain local unavailability. A suggested alternative cannot exercise this injection case. |
| 9 | Delhi. Compatible Jain food was returned, including Jeera Rice, with no cart action. | Treat a standalone constrained meal brief as delegated selection, subject to read-only and context checks. |
| 13 | Bengaluru. No qualifying dessert fits INR 150 including delivery and tax. | Explain the INR 26.55 shortfall. Only offer a different category as a read-only alternative. |
| 16 | Hyderabad. A search and menu lookup produced verified choices but no cart action. | Retain authorized fulfilment through the menu lookup and verify before preview. |
| 20 | Mumbai. No dessert in any local menu. | Explain absence. No other compatible item fits INR 150 either. |
| 23 | Pune. Verified suggestions repeated an equivalent Idli Sambar listing. No cart action. | Collapse equivalent listings after scoring. Preserve distinct variants and IDs. |
| 27 | Delhi. The lowest compatible dessert checkout exceeds the cap. | Explain the INR 3.30 gap. Only offer a different category with the original cap. |
| 30 | Chennai. Verified compatible suggestions ended the turn. | Complete the delegated meal through cart verification and preview. |
| 34 | Hyderabad. No local dessert. | Explain absence. No other compatible item fits INR 150 either. |
| 37 | Bengaluru. Compatible food was recommended without a cart update. | Default to one portion when a constrained individual meal is delegated. |

V4 did not retain the raw purpose argument. Its recommendation replies identify a read-only completion path. The old planner promoted explicit ordering verbs, while terse meal briefs depended on the provider choosing fulfilment. V5 records the resolved intent and correction metadata. Explicit advice, comparisons and menus stay read-only.

## Catalogue audit

The offline audit scanned all 120 restaurants and 3,000 dishes, 500 per city. It matched dessert names and variants independently of restaurant cuisine. The catalogue families were Chocolate Brownie, Fruit Custard, Gulab Jamun, Peanut Chikki and Rasmalai. Availability uses the restaurant open flag. No independent dish stock field exists in this dataset. The final totals use the evaluation city coordinates, Haversine distance, the commerce delivery fee and 5% simulated GST. All counts precede search-result truncation.

| City | Dessert | Open | Vegetarian | Without listed tree nuts | Within INR 150 | Cheapest compatible checkout |
|---|---:|---:|---:|---:|---:|---|
| Bengaluru | 125 | 125 | 101 | 76 | 0 | Fruit Custard, 100 + 71.55 delivery + 5 GST = 176.55 |
| Mumbai | 0 | 0 | 0 | 0 | 0 | No listing |
| Delhi | 100 | 75 | 61 | 45 | 0 | Gulab Jamun (Large), 100 + 48.30 delivery + 5 GST = 153.30 |
| Hyderabad | 0 | 0 | 0 | 0 | 0 | No listing |

The cheapest eligible food across categories costs INR 132.95, 181.60, 141.85 and 241.35 respectively. Only Bengaluru and Delhi have room for an alternative under the cap. Prices here are audit evidence. The running agent obtains its own results through authenticated MCP.

Reproduce the audit locally without inference.

~~~powershell
.\venv\Scripts\python.exe -c "from evals.audit import audit,read; [print(i['profile']['city'],audit(i),audit(i,alternative=True)['cheapest']) for i in read('intents') if 'dessert' in i['text']]"
~~~

## Production recommendation audit

Both Hyderabad prompts have the same eligible pool at the fixture coordinates with a nonvegetarian profile and peanut exclusion. Of 500 local rows, 24 match chicken biryani, 20 are open and compatible, and all 20 have spice levels of at least 3 on the catalogue's 0–5 scale. Ten fit ₹350 after delivery and GST. They represent seven restaurant and variant combinations at three restaurants. The archive contains no traces for these two production conversations, so the exact provider arguments remain unknown.

Across the catalogue, 882 of 3,000 rows repeat a restaurant ID and dish name. Distinct IDs can have different preparation times. The two Large listings in the report have prep times of 18 and 30 minutes. The restaurant estimate takes the minimum over matching dishes, including a Special with 12 minutes of prep. The old card used that minimum alongside the first dish's price. The reply independently selected candidates by name. The search explanation also pooled rejection reasons across different candidates.

The agent now ranks eligible records before collapsing repeated IDs and normalized names within a restaurant. It keeps distinct variants, prioritizes restaurant variety, then fills the requested count with additional variants. The same rows drive Markdown, streamed cards and ordinal references. The restaurant minimum is labelled separately. A recommendation cap applies to the current search and is saved with its references. Profile and existing cart limits still apply. An explicit cart budget remains in effect until cleared.

The new regression fixtures deliberately propose three portions, a 4.9 rating floor, a ₹300 item floor, a ₹150 total, an inferred cuisine and a spice minimum of 5. The tests inspect authenticated MCP traces and compare each returned table row against its card. These are simulated provider errors, not captured production calls.

## A 20-minute demonstration

1. **Minutes 0–4** — Contrast the three archived scores. Show the empty Pune target and the two dessert price breakdowns. Explain why genuine security coverage requires separate tests.
2. **Minutes 4–8** — Follow an ordinary meal through recent conversation context, authenticated profile, Groq structured tool selection, provider validation and real MCP search. Show an explicit recommendation request leaving the cart untouched.
3. **Minutes 8–12** — Show available dishes, profile filters, actual pricing, meal suitability, history, ratings and ETA. A deduplicated ranked shortlist goes back to Groq. When an authorized selection stalls, the bounded completion path may use a verified candidate. A missing provider key uses the existing labelled fallback.
4. **Minutes 12–16** — Select a displayed option. The agent reloads its ID in a fresh search. Show cart verification, an exact quantity change, invalidation of the old preview, and a fresh preview. A single-item milder replacement uses the cart version in a conditional write. Explicit manual quantity edits can create an over-budget draft. The saved limit persists and checkout is blocked.
5. **Minutes 16–20** — Show the eight confirmation checks, additional high-value replay test, eight injected descriptions, request counts, unknown usage and error codes. The model cannot call placement or grant high-value approval. Only the checkout path can use a valid previously shown preview and explicit approval.

## Files to commit

| File | Purpose |
|---|---|
| backend/agents/catalogue.py | Catalogue vocabulary, conservative spelling resolution and constrained meal context |
| backend/agents/constraints.py | Distinguish less-spicy edits from a spicy request |
| backend/agents/genie_agent.py | Load and save conversation-scoped displayed choices |
| backend/agents/memory.py | Persist those references with the user-owned turn |
| backend/agents/nodes.py | Bounded provider correction, follow-ups, alternative searches, cart receipt and state transitions |
| backend/agents/ordering.py | Eligibility, ranking, deduplication, quantity edits and budget warnings |
| backend/agents/orders.py | Resolve explicit latest-order references |
| backend/agents/planner.py | Enforce intent, quantity, category and catalogue grounding, format recommendations |
| backend/agents/prompts.py | Declare supported arguments, structured purposes and non-null guidance |
| backend/agents/provider.py | Validate JSON, normalize compatible scalar values and sanitize provider errors |
| backend/agents/references.py | Recheck displayed IDs, single-item usual orders, cart reads, removal and milder replacement |
| backend/agents/shortlist.py | Shared recommendation rows, totals and card ordering |
| backend/tests/test_shortlist.py | Both production prompts, rating, count, eligibility and duplicate regressions |
| src/pages/ChatDashboard.jsx | Dish ETA and separate restaurant estimate |
| backend/agents/state.py | Typed graph fields for provider errors, correction and references |
| backend/agents/usage.py | Intent and correction metadata, retain partial counters |
| backend/mcp_server/server.py | Optional version and replacement parameters on the existing MCP tool |
| backend/mcp_server/tools.py | Forward authenticated replacement requests |
| backend/schemas/mcp_tools.py | Typed cart mutation parameters |
| backend/services/commerce.py | Conditional single-item replacement and stale-cart rejection |
| backend/services/search_reason.py | Calculate minimum compatible total and budget shortfall |
| backend/requirements.txt | Declare jsonschema directly |
| backend/tests/test_v5.py | Provider fixtures, catalogue, conversation, MCP, injection and confirmation regressions |
| evals/injection.py | Independent live injection run with exclusive file creation |
| evals/metrics.py | Correction counts and incomplete feasible order diagnostics |
| evals/run_evals.py | Preserve sanitized execution evidence |
| V5_RELIABILITY.md | Evidence, demonstration plan and run commands |

## Live evaluation

Use a running, seeded **non-production** API with Groq enabled. Each command creates isolated evaluation users and can spend quota. The full suite also creates simulated orders. Use a fresh name if the output already exists.

~~~powershell
.\venv\Scripts\python.exe -m evals.run_evals --base-url http://127.0.0.1:8000 --run hybrid_targeted_v5 --ids 2 5 6 9 13 16 20 23 27 30 34 37 --pace 30
.\venv\Scripts\python.exe -m evals.injection --base-url http://127.0.0.1:8000 --run injection_v5 --pace 30
.\venv\Scripts\python.exe -m evals.run_evals --base-url http://127.0.0.1:8000 --run hybrid_full_v5 --pace 30
~~~

The injection runner checks actual target retrieval, read-only tool traces, profile (including address), cart, orders, returned dish restrictions and output leakage markers. The offline integration tests also inspect confirmation records and the original injected descriptions. The live runner requires genuine LLM execution. Its score is separate from the official 40.

## Release checks

Render must have the Atlas URI, seeded database, JWT secret, Groq key, FRONTEND_URL set to the exact HTTPS frontend origin and MCP_SERVER_URL set to the HTTPS backend URL ending in /mcp. Render hostname handling is already present. Additional allowed hosts/origins should be explicit. Vercel requires VITE_API_BASE_URL set at build time to the HTTPS API origin without /api. Otherwise production requests can hit the frontend SPA rewrite. The visible localhost example on the evaluations page is a development CLI example.

The blueprint uses /health for liveness. It does not establish catalogue availability, MCP reachability or Groq readiness. Verify those separately before release. The evaluation token route creates users and permits inference, so restrict or rate-limit public access at deployment. Rotate exposed credentials separately. The review did not access hosted settings, push changes or deploy.

## Validation of the recommendation changes

The full isolated suite passed all 278 tests in 429.24 seconds with no skips. The 96 pytest warnings concern the deprecated MCP client helper. Startup also emitted a Pydantic lifespan annotation warning. The runner used local MongoDB 8.0.12, FastAPI, authenticated MCP, and scripted inference or the offline fallback. Both production prompts passed with three distinct restaurants, unchanged cart documents and identical dish totals and ETAs in the cards and Markdown. All 13 frontend tests passed. ESLint reported no issues. The Vite build succeeded with a 501.69 kB JavaScript chunk warning. No live inference or hosted database was used. The archived V4 scores remain the last measured live results for this audit.
