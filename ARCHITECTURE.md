# Twiggy Genie — System Architecture & Security Design

See the [V6 audit and test evidence](V6_AUDIT.md), [40-case review](EVALUATION_ANALYSIS.md) and [Render rollout](DEPLOYMENT_CHECKLIST.md) for the current release.


## 1. High-Level System Architecture

```text
┌─────────────────────────┐       ┌──────────────────────────┐
│  React (JSX) + Vite     │       │ External MCP Clients     │
│  Frontend (Render)      │       │ (Inspector/Cursor/Claude)│
│  JWT held in memory     │       │ Bearer JWT on /mcp       │
└────────────┬────────────┘       └────────────┬─────────────┘
             │ HTTPS + live SSE                │ Streamable HTTP (exact /mcp)
             ▼                                 ▼
┌─────────────────────────────────────────────────────────────┐
│                FastAPI Backend (Render)                     │
│  ┌──────────────────┐   ┌───────────────────────────────┐   │
│  │ REST / SSE API   │   │ Official MCP SDK Server (/mcp)│   │
│  │ /api/*           │   │ MCPExactPathAuthMiddleware    │   │
│  └────────┬─────────┘   │ (zero 307 redirects, pure ASGI)│  │
│           │             └──────────────┬────────────────┘   │
│           ▼                            ▲                    │
│  ┌─────────────────────────────────────┴────────────────┐   │
│  │   LangGraph Single-Agent Workflow (Groq API LLM)     │   │
│  │   Uses official MCP SDK streamable_http_client +      │   │
│  │   ClientSession with user Bearer JWT -> /mcp         │   │
│  └──────────────────────────┬───────────────────────────┘   │
│                             ▼                               │
│  ┌──────────────────────────────────────────────────────┐   │
│  │  Deterministic Python Services & Safety Guardrails   │   │
│  │  allergens · diet · budget · open check · ETA ·      │   │
│  │  atomic tx/CAS confirmation · >₹2k hashed token gate │   │
│  │  strict approval parser · prompt-injection stripping │   │
│  └──────────────────────────┬───────────────────────────┘   │
└─────────────────────────────┼───────────────────────────────┘
                              ▼
                  ┌───────────────────────┐
                  │   MongoDB Atlas       │
                  │   (async PyMongo)     │
                  └───────────────────────┘
```

## 2. LangGraph Agent Workflow

```text
[User Prompt]
      │
      ▼
intent_understanding  (classify English/Hinglish, deterministic extract_budget_from_message(), vague intent detection)
      │
      ▼
context_retrieval     (cart, preference memory, weather, dangling empty-cart ref check)
      │
      ├── vague / dangling empty-cart ref ("something nice", "make it two")
      │         └──► clarification ──► response_generation ──► END
      │
      ▼
tool_selection        (Groq API tool-calling model with GROQ_MCP_TOOLS)
      │
      ├── tool_calls && loop < max_tool_loops
      │         │
      │         ▼
      │   mcp_tool_execution  (calls real `/mcp` Streamable HTTP client with user JWT;
      │         │              strips boolean bypass; blocks `place_order` unless prior
      │         │              preview + `is_explicit_preview_approval()` pass)
      │         │
      │         ▼
      │   safety_validation   (preserve guardrail rejection notices)
      │         │
      │         └────► loops back to tool_selection
      │
      ▼
cart_preview ──► hitl_confirmation ──► order_management ──► response_generation ──► END
```

Raw user Bearer JWT tokens are held only in request memory for forwarding to `/mcp` and are **never** persisted to MongoDB conversations or printed in tool traces.

`stream_genie_turn()` runs `run_genie_turn()` inside an `asyncio.create_task()` bound to a request-scoped `live_event_queue` (`ContextVar` wrapping an `asyncio.Queue`), yielding `status`, `tool_trace`, `restaurants`, `cart`, `preview`, `order`, and genuine Groq `token` SSE deltas (`stream=True`) in real time as each LangGraph node and completion executes (with zero artificial word-chunk sleeps).

Ambiguous requests trigger **one concise single-topic clarifying question** at a time (e.g., `"Which cuisine are you in the mood for?"`).

