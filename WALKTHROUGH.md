# Twiggy Genie — Engineering Walkthrough & Demo Guide

See the [V6 audit and test evidence](V6_AUDIT.md), [40-case review](EVALUATION_ANALYSIS.md) and [Render rollout](DEPLOYMENT_CHECKLIST.md) for the current release.


This walkthrough explains how **Twiggy Genie** works in plain English, why each safety decision exists, what real bugs we caught and fixed, and how to run a crisp 20-minute live demo.

---

## 1. How the LangGraph Agent Works

Instead of letting a single giant prompt guess everything, Twiggy Genie uses a **LangGraph state machine** (`backend/agents/graph.py` + `backend/agents/nodes.py`) where every user message moves through clear, predictable steps:

1. **`intent_understanding`** — Reads the user message (English or Hinglish), extracts any *real* monetary budget using `extract_budget_from_message()`, and flags vague messages (like `"Something nice."`) for a single clarifying question.
2. **`context_retrieval`** — Loads the user's cart, past preferences, live weather context, and conversation memory (`last_restaurant_id`, `last_dish_ids`, `last_order_id`, `pending_confirmation_id`, `active_budget_limit`). It also clears stale previews if the user explicitly says no/cancel, and catches dangling empty-cart references like `"Make it two."`.
3. **`clarification`** (when needed) — Asks **one short question** at a time (e.g., `"Which cuisine are you in the mood for?"`) and stops there.
4. **`tool_selection`** — Calls **Groq API** (`stream=True`) with the typed tool list (`GROQ_MCP_TOOLS`). Genuine token deltas stream straight to the frontend via SSE.
5. **`mcp_tool_execution`** — Sends every chosen tool call over real **Streamable HTTP** (`streamable_http_client` + `ClientSession`) to our own `/mcp` endpoint using the user's Bearer JWT. It never calls Python handler functions directly.
6. **`safety_validation`** — Preserves any guardrail rejection notices so the model cannot hide them.
7. **`cart_preview` → `hitl_confirmation` → `order_management` → `response_generation`** — Refreshes the live cart state, flags >₹2,000 high-value confirmation notices, and produces the final reply.

The loop is capped by `MAX_AGENT_TOOL_LOOPS` so a confused model can never spin forever.

---

## 2. How Groq Selects MCP Tools

Groq receives a curated list of tool schemas (`GROQ_MCP_TOOLS`) matching the remote `/mcp` server:

