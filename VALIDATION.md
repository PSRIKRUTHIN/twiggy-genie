# Twiggy Genie verification

See the [V6 audit and test evidence](V6_AUDIT.md), [40-case review](EVALUATION_ANALYSIS.md) and [Render rollout](DEPLOYMENT_CHECKLIST.md) for the current release.


See [Windows setup and commands](README.md), [data flow](ARCHITECTURE.md) and [the interview and manual checklist](WALKTHROUGH.md).

## What changed

| Issue | Cause observed in code | Correction |
| --- | --- | --- |
| Groq tool validation | Optional numeric overrides were exposed to the model. JSON null failed provider validation. | Empty cart and preview arguments at the model boundary. Public numeric overrides remain available. |
| Budget | Unqualified currency and model arguments could become new limits. Conversation snapshots could outlive a cleared cart. | Use explicit caps, load cart state and version changes to the cap. Preserve the profile ceiling. |
| Recommendations | Menu prices excluded tax and location-dependent fees. | Quote one serving with existing checkout functions. Filter using the actual budget and ask before relaxing an empty search. |
| Tracking | New conversations lacked a recent ID. | Resolve the user's recent orders by lifecycle, clarify multiple choices and invoke authenticated MCP. |
| Approval | The model schema allowed a second-stage token. Group checkout lacked a bound preview. | Strip model approval tokens, enforce explicit approval, validate exact totals, recheck participant safety and require an expiring owner preview. |
| Configuration | Model defaults differed from the configured model. Production could fall back to development URLs. | Align Groq defaults, require production HTTPS backend configuration and keep the existing MCP pin. |
| Markdown | Assistant output was a plain paragraph. | GFM, safe link handling, HTML disabled and horizontally scrollable tables. |
| Language | The system prompt left language choice to inference over chat history. | Resolve the current turn first, carry short approvals forward and pass a language instruction. |
| Dates | Naive UTC timestamps and browser-local formatting could shift dates. | Timezone-aware MongoDB reads and Indian display formatting. |
| Countdown | The normal ETA was displayed during the accelerated lifecycle. | Derive simulation deadline from placement and stage configuration. |
| Streaming | An interrupted reader could bypass cleanup. Model retries could repeat a mutation. | Abort timeout, final cleanup, final reply reconciliation and same-turn mutation checks. |
| Cart | Totals were rounded to rupees and taxes combined with delivery. | Two decimals, separate charges, unit prices, diet, progress, remaining amount and refresh after partial failures. |
| Errors | Provider or transport diagnostics reached the UI. | Safe messages with typed MCP errors and sanitized exception classes. |
| Order SSE | Chat stored a snapshot and the dedicated stream had no reconnect. | Shared per-order SSE subscriptions with bounded backoff, terminal cleanup and authenticated conversation restoration. |
| Currency | Independent formatting and floating-point GST rounding differed across views. | Shared en-IN frontend formatting and decimal GST rounding. |
| Evaluation | Missing aggregate constraint rate, outdated default model and a grading fallback that could supply the expected budget. | Count affected intents, use original profiles and measure elapsed time. See README for pricing and live execution. |

## Evidence and limits

- npm ci, ESLint, four Node tests, production build, pip check and the evaluation CLI help completed successfully. The offline Vite build disabled dotenv loading.
- Local Python 3.12 and MongoDB 8.0.12 replica set with actual FastAPI HTTP and the official Streamable HTTP MCP SDK. **84 passed, zero skipped in 44.47 seconds. Two dependency warnings remain for the Pydantic lifespan annotation and deprecated streamable_http_client helper.**
- Dataset files contain 120 restaurants, 3,000 dishes and 40 original intents. No live inference, billing or competition scores were generated.
- Refresh restores a valid HttpOnly session. An expired session requires login. Chat can reload the saved conversation ID. Manually placed orders remain accessible through order history.
- Search constraints outside common wording still depend on model interpretation. A one-item quote cannot predict a mixed cart. A model can still generate incorrect prose. Verify the tool-backed cards and final preview.
- Local tests exercise the delivery stages with controlled timestamps and an authenticated terminal SSE response. They do not replace a six-minute two-browser test or real microphone, speech, weather, hosted CORS, Inspector, Atlas and Groq checks.
- Git recognized this folder under a parent repository with no project files tracked. No project secrets or generated dependencies were tracked there. Create a project-only repository or use a clean project checkout before staging. Never stage the parent profile.

## Source and configuration inventory

- `.env.example`
- `.gitignore`
- `ARCHITECTURE.md`
- `README.md`
- `VALIDATION.md`
- `WALKTHROUGH.md`
- `backend/agents/constraints.py`
- `backend/agents/genie_agent.py`
- `backend/agents/nodes.py`
- `backend/agents/orders.py`
- `backend/agents/prompts.py`
- `backend/agents/state.py`
- `backend/config.py`
- `backend/database.py`
- `backend/mcp_server/client.py`
- `backend/routes/agent.py`
- `backend/routes/commerce.py`
- `backend/routes/groups.py`
- `backend/schemas/commerce.py`
- `backend/schemas/group.py`
- `backend/services/commerce.py`
- `backend/services/confirmation.py`
- `backend/services/eta.py`
- `backend/services/simulator.py`
- `backend/tests/conftest.py`
- `backend/tests/test_integration.py`
- `backend/tests/test_regressions.py`
- `eslint.config.js`
- `evals/metrics.py`
- `evals/run_evals.py`
- `package-lock.json`
- `package.json`
- `pytest.ini`
- `render.yaml`
- `scripts/test_isolated.py`
- `src/App.jsx`
- `src/components/CartSidebar.jsx`
- `src/components/ChatMarkdown.js`
- `src/components/Countdown.jsx`
- `src/components/DishCard.jsx`
- `src/components/OrderPreviewCard.jsx`
- `src/components/OrderTimeline.jsx`
- `src/format.js`
- `src/hooks/useVoice.js`
- `src/pages/AuthPages.jsx`
- `src/pages/CartPage.jsx`
- `src/pages/ChatDashboard.jsx`
- `src/pages/GroupOrderPage.jsx`
- `src/pages/OrderHistoryPage.jsx`
- `src/pages/OrderTrackingPage.jsx`
- `src/pages/RestaurantsPage.jsx`
- `src/services/api.js`
- `tests/frontend.test.mjs`
- `vite.config.js`