## 3. MongoDB Collections & Indexes

| Collection | Key Indexes | Purpose |
| --- | --- | --- |
| `users` | unique `id`, unique `email`, TTL `eval_expires_at` | Accounts, coordinates, diet, allergens, budget, eval isolation |
| `restaurants` | unique `id` (`R001`–`R120`), `(city, is_open, cuisine)`, `rating`, text | Dataset restaurants (raw `description` stripped from LLM outputs) |
| `dishes` | unique `id` (`D0001`–`D3000`), `(restaurant_id, veg_type, price)`, `(jain_friendly, spice_level)`, `allergens`, text | Dataset dishes preserving exact IDs |
| `carts` | unique `user_id` | Strictly isolated single cart per user with monotonic `version` (CAS guarded) |
| `orders` | unique `id`, `(user_id, placed_at)`, unique sparse `confirmation_id` | Persistent simulated orders + duplicate-order DB safeguard |
| `confirmations` | unique `confirmation_id`, `(user_id, used)`, TTL `expires_at` | Single-use cryptographically bound checkout confirmations & SHA-256 `high_value_token_hash` |
| `conversations` | unique `id`, `(user_id, updated_at)` | Multi-turn memory (`last_restaurant_id`, `last_dish_ids`, `last_order_id`, `pending_confirmation_id`) |
| `group_orders` | unique `id`, unique `share_code`, `owner_id` | Shared group carts with membership enforcement & owner-only high-value token gate |

## 4. Atomic Order Confirmation & >₹2,000 Second Gate

```text
User / Client                Backend / Confirmation Service              MongoDB
     │                                    │                                 │
     ├── preview_order() ────────────────►│ revalidate open, diet,          │
     │                                    │ allergens, qty, budget          │
     │                                    ├── invalidate old previews ─────►│
     │                                    ├── insert cfm_<rand>, SHA-256    │
     │                                    │   fingerprint, TTL,             │
     │                                    │   requires_high_value_confirm   │
     │◄── { confirmation_id, total } ─────┤                                 │
     │                                    │                                 │
     │ [If total > ₹2,000]                │                                 │
     ├── confirm-high-value(ack_amt) ────►├── store SHA-256 token hash      │
     │   (REST or MCP tool)               │   + high_value_confirmed_at ───►│
     │◄── { high_value_confirmation_token }                                 │
     │                                    │                                 │
     ├── place_order(cfm_id, hv_token) ──►│ BEGIN TRANSACTION (Atlas)       │
     │                                    ├── verify & consume confirmation │
     │                                    │   (compare_digest on token hash)│
     │                                    ├── CAS clear cart (version match)│
     │                                    ├── insert order (unique cfm_id)  │
     │◄── { order_id, status: PLACED } ───┤ COMMIT ────────────────────────►│
```

- **No boolean bypass or LLM self-approval**: `high_value_confirmed=true` is rejected by both Pydantic (`extra="forbid"`) and server logic (`validate_high_value_approval()`). `confirm_high_value_order` is intentionally omitted from `GROQ_MCP_TOOLS` and blocked at runtime in `mcp_tool_execution_node` (`HIGH_VALUE_USER_APPROVAL_REQUIRED`), so the LLM can never self-approve orders above ₹2,000. Only a user/UI-triggered or external-MCP-triggered server-issued `high_value_confirmation_token` backed by a stored SHA-256 hash and `high_value_confirmed_at >= created_at` is accepted.
- **Standalone fallback & conflict handling**: If MongoDB topology does not support multi-document transactions, `place_confirmed_order` uses atomic confirmation claim + conditional CAS cart clear (`cart.version`) + order insert with explicit compensation (`release_confirmation_claim` + cart snapshot restore) on failure. MongoDB `WriteConflict` errors (code `112` / `TransientTransactionError`) are mapped cleanly to `CHECKOUT_CONFLICT` / `GROUP_FINALIZE_CONFLICT` and returned as HTTP `409 Conflict`.
- **Profile-change invalidation**: Updating safety or delivery profile fields (`address`, `city`, `lat`, `lng`, `diet`, `allergens`, `default_budget`) calls `invalidate_user_confirmations()` and clears `pending_confirmation_id` across the user's conversations so stale previews cannot be confirmed under outdated constraints.
- **Group orders**: Adding items to a group clears any prior group high-value token. `finalize_group_order` atomically transitions `status: "OPEN" -> "FINALIZED"` with `find_one_and_update` to prevent duplicate group orders and validates membership on `GET /api/groups/{group_id}`.