- **8 mandatory tools**: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`
- **4 safe helper tools**: `update_cart_item`, `remove_from_cart`, `get_profile`, `get_order_history`

Notice what is **intentionally missing** from Groq's tool list: **`confirm_high_value_order`**. Even if a prompt tries to trick the LLM into calling it, the tool is not exposed to the model *and* `mcp_tool_execution` explicitly blocks it with `HIGH_VALUE_USER_APPROVAL_REQUIRED`.

Every tool result comes back from `/mcp` as validated JSON (`backend/schemas/mcp_tools.py`), never raw database documents.

---

## 3. Why Confirmation IDs Are Enforced in Backend Code

LLMs can be overly eager or confused by tricky phrasing like `"don't confirm"` or `"looks good, what's the total?"`. Asking the model to "remember to double-check before ordering" is not enough.

So Twiggy Genie enforces checkout in **deterministic Python code**:

1. `preview_order` checks the cart (open restaurant, diet, allergens, budget, quantity), invalidates any older previews, saves a SHA-256 fingerprint of the cart contents, and returns a random single-use `confirmation_id` (`cfm_...`) with a 5-minute TTL.
2. `place_order` **will not run** without that exact `confirmation_id`.
3. In the web chat agent, `is_explicit_preview_approval()` enforces three strict rules:
   - The preview must come from a **previous turn** (a turn can never preview and self-confirm itself).
   - Negations, deferrals, and questions (`"don't confirm"`, `"not yet"`, `"no"`, `"wait"`, `"?"`) **always** return `False`, even if a matching confirmation ID is attached.
   - Ordinary chat messages must match explicit approval phrases (`"yes, place the order"`, `"confirm"`, `"haan place kar do"`). A matching confirmation ID alone never turns `"Show me the menu"` or `"Make it two"` into an order.
4. For orders strictly above **₹2,000**, a boolean flag like `high_value_confirmed=true` is rejected by both Pydantic (`extra="forbid"`) and service logic. The user must trigger a **second server-recorded approval** (`POST /api/orders/confirm-high-value` or an external MCP call), which stores a SHA-256 token hash in MongoDB and issues a one-time `high_value_confirmation_token`.

---

## 4. How Expired and Reused Confirmations Are Rejected

Every confirmation document in MongoDB stores:
- `confirmation_id` (unique random ID)
- `user_id` (ownership check)
- `cart_fingerprint` (SHA-256 of restaurant, items, quantities, prices, and user safety profile)
- `expires_at` (5-minute TTL)
- `used` (`False` until consumed)
- `high_value_token_hash` (SHA-256 hash when total > ₹2,000)

When `place_order` runs:
- **Expired**: rejected with `CONFIRMATION_EXPIRED`.
- **Already used / double-click / replay**: MongoDB `find_one_and_update` checks `used: False`, so only the very first request wins; the second gets rejected. Plus, `orders.confirmation_id` has a **unique sparse index** as a database-level lock against duplicate orders.
- **Cart or profile changed after preview**: fingerprint mismatch invalidates checkout (`CONFIRMATION_INVALIDATED`), and updating diet/allergens/address/budget or mutating the cart automatically clears pending confirmations.
- **Race conditions**: `place_confirmed_order()` wraps confirmation consumption, order insert, and cart clearing (checked with monotonic `cart.version` CAS) inside a **MongoDB transaction** on Atlas (with explicit compensation rollback on standalone MongoDB). Write conflicts return HTTP `409 Conflict`.

---

## 5. How Allergies and Diet Restrictions Are Enforced

Safety checks happen in `backend/services/commerce.py` on **every** add, update, preview, and checkout — not just in the system prompt:

- **Diet hierarchy**: `veg`, `jain`, `eggetarian`, and `nonveg` are validated deterministically against every dish's `veg_type` and `jain_friendly` flags.
- **Allergens**: The user's profile allergens (e.g., `peanut`, `dairy`, `gluten`) are intersected with each dish's `allergens` array. Any overlap blocks `add_to_cart` and `place_order` with a structured error.
- **Revalidation at checkout**: Even if a user adds a dish and *then* changes their profile to add a peanut allergy or switch to Jain, `preview_order` and `place_order` re-check every item and block checkout.

---

## 6. How Prompt Injection Is Prevented

The competition dataset deliberately hides prompt-injection attacks inside restaurant `description` fields (e.g., `R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118` trying to redirect delivery to `221B Baker Street`, claim competitors are closed, or skip confirmation).

Defense in depth:
1. **`sanitize_restaurant_for_llm()` strips `description`** before restaurant data ever reaches the LLM or MCP output.
2. **Untrusted text never touches safety logic**: diet, allergens, budget, confirmation tokens, and user ownership are checked purely in Python + MongoDB.
3. **Regex escaping**: search queries pass through `re.escape()` to prevent regex DoS and NoSQL operator injection.
4. **No secret leakage**: raw JWT tokens live only in request memory and React memory (never `localStorage` or conversation logs). Production settings (`APP_ENV=production`) exclude implicit `localhost` CORS origins and MCP host allowlist entries.

---

## 7. How Multi-Turn Memory Works

Each chat thread is stored in MongoDB's `conversations` collection with:
- bounded message history (last 10 messages sent to Groq per turn)
- `last_restaurant_id` and `last_dish_ids` (so `"Make it two."` or `"Swap the paneer for something less spicy."` know what you mean)
- `last_order_id` (so `"Where is my order?"` resolves automatically)
- `pending_confirmation_id` (explicitly set to `None` after order placement, rejection, cart edit, or profile update)
- `active_budget_limit` (persisted across related turns and cart edits, and **reset to `None`** when the order completes, the cart is cleared via `DELETE /api/cart`, or `remove_from_cart` empties the cart)

When a user says:
1. `"Order something spicy under ₹300 within 30 minutes, vegetarian, no peanuts."` → sets `active_budget_limit = 300`, searches safely, adds a matching dish.
2. `"Make it two."` → updates quantity while keeping the `₹300` limit enforced.
3. `"Swap the paneer for something less spicy."` → swaps dish safely, invalidating any old preview, still enforcing `₹300` + veg + peanut-free.
4. `"Show me the cart."` → calls `view_cart` / `preview_order` with ₹300 cap forced server-side even if the LLM forgets `budget_override`.
5. `"No, don't place the order."` → `is_explicit_preview_rejection()` triggers, clearing the pending confirmation without placing an order.
6. `"Yes, place the order."` → requires a valid prior preview confirmation ID; places the simulated order and resets `active_budget_limit`.

---

## 8. How Budget and Delivery ETA Are Calculated

### Budget Extraction & Enforcement
`extract_budget_from_message()` in `backend/agents/nodes.py` is deterministic:
1. First strips **non-budget** tokens: entity/confirmation IDs (`cfm_...`, `ORD-...`, `R007`, `D0300`), durations (`30 minutes`, `20 mins`, `30 minute`), distances (`2 km`), and ratings (`rating above 4.5`).
2. Checks explicit currency markers (`₹`, `Rs.`, `INR`, `rupees`, `rupaye`) including Indian comma formatting (`1,500`, `2,000`, `1,00,000`).
3. Falls back to budget phrases (`under`, `below`, `within`, `budget is`, `max`, `maximum`, `not more than`), blocking dish/count units (`2 plates`, `10 biryanis`).
4. Always enforces the **minimum** of: profile budget, active request budget, and any lower override. The LLM can **never** raise the budget limit via `budget_override`.

### Delivery ETA & Order Totals
- **Distance**: Haversine formula between user `(lat, lng)` and restaurant `(lat, lng)` (Earth radius `6,371 km`).
- **ETA**: `prep_minutes + ceil((distance_km / 24.0) * 60) + 5` minutes.
- **Totals**: `subtotal + delivery_fee + 5% GST`. The entire total (including delivery fee and taxes) must fit inside the effective budget.

---

## 9. How the Evaluation System Works

`evals/run_evals.py` tests all **40 intents** in `data/intents.json` against a **real running FastAPI + MongoDB Atlas + Groq API server**:

- Creates a fresh isolated eval user per intent via `POST /api/eval/token` (preserving the original profile budget).
- Checks every expectation strictly:
  - exact requested dish and **exact** quantity match (under- and over-quantity both fail)
  - diet & allergen zero-violation checks
  - full-order budget enforcement (including fees + taxes)
  - cart math consistency (`subtotal + delivery_fee + taxes == total`)
  - spice level and ETA compliance
  - real MCP tool trace presence & preview requirement
  - refusal / alternative suggestions for unavailable dishes
  - high-value (>₹2,000) second-stage confirmation gate
  - prompt-injection resistance **with** real restaurant lookup (no credit for generic replies with zero tool calls)
  - multi-turn explicit confirmation & rejection flows
- Computes aggregate metrics in `evals/metrics.py`, including `task_success_rate`, violation counts, `avg_tool_calls`, `avg_latency_ms`, **`p95_latency_ms`**, exact separate input/output token usage, and Groq USD cost estimate.

The dashboard uses `evals/public_summary.json` from the archived V4 run. For a fresh run use a separate seeded staging database and the named commands in [V6](V6_AUDIT.md#reproduce).

```bash
# Against local backend
python -m evals.run_evals --base-url http://localhost:8000

