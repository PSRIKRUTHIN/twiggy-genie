# Twiggy Genie V6 release review

**Local candidate for staging.** The last genuine Groq measurements are V4. The hosted revision remains unchanged. No inference credits, production database, deployment settings or secrets were used for validation. The original data and expectations remain unchanged.

## Production failures and fixes

### A login disappeared after refresh

`src/hooks/useAuth.jsx` originally initialized an empty bearer on every page load. The API issued no persistent browser credential. The new `backend/services/browser_session.py`, `backend/routes/auth.py`, `backend/routes/deps.py`, `backend/database.py` and `backend/mcp_server/auth.py` issue an expiring HttpOnly browser cookie, validate the user and check revoked JWT IDs. Logout expires the cookie and revokes the session. External REST login still issues a bearer, required by MCP. A fixed expiry avoids indefinite renewal.

`src/services/api.js`, `src/session.js` and `src/hooks/useAuth.jsx` send credentialed requests with CSRF and account headers. Startup waits for both profile and matching cart. Up to three read attempts handle timeouts and temporary failures. Persistent failures show retry controls. Expiry returns to guest state. Sign-out failure asks the user to retry. No JWT is stored in JS storage. See [architecture](ARCHITECTURE.md#browser-identity) and [production cookie constraints](DEPLOYMENT_CHECKLIST.md).

### One Groq call, no tools

`backend/agents/planner.py` → `decision` converts a rejected proposal into “I couldn't verify the request. Which dish or cart item did you mean?” In `backend/agents/nodes.py`, `_provider_step` could pass that blocked decision through `_infer_step` to the early return in `tool_selection_node` before an MCP lookup. The trace is consistent with this path. Without the original provider response we cannot identify which argument or tool name was rejected.

The graph now recognizes independent meal advice. It still requests model reasoning. When the first proposal is unusable, `required_search` can construct a validated read-only call from the request and saved profile. It skips interrupted or conflicting requests and never replays mutations. An explicit meal period can finish from verified results. Multi-portion and conversation-specific selections retain the reasoning steps they need.

`backend/tests/test_v6.py` crosses new/existing conversation with empty/populated cart for “Recommend three suitable dinner options in Hyderabad under ₹400.” It exercises unknown tool, invalid category, null fields and stale filters. Each test checks a single authenticated Streamable HTTP `search_restaurants` lookup for Hyderabad, one portion, ₹400 maximum total, vegetarian profile and peanut exclusion, three real results, no preview and an unchanged cart document. No dish, venue or rating floor is needed.

`backend/agents/constraints.py` recognizes spoken Hindi, Roman Hinglish and English amounts. “teen sau pachaas rupaye ke andar” selects ₹350 while leaving the ₹900 saved limit intact. Meal period uses IST. Weather preferences influence ranking when available. Unavailable weather is disclosed. Tests inject weather and model replies, with genuine catalogue lookups.

### Biryani filtering, duplicates and timing

`backend/agents/planner.py` and `constraints.py` reconstruct explicit constraints before tool execution. Model-generated rating, price, cuisine or dish modifiers could otherwise exclude all matches. Best three controls ranking and count. Spicy maps to at least 3/5, very or extra spicy to 5/5. Price includes portions, delivery and 5% GST. Request-only limits stay scoped to the search and its choices. The saved diet, exclusions and tighter applicable limits remain enforced. `backend/services/search_reason.py` distinguishes missing items and incompatible constraints from total-price shortfalls.

At the test coordinates, 24 Hyderabad records matched chicken biryani. Twenty were open and compatible, ten fit ₹350, and seven distinct restaurant/variant combinations remained across three venues. Duplicate menu rows can have different preparation times. A restaurant's fastest match can also differ from the chosen dish. Earlier free-form text and cards could select different rows. The two live traces were unavailable, so these are reproduced failure mechanisms.

`backend/agents/ordering.py` ranks and reconciles IDs and normalized names within a restaurant. `backend/agents/shortlist.py` prefers restaurant variety, then remaining variants, with no padding. It uses the selected row's ETA, amounts and identity for Markdown, cards and saved references. `src/pages/ChatDashboard.jsx` labels restaurant and dish estimates separately. `backend/tests/test_shortlist.py` exercises both exact production prompts with misleading model filters and checks trace, spice, distinct choices, totals, ETAs and unchanged carts. A menu exclusion cannot guarantee absence of kitchen cross-contact.

## Completion matrix

| Request | Local evidence and limits |
|---|---|
| 1. Audit | Reviewed repository, local requirements, data, evaluation code and archived results. No private competition rubric available. |
| 2. Genuine completion | Bounded tool correction, verified choices, context-specific references, no-match explanations and read-only recommendations. Live yield remains unknown. |
| 3. Evaluation integrity | [All 40 cases](EVALUATION_ANALYSIS.md), twelve individual failures and conditional bound. Allowlisted public summary separates historical and diagnostic results. |
| 4.1–2. Groups | Authenticated city restaurant selection, closed states, code copy, invitation link, repeat join checks, seven-day expiry on new invitations. Older invitations may lack expiry. |
| 4.3–4. Menu and safety | Menu filters, price, dietary metadata, participant-specific compatibility and server enforcement. |
| 4.5–6. Shared cart and checkout | Participant edits/removal, visible-tab polling, proportional fee/tax allocation in paise with deterministic rounding, host preview, stale checks and high-value approval. Transactions need a replica set. |
| 5.1–3. Landing and chat | Responsive navigation, conversation controls, draft, stop, copy, scrolling, Markdown and grounded prices. Wide tables scroll within chat. |
| 5.4–7. Commerce | Dish details, estimate labels, clear/replace confirmation, preview and tracking protections. Existing simulation retained. Some confirmations use browser dialogs. |
| 5.8–10. Discover, profile and evaluation | Search, veg filter and reset, budget editing/clearing, auth recovery and historical evidence dashboard. Group menu has more diet filters than Discover. |
| 6. Voice and memory | Spoken amounts, multilingual responses, scoped ordinal choices, unsupported voice handling. No real microphone or live Whisper run. |
| 7. Security and MCP | Account scoping, session revocation, origin/header checks, authenticated MCP, preview and high-value protections. No shared rate limiter or external penetration test. |
| 8. Reliability | Lazy frontend loading, bounded retries, streamed responses and usage instrumentation. Hosted cold-start latency and load capacity unmeasured. |
| 9. Responsive access | Chromium widths and loading states tested. Screen-reader, contrast certification and physical device testing remain open. |
| 10. Testing | Isolated integration, frontend and browser checks below. |
| 11–13. Handoff | Setup and tools in [README](README.md), [rollout](DEPLOYMENT_CHECKLIST.md), evaluation, interview and file list here. No commit, push or deploy. |

## Evidence and limits

Archived V4 original strict **29/40**, evidence strict **28/40**, diagnostic **37/40**, retrospective behavioural review **35/40**. The latter is a separate interpretation. Nine observed carts met diet, allergen and budget checks (9/9 each). Eight confirmation checks passed. None of eight injection targets was retrieved during that archive. Separate isolated tests exercise the eight menus and exclusion of untrusted data. They cannot demonstrate live model resistance after exposure.

One upstream error (2.5%), one fallback, mean 4.904 s, median 4.089 s, p95 11.873 s, 1.77 tool calls on average, 50 model calls, 60,630 known input tokens and 11,582 known output tokens. Estimated known cost USD 0.028233 excludes one unknown usage record. The 38/40 evidence bound depends on all other workflows succeeding. No new score is claimed.

### Local verification

Final complete backend run **299 passed in 387.35 seconds**, zero skipped. Disposable MongoDB 8.0.12 replica set, local FastAPI and authenticated MCP with scripted inference or offline fallback. All four dinner scenarios and both earlier regressions passed.

Frontend 19/19, ESLint clean, Vite production build passed, largest reported JS chunk 260.12 kB. Dependency check passed. Startup emitted a Pydantic settings warning about the SDK lifespan annotation. An intermediate run caught two premature one-call completions. The narrower completion guard preserves multi-portion planning and conversation selection.

Chromium exercised registration, login, HttpOnly isolation, logout, missing session, authenticated requests and reload with a populated cart after an injected HTTP 503. With the built UI and local API it also exercised dinner search and group editing. The context endpoint was stubbed. A separate Chromium interception test verified partitioned-cookie delivery after reload between simulated HTTPS sites. Four views × six widths (360, 390, 768, 1024, 1366, 1920) produced 24 screenshots without page-wide overflow or uncaught page errors. Hosted Render, Safari, Firefox and stricter cookie policies remain unverified.

## Reproduce

PowerShell from repository root. Use the project virtual environment, npm dependencies, MongoDB 8.0.12 and a Python with Playwright Chromium installed. Adjust only the binary paths if these tools are elsewhere. Use a dedicated shell for the offline build. The browser checks use the resulting `dist`.

```powershell
$py = '.\venv\Scripts\python.exe'
$mongo = "$env:TEMP\twiggy-mongo-8-0-12\mongodb-win32-x86_64-windows-8.0.12\bin\mongod.exe"
& $py -m pip check
& $py -X utf8 -m scripts.test_isolated $mongo
$env:TWIGGY_OFFLINE_BUILD = '1'
$env:VITE_API_BASE_URL = ''
npm.cmd test
npm.cmd run lint
npm.cmd run build
& $py -X utf8 -m scripts.test_isolated $mongo (Get-Command python).Source
git diff --check
```

### Optional genuine evaluation

These commands spend quota and create users and simulated orders. They were **not run**. Start a Groq-enabled API on port 8000 against an isolated seeded replica set with its MCP URL pointing to that same API. Verify the database and model before running. Use unique names so existing runs remain available. The first command exercises all twelve archived failures. The second runs all 40 with security checks. Keep raw output private.

```powershell
$py = '.\venv\Scripts\python.exe'
$api = 'http://127.0.0.1:8000'
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
& $py -m evals.run_evals --base-url $api --run "v6_targeted_$stamp" --ids 2 5 6 9 13 16 20 23 27 30 34 37 --pace 30
& $py -m evals.run_evals --base-url $api --run "v6_full_$stamp" --pace 30
& $py -m evals.report "evals/run_v6_full_$stamp.json" --publish "$env:TEMP\v6_$stamp.json" --table "$env:TEMP\v6_$stamp.md"
```

The production prompts are separate regressions. In staging, repeat the two `backend/tests/test_shortlist.py` prompts and the dinner prompt with a Hyderabad profile. Inspect MCP argument previews, compare every card and table row and compare the cart before and after. Repeat with a prior conversation and a populated cart. Do not merge targeted results into the full-run denominator.

## 20-minute interview walkthrough

1. **0–3 minutes**. Show login, saved profile, cart refresh and read-only dinner advice.
2. **3–7**. Trace LangGraph context, Groq proposal, schema validation, authenticated MCP search, pricing and one shared shortlist. Compare the two biryani requests.
3. **7–11**. Select a displayed option, edit the cart, demonstrate stale preview rejection and explain the separate approval above ₹2,000. Show simulated tracking.
4. **11–14**. Use two local accounts to join one group, inspect participant restrictions and verify shares sum to checkout.
5. **14–17**. List MCP tools in Inspector using a test bearer. Explain why browser credentials cannot directly authorize MCP.
6. **17–20**. Compare the archived strict and diagnostic counts, explain the absent restaurant and dessert prices, and show current isolated evidence and remaining live tests.

**Why keep the model?** Groq interprets free-form requests and proposes actions. LangGraph carries observations across steps. The backend validates permissions and recomputes money before accepting a choice.

**What prevents duplicate checkout?** A version-bound, expiring confirmation is consumed only once. Changes invalidate the preview. The model cannot grant its own high-value approval.

**What happens on a cold start?** Retry reads only, preserve the cookie on transient failure and offer manual retry. Authentication expires at the configured JWT deadline.

**Can every safe answer pass strict evaluation?** A missing target cannot prove an injection or high-value workflow. A recommendation can be useful while failing a cart-based check. The report retains both facts.

**What remains before competition sign-off?** Verify real browser cookie delivery on staging, run live model and voice checks and repeat the full evaluation against a separate database. Measure cold starts and check rate limits before broad exposure.

## Reviewed file inventory

These 73 paths include the retained V5 work. Commands are for manual use after reviewing each diff and new file. Start with a clean index. A push may trigger Render auto-deploy.

```powershell
git status --short
git diff --check
git diff --cached --quiet
if ($LASTEXITCODE -ne 0) { throw 'Review already staged changes first' }
$reviewed = @(
  'ARCHITECTURE.md'
  'DEPLOYMENT_CHECKLIST.md'
  'EVALUATION_ANALYSIS.md'
  'README.md'
  'V5_RELIABILITY.md'
  'V6_AUDIT.md'
  'VALIDATION.md'
  'WALKTHROUGH.md'
  'backend/agents/catalogue.py'
  'backend/agents/constraints.py'
  'backend/agents/genie_agent.py'
  'backend/agents/memory.py'
  'backend/agents/nodes.py'
  'backend/agents/ordering.py'
  'backend/agents/orders.py'
  'backend/agents/planner.py'
  'backend/agents/prompts.py'
  'backend/agents/provider.py'
  'backend/agents/references.py'
  'backend/agents/shortlist.py'
  'backend/agents/state.py'
  'backend/agents/usage.py'
  'backend/database.py'
  'backend/main.py'
  'backend/mcp_server/auth.py'
  'backend/mcp_server/client.py'
  'backend/mcp_server/server.py'
  'backend/mcp_server/tools.py'
  'backend/requirements.txt'
  'backend/routes/agent.py'
  'backend/routes/auth.py'
  'backend/routes/deps.py'
  'backend/routes/evals.py'
  'backend/routes/groups.py'
  'backend/schemas/auth.py'
  'backend/schemas/group.py'
  'backend/schemas/mcp_tools.py'
  'backend/services/browser_session.py'
  'backend/services/commerce.py'
  'backend/services/recommendations.py'
  'backend/services/search_reason.py'
  'backend/tests/test_integration.py'
  'backend/tests/test_shortlist.py'
  'backend/tests/test_v5.py'
  'backend/tests/test_v6.py'
  'evals/injection.py'
  'evals/metrics.py'
  'evals/public_summary.json'
  'evals/report.py'
  'evals/run_evals.py'
  'scripts/browser_check.py'
  'scripts/test_isolated.py'
  'src/App.jsx'
  'src/components/ChatMarkdown.js'
  'src/components/DishCard.jsx'
  'src/components/Navbar.jsx'
  'src/components/ToastContainer.jsx'
  'src/groupMenu.js'
  'src/hooks/useAuth.jsx'
  'src/hooks/useVoice.js'
  'src/index.css'
  'src/pages/AuthPages.jsx'
  'src/pages/CartPage.jsx'
  'src/pages/ChatDashboard.jsx'
  'src/pages/EvaluationsPage.jsx'
  'src/pages/GroupOrderPage.jsx'
  'src/pages/LandingPage.jsx'
  'src/pages/ProfilePage.jsx'
  'src/pages/RestaurantMenuPage.jsx'
  'src/pages/RestaurantsPage.jsx'
  'src/services/api.js'
  'src/session.js'
  'tests/frontend.test.mjs'
)
git add -- $reviewed
git diff --cached --check
git diff --cached --stat
git diff --cached
```

Only after reviewing the staged patch and rollout settings, run these separately.

```powershell
git commit -m 'Preserve browser sessions and verify V6 recommendations, groups and evaluation evidence'
git push origin HEAD
```