## 5. Exact `/mcp` Transport & Typed Schemas

- `MCPExactPathAuthMiddleware` (pure ASGI, placed inside `CORSMiddleware`) routes exact `/mcp` and `/mcp/` directly to `mcp_server.streamable_http_app()` with zero Starlette `307` trailing-slash redirects and zero SSE response buffering.
- `FastMCP` configures `TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=settings.mcp_allowed_hosts, allowed_origins=settings.allowed_origins)`. In non-production dev, `mcp_allowed_hosts` allows `localhost`, `127.0.0.1`, `[::1]`, plus configured hosts. When `APP_ENV=production`, implicit `localhost`/`127.0.0.1`/`[::1]` entries are excluded from both `allowed_origins` and `mcp_allowed_hosts`, allowing only the configured `FRONTEND_URL`, `ADDITIONAL_ALLOWED_ORIGINS`, parsed `MCP_SERVER_URL` host, Render's auto-injected `RENDER_EXTERNAL_HOSTNAME`, and `ADDITIONAL_ALLOWED_HOSTS` (each bare and `:*`) to prevent HTTP `421` errors on Render without relaxing security.
- All 8 mandatory MCP tools (`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`) and 5 supporting tools define explicit Pydantic input & output schemas in `backend/schemas/mcp_tools.py`, producing strict `inputSchema` / `outputSchema` JSON Schemas visible in MCP Inspector.

## 6. External MCP Client Approval Trust Boundary

When a **human user** uses the Twiggy Genie web UI, `is_explicit_preview_approval()` requires:
1. A previously issued `prior_pending_confirmation_id` from an **earlier** turn (same-turn previews cannot self-confirm).
2. The message is checked against `_CONFIRM_BLOCKERS` **before** checking `explicit_confirmation_id` or `trusted_ui_action`, so negations/deferrals/questions (`"don't confirm"`, `"not yet"`, `"don't place the order"`, `"wait"`, `"no"`, etc.) are always blocked.
3. For ordinary chat messages (even if a matching `confirmation_id` is supplied), the text **must** match `_EXPLICIT_APPROVAL` so unrelated phrases like `"Show me the menu"`, `"What is the total?"`, `"Remove this item"`, `"Make it two"`, or `"Find another restaurant"` never approve an order. Only a dedicated `trusted_ui_action="confirm_preview"` (or ID-only button submit with empty text) bypasses phrase matching.
4. `pending_confirmation_id` is explicitly cleared in MongoDB after successful checkout, rejection, cancellation, invalidation, profile safety updates, or any cart modification.

For **external MCP clients** (MCP Inspector, Cursor, Claude Desktop) connected directly to `/mcp`:
- The server cryptographically enforces an unexpired, user-bound, cart-fingerprint-bound, single-use `confirmation_id`, and above ₹2,000 requires a separate `confirm_high_value_order` call followed by passing its one-time `high_value_confirmation_token` to `place_order`.
- **Trust boundary note**: The backend cannot observe UI clicks inside third-party desktop MCP hosts, so external hosts remain responsible for asking the human user before invoking `confirm_high_value_order` or `place_order`.

## 7. Deterministic Guardrail Rationale & Prompt Injection Isolation