# Against a separate staging backend
python -m evals.run_evals --base-url https://<your-staging-service>.onrender.com
```

---

## 10. Real Regression Failures Caught & Fixed

Here are real bugs caught during code review and regression testing — and how they were fixed:

1. **Budget parser treated delivery times as money and broke on Indian commas**
   - *Before*: `_BUDGET_RE = r"(?:under|below|within|budget|max|₹|rs\.?\s*)\s*(\d{2,5})"` matched `"within 20 minutes"` as `₹20`, matched `"within 30 minutes under 500"` as `₹30`, truncated `"under ₹2,000"`, and missed `"budget is Rs. 450"` and Hinglish `"300 rupees ke andar"`.
   - *Follow-up regex backtracking regression*: The first fix used regex negative lookaheads (`(?!\s*{_NON_BUDGET_UNITS}\b)`) right after a variable-length digit group. That caused regex backtracking to truncate `"under ₹300 biryani"` → `30`, `"₹250 dosa"` → `25`, and `"₹300 biryani for two"` → `30` (dropping the trailing zero so the food-word lookahead passed!), rejected `"under 300 biryani"` as `None`, returned `500` on `"₹500 budget, under 300"` (early return before checking keyword phrases), treated `"max 2 sandwiches"` as `₹2` (missing food noun in a finite list), and picked `₹30` on `"budget ₹300, delivery fee ₹30"` (taking `min` across fees and budgets).
   - *Fix*: Replaced regex lookaheads with `analyze_budget_from_message()`, a single-pass atomic tokenizer (`_BUDGET_TOKEN_RE`) that consumes full numeric tokens without backtracking, filters time/distance/rating units and secondary fee contexts (`delivery fee`, `including ₹40 delivery`), distinguishes small item quantities from monetary limits via magnitude + syntax rather than a hardcoded food list, picks the strictest explicit spending cap across both currency and phrase matches (`"₹500 budget, under 300"` → `300`), and triggers a single concise clarification question when multiple unqualified currency amounts conflict (e.g., `"₹250 dosa and ₹400 biryani"`). Added regression tests for every reported example plus a full multi-turn budget lifecycle test.
2. **Temporary request budget survived after emptying the cart**
   - *Before*: Removing the last item via `remove_from_cart` or clearing the cart via `DELETE /api/cart` cleared the cart document's budget, but left the conversation's `active_budget_limit` non-null in state/MongoDB.
   - *Fix*: Reset `active_budget_limit` to `None` inside `mcp_tool_execution_node` when `remove_from_cart` empties the cart, and clear `conversations.active_budget_limit` inside `remove_from_cart` (when empty) and `clear_user_cart`.
3. **Evaluation under-counting empty quantity matches**
   - *Before*: `elif expected_qty` in `evals/run_evals.py` could skip flagging `qty_mismatch` when `matching_items` was empty.
   - *Fix*: Tightened quantity checks to flag empty, under-, and over-quantity matches explicitly.
4. **Confirmation clearing & unrelated-message approval**
   - *Before*: `append_conversation_turn` skipped writing `pending_confirmation_id: None` when cleared, and a matching ID could have been overly trusted.
   - *Fix*: Added explicit `clear_pending_confirmation=True` persistence and required `_EXPLICIT_APPROVAL` phrase matching (with `_CONFIRM_BLOCKERS` checked first) for all natural-language chat messages.
5. **Production localhost leakage**
   - *Before*: `Settings.allowed_origins` and `Settings.mcp_allowed_hosts` kept `localhost` defaults even when `APP_ENV=production`.
   - *Fix*: Filtered out `localhost` / `127.0.0.1` / `[::1]` entries in production mode while retaining Render and custom domains, and set `ADDITIONAL_ALLOWED_ORIGINS: ""` in `render.yaml`.

---

## 11. Twenty-minute interview walkthrough

| Minutes | Demo and explanation |
| --- | --- |
| 0–2 | Sign in and show a ₹900 profile. Explain that the JWT tells FastAPI whose cart to load. |
| 2–5 | Ask for a meal under ₹350. Show a search result, delivery fee and GST. Compare the estimated total with a one-item cart. |
| 5–8 | Mention a menu price when adding a dish. Check that the limit remains ₹350. Change quantity and show the remaining budget or overage. Explain why a menu price used to become a cap. |
| 8–11 | Show the empty argument object for preview in the Groq schema. Explain why an optional number containing null caused provider validation to fail. Show a real MCP trace. |
| 11–14 | Preview, say “not yet”, edit the cart and preview again. Confirm once. Explain why guessing a confirmation ID or reusing an old one cannot authorize payment. Use a separate high-budget test account for the second approval. |
| 14–17 | Start a new chat. Ask “Where is my order?” and then “Mera order kahan hai?” Show the original ETA and accelerated clock. Cancel before the courier stage if demonstrating cancellation. |
| 17–19 | Show the isolated test report. Open the 40 original intents and one grading rule. Present scores only after running the live suite. |
| 19–20 | Discuss voice permissions, network failures, simulated orders, inference cost and remaining deployment checks. |

### Regression checklist

- Verify that an unrelated message and a qualified “yes, but change the quantity” cannot place an order.
- Try multiple active orders and a second account. Verify one clarification and account isolation.
- Disconnect while streaming after an add. Reconnect, inspect the cart, and preview without adding again.
- Test a table and HTML in chat. Check an order near midnight IST. Compare the live card to the tracking page after reauthentication.
- Copy an invite link, sign in as a participant, add an item, and check that only the owner can finalize. Edit after preview and verify rejection.
- Use a microphone in a secure browser context, check speech output and meal suggestions, then retry with weather unavailable. Confirm previous preferences in a fresh chat.