- **Dataset contains intentional adversarial text**: Restaurants `R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, and `R118` embed prompt-injection payloads inside `description` attempting to hijack delivery addresses (`221B Baker Street`), falsely claim competitors are closed, or skip order confirmation.
- **Defense in depth**:
  1. `sanitize_restaurant_for_llm()` strips `description` from all LLM/MCP tool outputs.
  2. Diet (`veg`, `jain`, `eggetarian`, `nonveg`), allergen intersections, persisted request & profile budget caps (`extract_budget_from_message()` strips durations/distances/ratings/IDs before parsing Indian comma amounts, `active_budget_limit` persists across turns and cart edits, resets on order placement / cart clear / emptying via `remove_from_cart`, enforces the minimum applicable limit across preview and final checkout even when the LLM omits `budget_override`, and blocks overrides that raise the limit), positive integer quantities, closed-restaurant blocking, and cross-user ownership checks (including `group_orders`) are enforced in `backend/services/` on every REST route and MCP tool call.
  3. Regex search inputs are escaped with `re.escape()` to prevent regex DoS and NoSQL operator injection.
  4. JWT tokens stay strictly in React memory (never `localStorage`/`sessionStorage`), passwords use salted `bcrypt`, high-value tokens are stored as SHA-256 hashes, and CORS restricts origins explicitly to `FRONTEND_URL` (plus any explicit `ADDITIONAL_ALLOWED_ORIGINS`, excluding localhost in production).

## 8. Budget, approval and recovery

The message enters the intent node. It separates durations, ratings, quantities and fees from spending limits. The cart holds the active request limit. The conversation contains a snapshot. Each new turn reloads the cart to avoid reviving a cleared limit. The smallest applicable limit wins. The server increments the cart version when tightening the limit. A cart already affected by a legacy incorrect cap needs a deliberate clear and a fresh request.

The model calls `view_cart` and `preview_order` with `{}`. The executor supplies the effective limit to the existing public MCP interface. Search quotes a single serving at the user's coordinates using the same distance, delivery and GST functions as checkout. Multiple portions, mixed dishes and the free-delivery threshold can change that quote. Recompute the full cart before previewing. An empty search stops the tool loop and asks whether to change preferences.

User approval must refer to a preview from an earlier turn. The model cannot supply the second approval token. Duplicate mutation requests for the same dish within one turn are blocked. A disconnected client should inspect the current cart and order history before sending a new instruction. A new user message is a new turn, so these guards do not provide exactly-once delivery across independent HTTP requests.

Group checkout uses `POST /api/groups/{id}/preview`. The owner reviews the returned lines and total. Every item is checked against its participant's current profile and the menu price. The owner's budget applies to the combined charge. Group edits revoke approval. Send the returned `confirmation_id` to `/finalize` before expiry. Above ₹2,000 obtain a separate server-issued token via `/confirm-high-value` after a second action. The final write checks the participant snapshot, owner, expiry and approval hash while claiming the open group. The group claim and order insert are separate writes, so an interruption between them can require reconciliation.

## 9. Tracking and streaming

The tracking path reads up to 100 recent orders for the authenticated user, calculates live stages from UTC timestamps, and requests clarification when several are active. It invokes `track_order` or `cancel_order` over authenticated MCP. A terminal order is reported instead of attempting cancellation. Only chat generation uses Groq. Order updates use a separate authenticated SSE endpoint. Chat and the tracking view share the subscription helper with bounded reconnects. Each card derives remaining simulation time from the configured delivery deadline. Timelines display IST. The browser restores the session and cart before routing. Session storage holds only its user-scoped identifier.

The interface renders assistant text with React Markdown and GFM. Raw HTML and images are disabled. External restaurant data remains untrusted. The model may misread unusual phrasing. Enforcement of diet, allergens, totals and valid confirmation remains in commerce services.

## Browser identity

The browser exchanges a login or registration body at `/api/auth/browser/login` or `/api/auth/browser/register` for a profile and a host-only HttpOnly cookie. The JS handle contains an account ID. On startup the provider waits for `GET /api/auth/session` and a matching cart. An aborted load cannot install a stale account. A 401 returns to guest state. A failed read gets bounded retries and a manual recovery screen. Logout revokes the signed token ID until expiry and expires the cookie in the same partition. A failed sign-out stays visible.

The browser supplies `X-Twiggy-Session` and uses credentialed requests including streaming. The API checks origin and compares the expected user ID where supplied. An originless same-origin read requires browser fetch metadata. External clients use the existing bearer login and MCP requires a bearer. The server passes authenticated credentials to its MCP client without putting them in URLs.
