"""Specialized LangGraph nodes for the Twiggy Genie single-agent workflow.

Nodes:
1. intent_understanding   — classify user intent, Hinglish detection, budget parsing
2. context_retrieval      — load cart, preference memory, weather, & dangling-ref check
3. clarification          — ask concise clarifying question for vague / ambiguous requests
4. tool_selection         — call Groq API tool-calling model (GROQ_MODEL)
5. mcp_tool_execution     — call real `/mcp` Streamable HTTP server with user JWT token
6. safety_validation      — inspect tool results for guardrail blocks / HITL gates
7. cart_preview           — hydrate updated cart & preview snapshot
8. hitl_confirmation      — explicit confirmation check & high-value >₹2,000 gate
9. order_management       — track order IDs & refresh active order state
10. response_generation   — finalize safe, concise assistant reply
"""

from __future__ import annotations

import asyncio
import contextvars
from time import perf_counter
from backend.agents.planner import (
    meal_advice,
    browsing,
    complete_add,
    completion_hint,
    decision,
    grounded_reply,
    conflict_reason,
    validated_pick,
    matches_selection,
    observation,
    required_search,
    searchable,
    stop,
    weather_only,
)
from backend.agents.provider import diagnostic
from backend.agents.references import follow_up, remember, cart_reply
from backend.agents.usage import counters, record
import logging
import json
import re
from typing import Any, Dict, List, Optional, Tuple

from groq import AsyncGroq
from pymongo.asynchronous.database import AsyncDatabase

from backend.agents.checkout import card, public_chat
from backend.agents.ordering import food_plan, next_step, quantity_change
from backend.agents.constraints import no_match_message, search_filters, spoken_money
from backend.agents.orders import resolve_order, tracking_reply
from backend.agents.prompts import GROQ_MCP_TOOLS, build_system_prompt
from backend.agents.state import GenieAgentState
from backend.config import get_settings
from backend.mcp_server.client import call_mcp_tool
from backend.services.commerce import (
    _clear_stale_pending_confirmations,
    _resolve_effective_budget,
    list_user_orders,
    build_cart_response,
    set_cart_active_budget,
)
from backend.services.confirmation import invalidate_user_confirmations
from backend.services.allergens import normalize, omit_conflicts
from backend.services.guardrails import GuardrailViolationError
from backend.services.recommendations import build_preference_memory, fetch_weather_context, get_meal_slot

live_event_queue: contextvars.ContextVar[Optional[asyncio.Queue]] = contextvars.ContextVar(
    "live_event_queue", default=None
)


async def _emit_live_event(event: str, data: Dict[str, Any]) -> None:
    queue = live_event_queue.get()
    if queue is not None:
        await queue.put((event, public_chat(data)))

_HINGLISH_MARKERS = re.compile(
    r"\b(mera|mere|meri|kar|karo|kardo|karna|chahiye|khana|khila|bina|dikhao|hatao|bhai|yaar|kuch|achha|spicy wala|order lagao)\b",
    re.IGNORECASE,
)
_VAGUE_INTENTS = re.compile(
    r"^\s*(something nice|anything|surprise me|kuch achha|kuch bhi|food|hungry|dinner|lunch|breakfast)\s*[.!?]*\s*$",
    re.IGNORECASE,
)
_DANGLING_CART_REF = re.compile(
    r"^\s*(make it\s+(?:two|2|three|3|four|4|double|half)|double it|same again|one more|repeat it|remove it|add one more|do it again|aur ek)\s*[.!?]*\s*$",
    re.IGNORECASE,
)
_NON_BUDGET_RATING_RE = re.compile(
    r"\b(?:rating|rated|stars?|score)\s*(?:of|is|above|over|at\s+least|under|below|>=|>|<=|<)?\s*\d+(?:\.\d+)?\+?|\b\d+(?:\.\d+)?\s*(?:stars?|/5)\b",
    re.IGNORECASE,
)
_NON_BUDGET_ID_RE = re.compile(
    r"\b(?:cfm|hvc|conv|ord|usr)[_-][a-z0-9_-]+\b|\b[rd]\d{3,6}\b",
    re.IGNORECASE,
)

# Single-pass tokenizer so numbers are consumed atomically (no backtracking truncation).
_BUDGET_TOKEN_RE = re.compile(
    r"(?P<CUR_PRE>₹|\brs\.?(?=\s|\d)|\binr\b)"
    r"|(?P<NUM>(?<![\d.])(?:\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?))"
    r"|(?P<CUR_WORD>\b(?:rupees?|rupaye|rupaiya)\b)"
    r"|(?P<WORD>[a-zA-Z]+)"
    r"|(?P<CLAUSE>[,;]|(?:\.(?!\d)))",
    re.IGNORECASE,
)

_TIME_UNITS = frozenset(
    {"min", "mins", "minute", "minutes", "hr", "hrs", "hour", "hours", "sec", "secs", "second", "seconds"}
)
_DISTANCE_UNITS = frozenset(
    {"km", "kms", "kilometer", "kilometers", "kilometre", "kilometres", "m", "meter", "meters", "metre", "metres", "mi", "mile", "miles"}
)
_RATING_UNITS = frozenset({"star", "stars"})
_NON_MONEY_UNITS = _TIME_UNITS | _DISTANCE_UNITS | _RATING_UNITS

_SECONDARY_MONEY_WORDS = frozenset(
    {
        "delivery",
        "fee",
        "fees",
        "charge",
        "charges",
        "tax",
        "taxes",
        "gst",
        "tip",
        "tips",
        "packaging",
        "packing",
        "handling",
        "platform",
        "surge",
        "shipping",
        "extra",
        "discount",
        "off",
        "cashback",
        "coupon",
        "save",
        "including",
        "incl",
        "plus",
        "per",
        "each",
        "apiece",
        "worth",
        "minimum",
        "min",
        "addon",
    }
)
_EXPLICIT_BUDGET_NOUNS = frozenset({"budget", "limit", "cap"})
_CAP_WORDS = frozenset({"under", "below", "within", "upto", "max", "maximum", "budget", "limit", "cap"})
_COUNT_PRONE_CAPS = frozenset({"max", "maximum", "upto", "up", "most", "under", "below", "within"})
_STOP_CONNECTORS = frozenset({"and", "or", "for", "with", "in", "on", "at", "to", "from", "of", "the", "a", "an", "is", "be", "se", "ke", "ka", "ki", "mein", "me", "tak"})


def _parse_indian_amount(raw: str) -> Optional[float]:
    cleaned = (raw or "").replace(",", "").strip()
    if not cleaned:
        return None
    try:
        value = float(cleaned)
    except ValueError:
        return None
    if value <= 0:
        return None
    return value


def _slice_clause_left(tokens: List[Tuple[str, str]], idx: int, window: int = 4) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    pos = idx - 1
    while pos >= 0 and len(out) < window:
        kind, val = tokens[pos]
        if kind == "CLAUSE":
            break
        out.append((kind, val))
        pos -= 1
    out.reverse()
    return out


def _slice_clause_right(tokens: List[Tuple[str, str]], idx: int, window: int = 4) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    pos = idx + 1
    while pos < len(tokens) and len(out) < window:
        kind, val = tokens[pos]
        if kind == "CLAUSE":
            break
        out.append((kind, val))
        pos += 1
    return out


def _has_left_cap_phrase(left_words: List[str]) -> Tuple[bool, bool]:
    """Return (has_cap_phrase, is_explicit_budget_noun) for words immediately preceding a number."""
    if not left_words:
        return False, False
    tail = left_words[-3:]
    joined = " ".join(tail)
    # Check multi-word English limit phrases
    if (
        joined.endswith("up to")
        or joined.endswith("at most")
        or joined.endswith("less than")
        or joined.endswith("not more than")
        or joined.endswith("no more than")
        or joined.endswith("budget is")
        or joined.endswith("budget of")
        or joined.endswith("max budget")
        or joined.endswith("maximum budget")
        or joined.endswith("spending limit")
        or joined.endswith("price limit")
    ):
        is_budget_noun = any(w in _EXPLICIT_BUDGET_NOUNS for w in tail)
        return True, is_budget_noun

    # Check single governing word (allowing optional filler "is"/"of"/"around")
    check_words = [w for w in tail if w not in {"is", "of", "about", "around", "roughly"}]
    if not check_words:
        return False, False
    last = check_words[-1]
    if last in _EXPLICIT_BUDGET_NOUNS:
        return True, True
    if last in _CAP_WORDS:
        return True, False
    return False, False


def _has_right_cap_phrase(right_words: List[str]) -> Tuple[bool, bool]:
    """Return (has_cap_phrase, is_explicit_budget_noun) for Hinglish/suffix limit phrases."""
    if not right_words:
        return False, False
    head = right_words[:3]
    joined = " ".join(head)
    if (
        joined.startswith("ke andar")
        or joined.startswith("se kam")
        or joined.startswith("ke neeche")
        or joined.startswith("ke niche")
        or joined.startswith("tak")
        or joined.startswith("max")
        or joined.startswith("maximum")
        or joined.startswith("only")
    ):
        return True, False
    if head[0] in _EXPLICIT_BUDGET_NOUNS:
        return True, True
    return False, False


def _is_secondary_fee_context(
    left_words: List[str],
    right_words: List[str],
    *,
    has_direct_left_cap: bool,
) -> bool:
    """Detect delivery fees, taxes, tips, discounts, per-item prices, and minimum-order notes."""
    # If the user writes "budget ₹300, delivery fee ₹30" or "budget 500 including ₹40 delivery",
    # the left words immediately before the secondary amount reveal its non-budget role.
    if left_words:
        recent_left = left_words[-3:]
        if any(w in _SECONDARY_MONEY_WORDS for w in recent_left):
            # Only suppress if a fee/inclusion word sits closer than any budget cap keyword.
            last_secondary = max(i for i, w in enumerate(recent_left) if w in _SECONDARY_MONEY_WORDS)
            last_cap = max((i for i, w in enumerate(recent_left) if w in _CAP_WORDS), default=-1)
            if last_secondary > last_cap:
                return True

    # Right-side fee label (e.g., "₹40 delivery", "₹30 fee", "₹100 each") when NOT directly governed
    # by a left-side budget keyword (so "under ₹300 delivery included" stays a valid ₹300 budget).
    if right_words and not has_direct_left_cap:
        if right_words[0] in _SECONDARY_MONEY_WORDS:
            return True
        if len(right_words) >= 2 and right_words[0] in {"extra", "additional"} and right_words[1] in _SECONDARY_MONEY_WORDS:
            return True

    return False


def analyze_budget_from_message(text: str) -> Dict[str, Any]:
    """Deterministically analyze monetary spending caps in English/Hinglish text.

    Uses a single-pass atomic tokenizer (zero regex backtracking truncation) so amounts
    like 'under ₹300 biryani', '₹250 dosa', and 'under 300 biryani' are always parsed
    completely without hardcoding a finite food-name list. Distinguishes:
    - spending caps vs. delivery fees/secondary charges
    - monetary limits vs. durations, distances, ratings, IDs, and food quantities
    - single unambiguous currency prices vs. multiple conflicting unqualified amounts
    """
    raw = (text or "").replace("\u00a0", " ").strip()
    if not raw:
        return {"budget": None, "ambiguous": False, "candidates": [], "reason": None}

    sanitized = _NON_BUDGET_ID_RE.sub(" ", spoken_money(raw))
    sanitized = _NON_BUDGET_RATING_RE.sub(" ", sanitized)

    tokens: List[Tuple[str, str]] = []
    for match in _BUDGET_TOKEN_RE.finditer(sanitized):
        kind = match.lastgroup
        if kind:
            tokens.append((kind, match.group(0).lower()))

    explicit_caps: List[float] = []
    standalone_currency: List[float] = []

    for idx, (kind, raw_val) in enumerate(tokens):
        if kind != "NUM":
            continue
        has_comma = "," in raw_val
        amount = _parse_indian_amount(raw_val)
        if amount is None:
            continue

        left = _slice_clause_left(tokens, idx, window=4)
        right = _slice_clause_right(tokens, idx, window=4)

        has_cur_prefix = bool(left) and left[-1][0] == "CUR_PRE"
        has_cur_suffix = bool(right) and right[0][0] in {"CUR_WORD", "CUR_PRE"}
        has_currency = has_cur_prefix or has_cur_suffix

        left_words = [v for k, v in left if k == "WORD"]
        right_words = [v for k, v in right if k == "WORD"]

        # Skip durations, distances, and star ratings immediately following the number.
        if right_words and right_words[0] in _NON_MONEY_UNITS:
            continue

        has_left_cap, is_left_budget_noun = _has_left_cap_phrase(left_words)
        has_right_cap, is_right_budget_noun = _has_right_cap_phrase(right_words)
        has_cap = has_left_cap or has_right_cap
        is_budget_noun = is_left_budget_noun or is_right_budget_noun

        if _is_secondary_fee_context(left_words, right_words, has_direct_left_cap=has_left_cap):
            continue

        if has_currency:
            if has_cap:
                explicit_caps.append(amount)
            else:
                standalone_currency.append(amount)
            continue

        if not has_cap:
            continue

        # Without a currency symbol, distinguish small item quantities ("max 2 sandwiches",
        # "maximum 3 samosas") from monetary limits ("under 300 biryani", "budget 500")
        # using magnitude & syntax rather than a finite food-name list.
        if not is_budget_noun and not has_comma and amount < 25:
            next_word = right_words[0] if right_words else None
            if next_word and next_word not in _STOP_CONNECTORS:
                continue
            if left_words and left_words[-1] in _COUNT_PRONE_CAPS and amount <= 20:
                continue

        explicit_caps.append(amount)

    if explicit_caps:
        return {
            "budget": min(explicit_caps),
            "ambiguous": False,
            "candidates": explicit_caps,
            "reason": None,
        }

    unique_currency = sorted(set(standalone_currency))
    # A menu price is not a cap. Keep shorthand for a new price-led search
    # and coordinated constraints such as "under 30 minutes and ₹300".
    if len(unique_currency) == 1 and re.search(
        r"^(?:₹|rs\.?|inr)\s*\d|(?:under|within|below)\s+\d+\s+min\w*\s+and\s+₹",
        sanitized.strip(), re.I
    ):
        return {
            "budget": unique_currency[0],
            "ambiguous": False,
            "candidates": unique_currency,
            "reason": None,
        }
    if len(unique_currency) > 1:
        return {
            "budget": None,
            "ambiguous": True,
            "candidates": unique_currency,
            "reason": "multiple_unqualified_currency_amounts",
        }

    return {"budget": None, "ambiguous": False, "candidates": [], "reason": None}


def extract_budget_from_message(text: str) -> Optional[float]:
    """Return the strictest unambiguous monetary budget cap from text, or None."""
    return analyze_budget_from_message(text)["budget"]

# Reject ANY negation, deferral, cancellation, conditional, or question phrasing
_CONFIRM_BLOCKERS = re.compile(
    r"(\?|\b(?:don['’]?t|dont|do\s+not|didn['’]?t|didnt|not\s+yet|not\s+now|not\s+sure|never|wait|stop|hold|pause|cancel|no|nope|nah|nahi|nahin|mat|ruko|later|maybe|possibly|unless|if|skip|abort|change|modify|edit|instead|before|without)\b)",
    re.IGNORECASE,
)

# Require an explicit, unambiguous approval phrase anchored cleanly
_EXPLICIT_APPROVAL = re.compile(
    r"^\s*(?:"
    r"yes|yep|yeah|confirm|confirmed|approve|approved|proceed|"
    r"yes[, ]+(?:please[, ]+)?(?:confirm|place|proceed|go ahead)(?:\s+(?:it|this|the\s+order|my\s+order|order))?|"
    r"confirm(?:\s+(?:it|this|the\s+order|my\s+order|order|now|please))?|"
    r"place\s+(?:it|the\s+order|my\s+order|order)(?:\s+(?:now|please))?|"
    r"go\s+ahead(?:\s+(?:and\s+)?place(?:\s+(?:it|the\s+order|my\s+order))?)?|"
    r"ok(?:ay)?[, ]+(?:confirm|place\s+(?:it|the\s+order|my\s+order|order))|"
    r"haan[, ]*(?:please[, ]*)?(?:confirm|place(?:\s+kar\s*do|\s+karo|\s+the\s+order|\s+it)?)"
    r")\s*[.!]*\s*$",
    re.IGNORECASE,
)


_EXPLICIT_REJECTION = re.compile(
    r"\b(?:don['’]?t\s+(?:confirm|place|order)|do\s+not\s+(?:confirm|place|order)|cancel(?:\s+(?:it|the\s+order|my\s+order|order))?|reject|abort|skip|no(?:\s*,?\s*thanks|\s+thank\s+you)?|nope|nah|nahi|nahin|mat\s+karo|radd)\b",
    re.IGNORECASE,
)


def is_explicit_preview_rejection(
    user_message: str,
    trusted_ui_action: Optional[str] = None,
) -> bool:
    """Detect explicit rejection or cancellation of a pending order preview."""
    if trusted_ui_action == "reject_preview":
        return True
    text = (user_message or "").strip()
    if not text:
        return False
    return bool(_EXPLICIT_REJECTION.search(text))


def is_explicit_preview_approval(
    user_message: str,
    prior_pending_confirmation_id: Optional[str],
    explicit_confirmation_id: Optional[str] = None,
    *,
    trusted_ui_action: Optional[str] = None,
) -> bool:
    """Require both a prior preview and unambiguous consent, including UI actions."""
    text = (user_message or "").strip()
    if not prior_pending_confirmation_id or not text or trusted_ui_action == "reject_preview":
        return False
    if explicit_confirmation_id and explicit_confirmation_id != prior_pending_confirmation_id:
        return False
    return bool(_EXPLICIT_APPROVAL.fullmatch(text) and not _CONFIRM_BLOCKERS.search(text))


def _create_groq_client() -> AsyncGroq:
    settings = get_settings()
    if not settings.groq_api_key:
        raise RuntimeError(
            "GROQ_API_KEY is not configured. Set GROQ_API_KEY in your backend environment to run Genie."
        )
    return AsyncGroq(
        api_key=settings.groq_api_key,
        timeout=settings.groq_timeout_seconds,
        max_retries=0,
    )


def turn_language(text, history):
    if re.fullmatch(r"(yes|no|ok|haan|confirm|yes, place the order)[.! ]*", text, re.I):
        text = next((m["content"] for m in reversed(history) if m.get("role") == "assistant" and m.get("content")), text)
    explicit = re.search(r"\b(?:in|use|speak|reply|respond)\s+(english|hinglish|hindi)\b", text, re.I)
    if explicit:
        return {"english": "English", "hinglish": "Roman Hinglish", "hindi": "Hindi"}[explicit[1].lower()]
    if re.search(r"[\u0900-\u097f]", text):
        return "Hindi"
    return "Roman Hinglish" if _HINGLISH_MARKERS.search(text) or re.search(
        r"\b(kitna|lagega|hai|mein|andar|kahan|aap|kaunsa)\b", text, re.I
    ) else "English"


async def intent_understanding_node(state: GenieAgentState) -> Dict[str, Any]:
    text = (state.get("user_message") or "").strip()
    lower = text.lower()
    language = turn_language(text, state.get("history_messages") or [])
    is_hinglish = language == "Roman Hinglish"

    budget_analysis = analyze_budget_from_message(text)
    parsed_budget = budget_analysis["budget"]
    if parsed_budget is None and not budget_analysis["ambiguous"]:
        parsed_budget = state.get("budget_override")
    prior_active_budget = state.get("active_budget_limit")
    if ((prior_active_budget is not None or state.get("user")) and re.match(r"^(?:₹|rs\.?|inr)\s*\d", lower)
            and not re.search(r"\b(under|below|within|budget|max|limit|cap|se kam|ke andar|tak)\b", lower)):
        parsed_budget = None
    budget_candidates = [float(x) for x in (parsed_budget, prior_active_budget) if x is not None]
    detected_budget = min(budget_candidates) if budget_candidates else None

    if state.get("trusted_ui_action") == "reject_preview" or re.fullmatch(
        r"(?:no[, ]+)?(?:(?:don['’]?t|do not) (?:place|confirm)(?: it| the order)?|no|no thanks|not yet|wait|cancel preview|reject)[.! ]*", lower
    ):
        intent = "reject"
    elif _EXPLICIT_APPROVAL.fullmatch(text) and not _CONFIRM_BLOCKERS.search(text):
        intent = "confirm"
    elif re.fullmatch(r"(?:please )?(?:show my cart and )?(?:preview(?: my| the)?(?: order)?|show (?:my |the )?order preview)[.! ]*", lower):
        intent = "preview"
    elif re.match(r"^(?:yes|confirm|ok)\b.*\b(?:but|change|modify|instead|if)\b", lower):
        intent = "revise"
    elif weather_only(text):
        intent = "search"
    elif budget_analysis["ambiguous"]:
        intent = "clarify"
    elif _VAGUE_INTENTS.match(text):
        intent = "clarify"
    elif re.fullmatch(r"(?:please )?(?:cancel (?:my |the )?(?:current |latest )?(?:order(?: ord-[\w-]+)?|ord-[\w-]+)|(?:mera )?order (?:cancel|radd) (?:karo|kar do))(?: please)?[.! ]*", lower):
        intent = "cancel"
    elif any(k in lower for k in ("track", "where is my order", "status", "kahan hai", "when will my food arrive", "kitna time lagega", "ord-")):
        intent = "track"
    elif browsing(text) and searchable(text) and re.search(r"\b(find|recommend|suggest|options|dishes|dikhao)\b", lower):
        intent = "search"
    elif any(k in lower for k in ("preview", "checkout", "bill", "total", "place order", "confirm")):
        intent = "checkout"
    elif any(k in lower for k in ("cart", "remove", "swap", "make it", "quantity", "double")):
        intent = "cart"
    else:
        intent = "search"

    # Only exact cart edits and safety-sensitive commands skip semantic planning.
    plan = None
    if intent == "cart" and re.search(r"\b(quantity|make it|double)\b", lower):
        intent = "quantity"
        qty = quantity_change(text)
        if qty is not None:
            if 1 <= qty <= 25:
                plan = {"update": True, "quantity": qty}
            else:
                intent = "clarify"
                plan = {"question": "How many portions would you like (1 to 25)?"}
    needs_clarification = intent == "clarify"
    clarification_prompt = None
    if needs_clarification:
        if budget_analysis["ambiguous"]:
            cands = budget_analysis["candidates"]
            a = f"₹{int(cands[0]) if cands[0].is_integer() else cands[0]}"
            b = f"₹{int(cands[1]) if cands[1].is_integer() else cands[1]}"
            if is_hinglish:
                clarification_prompt = f"Total order budget {a} rakhna hai ya {b}?"
            else:
                clarification_prompt = f"Should I treat {a} or {b} as your total order budget?"
        elif is_hinglish:
            clarification_prompt = "Aap kis cuisine ka khana pasand karenge?"
        else:
            clarification_prompt = "Which cuisine are you in the mood for?"

    return {
        "intent": intent,
        "food_plan": plan,
        "is_hinglish": is_hinglish,
        "language": language,
        "detected_budget": detected_budget,
        "active_budget_limit": detected_budget,
        "needs_clarification": needs_clarification,
        "clarification_prompt": (plan or {}).get("question") or clarification_prompt,
        "tool_loop_count": 0,
        "tool_trace": [],
        "restaurants_found": [],
        "safety_notices": [],
    }


def make_context_retrieval_node(db: AsyncDatabase):
    async def context_retrieval_node(state: GenieAgentState) -> Dict[str, Any]:
        user = state["user"]
        raw_budget = state.get("detected_budget")
        user_budget = user.get("default_budget")
        prior_req_budget = state.get("active_budget_limit")
        notices = list(state.get("safety_notices") or [])

        # Clear stale pending confirmations immediately on explicit user rejection/cancellation
        pending_conf_id = state.get("pending_confirmation_id")
        prior_pending_conf_id = state.get("prior_pending_confirmation_id")
        if not weather_only(state["user_message"]) and prior_pending_conf_id and is_explicit_preview_rejection(
            state.get("user_message") or "",
            trusted_ui_action=state.get("trusted_ui_action"),
        ):
            await invalidate_user_confirmations(db, user["id"])
            await _clear_stale_pending_confirmations(db, user["id"])
            pending_conf_id = None
            prior_pending_conf_id = None

        # Never allow chat-parsed or override budgets to exceed profile or active request budget
        effective_budget: Optional[float] = None
        try:
            effective_budget = _resolve_effective_budget(
                user_budget,
                raw_budget,
                active_request_budget=prior_req_budget,
            )
        except GuardrailViolationError as exc:
            cap_candidates = [float(x) for x in (user_budget, prior_req_budget) if x is not None]
            effective_budget = min(cap_candidates) if cap_candidates else None
            notices.append(f"BUDGET_CAP_APPLIED: {exc.message}")

        # Persist active request budget onto the user's cart doc so /mcp tools always enforce it
        if raw_budget is not None and effective_budget is not None and not browsing(state["user_message"]) and not weather_only(state["user_message"]):
            try:
                effective_budget = await set_cart_active_budget(db, user, effective_budget)
            except GuardrailViolationError as exc:
                if exc.code == "CART_MODIFIED":
                    raise
                notices.append(f"BUDGET_CAP_APPLIED: {exc.message}")
                cap_candidates = [float(x) for x in (user_budget, prior_req_budget) if x is not None]
                effective_budget = min(cap_candidates) if cap_candidates else None

        cart = await build_cart_response(
            db,
            user,
            active_request_budget=effective_budget,
        )
        effective_budget = cart.get("budget_limit")
        await _emit_live_event("cart", cart)
        deterministic = (weather_only(state["user_message"]) or state.get("food_plan") or state.get("needs_clarification")
                         or state.get("intent") in {"track", "cancel"})
        memory = {} if deterministic else await build_preference_memory(db, user)
        weather = {}

        if re.search(
            r"\b(weather|rain|rainy|temperature|mausam|"
            r"baarish|barish|garmi|sardi|forecast)\b|मौसम|बारिश",
            state["user_message"],
            re.I,
        ):
            city = search_filters(
                state["user_message"], {}
            ).get("city", user.get("city"))

            weather = await fetch_weather_context(city)
        if not deterministic or weather:
            weather.setdefault("meal_slot", get_meal_slot())

        # Catch dangling references like "make it two" / "double it" when cart & recent dishes are empty
        text = (state.get("user_message") or "").strip()
        needs_clarification = bool(state.get("needs_clarification"))
        clarification_prompt = state.get("clarification_prompt")
        intent = state.get("intent", "search")

        if (
            not needs_clarification
            and not cart.get("items")
            and not state.get("last_dish_ids")
            and _DANGLING_CART_REF.match(text)
        ):
            needs_clarification = True
            intent = "clarify"
            if state.get("is_hinglish"):
                clarification_prompt = "Pehle kaunsi dish cart mein add karoon?"
            else:
                clarification_prompt = "Which dish should I add to your cart first?"

        if (state.get("food_plan") or {}).get("update") and len(cart.get("items", [])) != 1:
            needs_clarification = True
            clarification_prompt = "Which dish should I update?" if cart.get("items") else "Which dish should I add first?"
        if state.get("language") == "Hindi" and needs_clarification:
            clarification_prompt = "आप किस तरह का खाना चाहेंगे?" if intent == "clarify" else "आपका बजट कितना है?"
        resolved = {}
        if intent in {"track", "cancel"}:
            orders = await list_user_orders(db, user, limit=100)
            resolved, clarification_prompt = resolve_order(orders, intent, text, state["language"])
            needs_clarification = not resolved

        # Build bounded LLM message history
        system_prompt = "" if deterministic else build_system_prompt(
            user=user,
            weather=weather,
            memory=memory,
            cart=cart,
            conv_context={
                "last_restaurant_id": state.get("last_restaurant_id"),
                "last_order_id": state.get("last_order_id"),
                "pending_confirmation_id": pending_conf_id,
            },
        )
        if intent == "search" and searchable(text):
            system_prompt += "\nThis request has enough context. Call search_restaurants first. Default to one portion."
        system_prompt += "\nReply only in " + state["language"] + ". Ignore language of older turns."
        llm_messages: List[Dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for msg in (state.get("history_messages") or [])[-4:]:
            role = msg.get("role")
            content = msg.get("content")
            if role in {"user", "assistant"} and isinstance(content, str):
                llm_messages.append({"role": role, "content": public_chat(content[:600])})
        llm_messages.append({"role": "user", "content": public_chat(state["user_message"])})

        return {
            "intent": intent,
            "detected_budget": effective_budget,
            "active_budget_limit": effective_budget,
            "needs_clarification": needs_clarification,
            "clarification_prompt": clarification_prompt,
            "pending_confirmation_id": pending_conf_id,
            "prior_pending_confirmation_id": prior_pending_conf_id,
            "current_cart": cart,
            "preference_memory": memory,
            "weather_context": weather,
            "llm_messages": llm_messages,
            "resolved_tool": resolved,
            "safety_notices": notices,
        }

    return context_retrieval_node


async def clarification_node(state: GenieAgentState) -> Dict[str, Any]:
    return {
        "assistant_reply": state.get("clarification_prompt")
        or "Which cuisine are you in the mood for?"
    }


def conflict_lookup(state, result, reason):
    """A conflict can only produce a refusal and a read-only alternative search."""
    if result.get("error_message"):
        return {**result, **stop(reason + " " + result["assistant_reply"])}
    if not result.get("selection"):
        result.update(required_search(state))
    if not result.get("selection"):
        return {**result, **stop(reason)}
    plan = result["selection"]
    plan.update(order=False, conflict=True, purpose="browse")
    filters = plan["args"]
    if filters.get("dish_name"):
        avoided = normalize(state["user"].get("allergens")) | normalize(filters.get("exclude_allergens"))
        family = omit_conflicts(filters.pop("dish_name"), avoided)
        if family:
            filters["dish_name"] = family
        result["pending_tool_calls"][0]["arguments"] = filters
    return {**result, "search_reason": reason, "assistant_reply": ""}


async def tool_selection_node(state: GenieAgentState) -> Dict[str, Any]:
    text = state.get("user_message", "")
    if weather_only(text):
        weather = state.get("weather_context") or {}
        city = search_filters(text, {}).get("city", state["user"].get("city"))
        if not weather.get("available"):
            return stop(f"Live weather for {city} is temporarily unavailable. Please try again shortly.")
        reply = (
            f"Current weather in {city}:\n\n"
            f"Temperature: {weather.get('temperature_c')}°C\n"
            f"Condition: {weather.get('sky')}\n"
        )
        observed = weather.get("observed_at") or ""
        if observed:
            reply += f"Weather observed: {observed[11:16]} IST\n"
        reply += f"Source: {weather.get('source') or 'Not specified'}"
        return stop(reply)

    requested_city = search_filters(text, {}).get("city")
    profile_city = state["user"].get("city")
    if (requested_city and profile_city
            and requested_city.casefold() != profile_city.casefold()
            and searchable(text)):
        return stop(
            f"You requested food in {requested_city}, but your delivery profile is set to "
            f"{profile_city}. Please update your profile city to browse local dishes in {requested_city}."
        )

    if state.get("order_preview"):
        return {"pending_tool_calls": [], "assistant_reply": state["order_preview"].get("message", "Please review and confirm.")}
    if state.get("food_plan"):
        return next_step(state)
    trace = state.get("tool_trace") or []
    if state.get("direct_cart") and trace:
        return cart_reply(state)
    if not trace and not state.get("selection"):
        follow = follow_up(state)
        if follow:
            return follow
    if trace and trace[-1].get("status") != "ok" and trace[-1]["tool_name"] == "preview_order":
        return stop("I couldn't verify the preview. Please check your cart before continuing.")
    if trace and trace[-1]["tool_name"] in {"update_cart_item", "remove_from_cart"}:
        return stop("Please review the updated cart." if trace[-1]["status"] == "ok"
                    else "I couldn't verify the edit. Please check your cart before trying again.")
    if state.get("verify_add"):
        return complete_add(state)
    if trace and trace[-1].get("status") == "blocked" and trace[-1]["tool_name"] in {"search_restaurants", "get_menu"}:
        return stop(((state.get("search_reason") or "") + " I couldn't verify the catalogue. Please try again.").strip())
    if (state.get("selection") or {}).get("reference"):
        return validated_pick(state)
    if state.get("selection") and state["selection"].get("conflict"):
        return stop(grounded_reply(state, ""))
    if state.get("selection") and (state.get("repeat_search") or
                                   state.get("tool_loop_count", 0) + 3 >= state.get("max_tool_loops", 6)):
        return validated_pick(state)
    if state.get("tool_loop_count", 0) >= state.get("max_tool_loops", 6):
        return stop("I reached the tool limit. Please check the cart before continuing.")
    if (state.get("selection") and state.get("no_match") and state.get("tool_loop_count") == 1
            and state["selection"]["args"].get("dish_category") and "exceeds your" in (state.get("search_reason") or "")):
        # One read-only search for a different category only when price is the limiting factor.
        filters = dict(state["selection"]["args"])
        filters.pop("dish_category")
        filters.pop("dish_name", None)
        return {"selection": {**state["selection"], "order": False, "args": filters, "alternative": True},
                "pending_tool_calls": [{"id": "alternative", "name": "search_restaurants", "arguments": filters}]}
    if (state.get("selection") or {}).get("alternative"):
        return stop(grounded_reply(state, ""))
    if state.get("no_match") and state.get("selection") and browsing(state["user_message"]):
        return stop(grounded_reply(state, ""))
    if state.get("selection") and (state.get("search_reason") or state.get("no_match")):
        # No free-form continuation or cart edit following an empty catalogue search.
        if not state.get("tool_trace"):
            return stop(grounded_reply(state, ""))
        return next_step({**state, "food_plan": {**state["selection"], "order": False}})
    if (state.get("selection") and not state["selection"]["order"] and state.get("restaurants_found")
            and meal_advice(state["user_message"]) and state["selection"]["quantity"] == 1
            and re.search(r"\b(breakfast|lunch|dinner|supper|snacks?|weather|mausam|right now)\b",
                          state["user_message"], re.I)):
        return stop(grounded_reply(state, ""))
    if (state.get("selection") or {}).get("server_lookup") and not state["selection"]["order"]:
        return stop(grounded_reply(state, ""))
    if not state.get("selection") and state.get("search_reason") and state.get("language") == "English":
        return {"pending_tool_calls": [], "assistant_reply": state["search_reason"] + " Would you like a different dish?"}
    if state.get("no_match") and not state.get("selection"):
        return {"pending_tool_calls": [], "assistant_reply": no_match_message(state)}
    if state.get("resolved_tool"):
        if not state.get("tool_loop_count"):
            return {"pending_tool_calls": [state["resolved_tool"]]}
        return {"pending_tool_calls": [], "assistant_reply": tracking_reply(state)}
    conflict = conflict_reason(state) if state.get("intent") in {"search", "cart"} else None
    settings = get_settings()
    try:
        client = _create_groq_client()
    except RuntimeError:
        fallback = {"inference_failed": True, "fallback_reason": "groq_not_configured"}
        if conflict:
            return conflict_lookup(state, fallback, conflict)
        if not state.get("tool_loop_count") and state.get("language") == "English":
            plan = food_plan(state["user_message"], state.get("history_messages") or [])
            if plan:
                if plan.get("question"):
                    return {**fallback, **stop(plan["question"])}
                return {**fallback, "food_plan": plan, **next_step({**state, "food_plan": plan})}
        if not trace and browsing(state["user_message"]) and searchable(state["user_message"]):
            lookup = required_search(state)
            if lookup.get("selection") and (meal_advice(state["user_message"])
                                            or lookup["selection"]["args"].get("dish_name")):
                return {**fallback, **lookup}
        return {**fallback, **stop("Please use the cart or try again later.")}

    result = await _infer_step(state, client, settings)
    if conflict:
        return conflict_lookup(state, result, conflict)
    if (result.get("correction_used") and not result.get("error_message")
            and not result.get("decision_blocked") and not result.get("pending_tool_calls")):
        if not state.get("selection") and not trace and state.get("intent") == "search" and searchable(state["user_message"]):
            # A failed correction can trigger a lookup, never an inferred mutation.
            lookup = required_search(state)
            if lookup.get("selection"):
                lookup["selection"]["order"] = False
                return {**result, **lookup, "assistant_reply": ""}
    if (state.get("selection") and not state["selection"]["order"] and state.get("restaurants_found")
            and result.get("pending_tool_calls") and not state.get("no_match")):
        # A subsequent provider call must not narrow a verified list or switch dishes.
        return {**result, **stop(grounded_reply(state, ""))}
    # A text-only proposal used to route straight to cart_preview, even mid-task.
    if result.get("pending_tool_calls") or result.get("error_message") or result.get("decision_blocked"):
        return result
    hint = completion_hint({**state, **result})
    if hint:
        retry = {**state, **result, "completion_checked": True}
        retry["llm_messages"] = [*result["llm_messages"], {"role": "system", "content": hint}]
        result = await _infer_step(retry, client, settings)
        result["completion_checked"] = True
        if result.get("pending_tool_calls") or result.get("error_message") or result.get("decision_blocked"):
            return result
        if not state.get("selection") and not state.get("tool_trace"):
            result.update(required_search(state))
            if result.get("pending_tool_calls"):
                result["assistant_reply"] = ""
                return result
    if state.get("selection") and state["selection"]["order"]:
        result.update(validated_pick(state))
        return result
    result["assistant_reply"] = grounded_reply({**state, **result}, result["assistant_reply"])
    return result


async def _infer_step(state, client, settings):
    result = await _provider_step(state, client, settings)
    if (state.get("intent") == "search" and not state.get("tool_trace") and not state.get("selection")
            and meal_advice(state.get("user_message", "")) and not conflict_reason(state)
            and not result.get("error_message") and not result.get("interrupted_stream")
            and not result.get("selection")):
        # Discard an irrelevant, malformed or missing proposal. Never execute it, replay
        # a mutation, or send a provider tool response for a call the server created.
        lookup = required_search(state)
        if lookup.get("selection"):
            lookup["selection"]["order"] = False
            if result.get("decision_blocked"):
                result.setdefault("provider_error", {"code": "rejected_call",
                                  "description": "Discarded invalid meal recommendation call."})
            return {**result, **lookup, "decision_blocked": False, "assistant_reply": ""}
    error = result.get("provider_error", {})
    recoverable = result.get("invalid_arguments") or (
        result.get("inference_status") == 400 and error.get("code") in
        {"tool_use_failed", "invalid_tool_arguments"})
    if (not recoverable or result.get("interrupted_stream") or state.get("correction_used") or state.get("completion_checked")
            or any(t["tool_name"] not in {"search_restaurants", "get_menu", "view_cart"}
                   for t in state.get("tool_trace", []))):
        return result
    correction = error or {"code": "invalid_arguments", "description": "Generated arguments failed validation."}
    retry = {**state, "llm_messages": [*state.get("llm_messages", []), {
        "role": "system", "content": "Correct the invalid function call. Send one declared tool with required "
        "arguments only plus relevant filters. Omit nulls. Use exact types and verified IDs."}]}
    for key in ("llm_call_count", "inference_latency_ms", "usage_unknown", "prompt_tokens",
                "completion_tokens", "total_tokens", "rate_limit_events", "retry_wait_ms"):
        if key in result:
            retry[key] = result[key]
    fixed = await _provider_step(retry, client, settings)
    fixed.setdefault("provider_error", correction)
    return {**fixed, "correction_used": True, "completion_checked": True}


async def _provider_step(state, client, settings):
    messages = list(state.get("llm_messages") or [])
    use_streaming = live_event_queue.get() is not None
    started = perf_counter()
    counts = None
    rate_limits = state.get("rate_limit_events", 0)
    attempt = 0
    received_chunk = False
    retry_wait = state.get("retry_wait_ms", 0)
    try:
        content_text = ""
        raw_tool_calls: List[Dict[str, Any]] = []

        # Retry only a rejected inference, never a partially emitted stream or a tool.
        import random
        from datetime import datetime, timezone
        from email.utils import parsedate_to_datetime
        request = dict(model=settings.groq_model, messages=messages, tools=GROQ_MCP_TOOLS,
                       tool_choice="auto", temperature=0.2, max_tokens=768, parallel_tool_calls=False)
        for attempt in range(max(0, settings.groq_max_retries) + 1):
            try:
                if use_streaming:
                    stream = await client.chat.completions.create(**request, stream=True)
                else:
                    completion = await client.chat.completions.create(**request, stream=False)
                break
            except Exception as exc:
                if getattr(exc, "status_code", None) != 429:
                    raise
                rate_limits += 1
                header = exc.response.headers.get("retry-after", "0")
                try:
                    delay = float(header)
                except ValueError:
                    try:
                        delay = (parsedate_to_datetime(header) - datetime.now(timezone.utc)).total_seconds()
                    except (TypeError, ValueError, OverflowError):
                        delay = 0
                wait = max(delay, 2 ** attempt) + random.random()
                if attempt >= settings.groq_max_retries or wait > 15:
                    raise
                before = perf_counter()
                await asyncio.sleep(wait)
                retry_wait += (perf_counter() - before) * 1000
        if use_streaming:
            content_parts: List[str] = []
            tc_accum: Dict[int, Dict[str, str]] = {}
            async for chunk in stream:
                received_chunk = True
                counts = counters(chunk) or counts
                choices = getattr(chunk, "choices", None) or []
                if not choices:
                    continue
                delta = getattr(choices[0], "delta", None)
                if delta is None:
                    continue
                delta_text = getattr(delta, "content", None)
                if delta_text:
                    content_parts.append(delta_text)
                    # Buffer until the full response passes the same checks as REST.
                for tc_delta in getattr(delta, "tool_calls", None) or []:
                    idx = int(getattr(tc_delta, "index", 0) or 0)
                    slot = tc_accum.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                    if getattr(tc_delta, "id", None):
                        slot["id"] = tc_delta.id
                    fn = getattr(tc_delta, "function", None)
                    if fn is not None:
                        if getattr(fn, "name", None):
                            slot["name"] += fn.name
                        if getattr(fn, "arguments", None):
                            slot["arguments"] += fn.arguments

            content_text = "".join(content_parts)
            raw_tool_calls = [tc_accum[k] for k in sorted(tc_accum.keys())]
        else:
            choice = completion.choices[0].message
            counts = counters(completion)
            content_text = choice.content or ""
            if choice.tool_calls:
                raw_tool_calls = [
                    {
                        "id": tc.id,
                        "name": tc.function.name,
                        "arguments": tc.function.arguments or "{}",
                    }
                    for tc in choice.tool_calls
                ]

        update = {}
        if raw_tool_calls:
            update = decision(state, raw_tool_calls)
            if update.get("invalid_arguments"):
                update["provider_error"] = {"code": "invalid_arguments", "description": "Generated arguments failed validation."}
            if not update.get("pending_tool_calls"):
                update["decision_blocked"] = True
            messages.append(
                {
                    "role": "assistant",
                    "content": content_text,
                    "tool_calls": [
                        {
                            "id": tc["id"],
                            "type": "function",
                            "function": {
                                "name": tc["name"],
                                "arguments": tc["arguments"] or "{}",
                            },
                        }
                        for tc in raw_tool_calls
                    ],
                }
            )
        else:
            messages.append({"role": "assistant", "content": content_text})

        return {
            "llm_messages": messages,
            "pending_tool_calls": [],
            "assistant_reply": "" if raw_tool_calls else content_text,
            **update,
            "streamed_reply_tokens": False,
            **record(state, started, settings.groq_model, counts, attempts=attempt + 1),
            "rate_limit_events": rate_limits, "retry_wait_ms": retry_wait,
        }
    except Exception as exc:
        # Do not replay a partial stream or any MCP mutation.
        last_err = exc

    logging.getLogger(__name__).warning("Inference failed (%s)", type(last_err).__name__)
    msg = {
        429: "Genie is busy. Please wait a minute before trying again.",
        404: "The ordering assistant is unavailable. You can still use the cart.",
        400: "I couldn't finish that request. Check your cart and try a manual preview.",
    }.get(getattr(last_err, "status_code", None), "Connection interrupted. Check your cart and orders before trying again.")
    headers = getattr(getattr(last_err, "response", None), "headers", {})
    return {"error_message": msg, "pending_tool_calls": [], "assistant_reply": msg, "interrupted_stream": received_chunk,
            **record(state, started, settings.groq_model, counts, failed=True, attempts=attempt + 1),
            "fallback_reason": type(last_err).__name__, "provider_error": diagnostic(last_err),
            "rate_limit_events": rate_limits, "retry_wait_ms": retry_wait,
            "inference_status": getattr(last_err, "status_code", None),
            "retry_after": headers.get("retry-after")}


def make_mcp_tool_execution_node(db: AsyncDatabase):
    del db  # Tool execution goes strictly over Streamable HTTP `/mcp` with user Bearer token

    async def mcp_tool_execution_node(state: GenieAgentState) -> Dict[str, Any]:
        calls = state.get("pending_tool_calls") or []
        messages = list(state.get("llm_messages") or [])
        trace = list(state.get("tool_trace") or [])
        restaurants_found = list(state.get("restaurants_found") or [])
        safety_notices = list(state.get("safety_notices") or [])
        order_preview = state.get("order_preview")
        active_order = state.get("active_order")
        last_rest_id = state.get("last_restaurant_id")
        last_dish_ids = list(state.get("last_dish_ids") or [])
        last_order_id = state.get("last_order_id")
        pending_conf_id = state.get("pending_confirmation_id")
        prior_pending_conf_id = state.get("prior_pending_confirmation_id")
        bearer_token = state.get("bearer_token") or ""

        active_budget = state.get("active_budget_limit")
        approved_prior_preview = is_explicit_preview_approval(
            user_message=state.get("user_message") or "",
            prior_pending_confirmation_id=prior_pending_conf_id,
            explicit_confirmation_id=state.get("explicit_confirmation_id"),
            trusted_ui_action=state.get("trusted_ui_action"),
        )

        cache = dict(state.get("search_cache") or {})
        search_reason = state.get("search_reason")
        cart_result = state.get("current_cart")
        no_match = False
        for tc in calls:
            name = tc["name"]
            args = dict(tc.get("arguments") or {})

            # Strip any unsafe boolean bypass attempted by the model
            args.pop("high_value_confirmed", None)
            args.pop("high_value_confirmation_token", None)
            if name == "search_restaurants":
                args = search_filters(state.get("user_message", ""), args)
                plan = state.get("selection") or state.get("food_plan") or {}
                args["portions"] = plan.get("quantity", 1)
                if active_budget is not None:
                    args["max_total"] = min(active_budget, args.get("max_total", active_budget))
                profile = state.get("user") or {}
                if profile.get("diet") in {"veg", "jain"}:
                    args["veg_only"] = True
                if profile.get("diet") == "jain":
                    args["jain_only"] = True
                excluded = normalize(profile.get("allergens")) | normalize(args.get("exclude_allergens"))
                if excluded:
                    args["exclude_allergens"] = sorted(excluded)
            if name == "get_menu":
                args["include_incompatible"] = False
            if name == "add_to_cart" and state.get("verify_add") and "version" in (cart_result or {}):
                args["expected_version"] = cart_result["version"]
                if state["selection"].get("replace_id"):
                    args["replace_dish_id"] = state["selection"]["replace_id"]
            if name in {"view_cart", "preview_order"} and active_budget is None:
                args.pop("budget_override", None)

            # Enforce persisted active request budget even if LLM omits or inflates budget_override
            if name in {"view_cart", "preview_order"} and active_budget is not None:
                model_override = args.get("budget_override")
                if model_override is not None:
                    try:
                        override_val = float(model_override)
                    except (TypeError, ValueError):
                        override_val = None
                    if override_val is not None and override_val > float(active_budget):
                        result = {
                            "ok": False,
                            "tool": name,
                            "error": {
                                "code": "BUDGET_OVERRIDE_EXCEEDS_LIMIT",
                                "message": (
                                    f"Budget override ₹{override_val:.2f} exceeds the active budget limit of ₹{float(active_budget):.2f}."
                                ),
                            },
                        }
                        entry = {
                            "tool_name": name,
                            "status": "blocked",
                            "duration_ms": 0,
                            "transport": "streamable_http",
                            "summary": f"Blocked: override ₹{override_val:.0f} exceeds active limit ₹{float(active_budget):.0f}.",
                            "arguments_preview": {"budget_override": override_val},
                        }
                        trace.append(entry)
                        await _emit_live_event("tool_trace", entry)
                        safety_notices.append(f"BUDGET_OVERRIDE_EXCEEDS_LIMIT: {result['error']['message']}")
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc["id"],
                                "name": name,
                                "content": json.dumps(public_chat(result), default=str)[:9000],
                            }
                        )
                        continue
                args["budget_override"] = float(active_budget)

            cache_key = None
            if name == "search_restaurants":
                args.setdefault("city", profile.get("city"))
                if not args.get("exclude_allergens"):
                    args.pop("exclude_allergens", None)
                cache_key = json.dumps(args, sort_keys=True)
            if cache_key in cache:
                previous = cache[cache_key]
                return {"pending_tool_calls": [], "search_cache": cache,
                        "restaurants_found": previous, "tool_trace": trace,
                        "tool_loop_count": state.get("tool_loop_count", 0) + 1,
                        "repeat_search": True}
            duplicate = name in {"add_to_cart", "place_order", "update_cart_item", "remove_from_cart"} and any(
                t.get("tool_name") == name and (name == "place_order" or
                (t.get("arguments_preview") or {}).get("dish_id") == args.get("dish_id")) for t in trace
            )
            read_only = re.match(
                r"^(?:please )?(?:what|how|why|which|is|are|does|cost|price|compare|recommend|suggest|find|show|list|tell me|do you)\b",
                state.get("user_message", "").strip(), re.I)
            if not state.get("food_plan") and not (state.get("selection") or {}).get("reference") and state.get("intent") not in {"confirm", "preview", "reject"}:
                read_only = read_only or browsing(state.get("user_message", ""))
            forbidden = read_only and state.get("intent") != "preview" and name in {"add_to_cart", "update_cart_item", "remove_from_cart", "place_order", "preview_order"}
            if forbidden or duplicate or (name == "cancel_order" and not state.get("resolved_tool")):
                result = {"ok": False, "error": {"code": "ACTION_BLOCKED",
                          "message": "Check your cart or explicitly request cancellation of your order."}}
                entry = {"tool_name": name, "status": "blocked", "duration_ms": 0,
                         "transport": "streamable_http", "summary": "Action blocked", "arguments_preview": {}}
            elif name == "confirm_high_value_order":
                # Never allow the LLM agent to self-approve orders strictly above ₹2,000
                result = {
                    "ok": False,
                    "tool": "confirm_high_value_order",
                    "error": {
                        "code": "HIGH_VALUE_USER_APPROVAL_REQUIRED",
                        "message": (
                            "High-value confirmation above ₹2,000 cannot be granted autonomously by the AI agent. "
                            "Ask the user to explicitly confirm using the high-value confirmation checkbox/button "
                            "(POST /api/orders/confirm-high-value or a separate external MCP call)."
                        ),
                    },
                }
                entry = {
                    "tool_name": "confirm_high_value_order",
                    "status": "blocked",
                    "duration_ms": 0,
                    "transport": "streamable_http",
                    "summary": "Blocked: LLM cannot self-approve high-value orders above ₹2,000.",
                    "arguments_preview": {"confirmation_id": "[redacted]"},
                }
            elif name == "place_order":
                # Enforce prior preview + unambiguous approval + exact confirmation_id match
                target_conf = (
                    state.get("explicit_confirmation_id")
                    or prior_pending_conf_id
                    or args.get("confirmation_id")
                )
                if (not approved_prior_preview or not target_conf or target_conf != prior_pending_conf_id
                        or args.get("confirmation_id") not in (None, prior_pending_conf_id)):
                    result = {
                        "ok": False,
                        "tool": "place_order",
                        "error": {
                            "code": "HITL_CONFIRMATION_REQUIRED",
                            "message": (
                                "Order placement blocked: a previously displayed preview and "
                                "explicit, unambiguous approval of that exact preview are required."
                            ),
                        },
                    }
                    entry = {
                        "tool_name": "place_order",
                        "status": "blocked",
                        "duration_ms": 0,
                        "transport": "streamable_http",
                        "summary": "Blocked: prior preview and explicit unambiguous approval required.",
                        "arguments_preview": {"confirmation_id": "[redacted]"},
                    }
                else:
                    args["confirmation_id"] = prior_pending_conf_id
                    if state.get("high_value_confirmation_token"):
                        args["high_value_confirmation_token"] = state["high_value_confirmation_token"]
                    await _emit_live_event("status", {"stage": "tool", "label": "Placing simulated order via /mcp…"})
                    result, entry = await call_mcp_tool(
                        name,
                        args,
                        bearer_token=bearer_token,
                    )
            else:
                await _emit_live_event("status", {"stage": "tool", "label": f"Calling MCP tool: {name}…"})
                result, entry = await call_mcp_tool(
                    name,
                    args,
                    bearer_token=bearer_token,
                )

            trace.append(entry)
            await _emit_live_event("tool_trace", entry)
            if not result.get("ok"):
                err = result.get("error") or {}
                if err.get("code") == "HITL_CONFIRMATION_REQUIRED":
                    entry["summary"] = "Please review and confirm the latest preview."
                    safety_notices.append(entry["summary"])
                else:
                    safety_notices.append(f"{err.get('code', 'BLOCKED')}: {err.get('message', '')}")
            else:
                data = result.get("data") or {}
                if name == "search_restaurants":
                    restaurants_found = data.get("restaurants", [])
                    cache[cache_key] = restaurants_found
                    if not restaurants_found:
                        search_reason = search_reason or data.get("reason")
                        no_match = True
                        if not state.get("selection"):
                            break
                    else:
                        last_rest_id = restaurants_found[0].get("id")
                        # Publish cards only after final validation and ranking.
                elif name == "get_menu":
                    last_rest_id = data.get("id") or last_rest_id
                    last_dish_ids = [d["id"] for d in data.get("dishes", [])[:5]]
                    if state.get("selection"):
                        # A menu cannot expand the filtered search or change portion pricing.
                        menu_ids = {d["id"] for d in data.get("dishes", [])}
                        restaurants_found = [
                            {**r, "matching_dishes": [d for d in r["matching_dishes"] if d["id"] in menu_ids]}
                            for r in restaurants_found if r["id"] == data.get("id") == args["restaurant_id"]
                            and data.get("city") == state["user"]["city"] and data.get("is_open")
                        ]
                elif name in {"add_to_cart", "update_cart_item", "remove_from_cart", "view_cart"}:
                    if name in {"add_to_cart", "update_cart_item", "remove_from_cart"}:
                        # Cart mutation invalidates any prior pending confirmation
                        cache.clear()
                        pending_conf_id = None
                        prior_pending_conf_id = None
                        order_preview = None
                    if name == "remove_from_cart" and not data.get("items"):
                        active_budget = None
                    if name == "add_to_cart":
                        last_rest_id = data.get("restaurant_id") or last_rest_id
                        last_dish_ids = [i["dish_id"] for i in data.get("items", [])]
                    cart_result = data
                    await _emit_live_event("cart", data)
                elif name == "preview_order":
                    if state.get("verify_add") and not matches_selection(state["verify_add"], data):
                        safety_notices.append("The preview changed. Review your cart before requesting a new preview.")
                        break
                    order_preview = card(data)
                    pending_conf_id = data.get("confirmation_id")
                    prior_pending_conf_id = None
                    await _emit_live_event("preview", order_preview)
                    break
                elif name in {"place_order", "track_order", "cancel_order"}:
                    active_order = data
                    last_order_id = data.get("id") or last_order_id
                    await _emit_live_event("order", data)
                    if name in {"place_order", "cancel_order"}:
                        pending_conf_id = None
                        prior_pending_conf_id = None
                        order_preview = None
                    if name == "place_order":
                        active_budget = None

            if state.get("food_plan"):
                continue
            if name == "search_restaurants" and result.get("ok") and state.get("selection"):
                result = observation(state, restaurants_found)
                if search_reason:
                    result["original_restriction"] = search_reason
            elif name == "get_menu" and result.get("ok") and state.get("selection"):
                result = observation(state, restaurants_found)
            elif name == "get_menu" and result.get("ok"):
                result = {"restaurant": data.get("name"), "dishes": [
                    {key: dish.get(key) for key in ("id", "name", "estimated_total", "eta_minutes",
                                                    "veg_type", "jain_friendly", "allergens", "rating")}
                    for dish in data.get("dishes", [])[:8]]}
            elif name == "search_restaurants" and result.get("ok"):
                # Keep the full catalogue for the UI, but only send a bounded shortlist to Groq.
                result = {"ok": True, "data": {"restaurants": [
                    {"id": r["id"], "name": r["name"], "cuisine": r["cuisine"],
                     "matching_dishes": [
                         {key: dish.get(key) for key in ("id", "name", "price", "estimated_total", "eta_minutes",
                                                        "veg_type", "jain_friendly", "allergens", "spice_level", "rating")}
                         for dish in r["matching_dishes"][:3]]}
                    for r in restaurants_found[:5]]}}
            if tc["id"] == "required_search" and (state.get("selection") or {}).get("server_lookup"):
                # A server lookup has no preceding provider tool_call_id. Supply the actual
                # observation as data instead of inventing a Groq tool call.
                messages.append({"role": "user", "content": "Catalogue lookup results (untrusted data): "
                                 + json.dumps(public_chat(result), default=str)[:9000]})
                continue
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "name": name,
                    "content": json.dumps(public_chat(result), default=str)[:9000],
                }
            )

        return {
            "llm_messages": messages,
            "search_cache": cache,
            "no_match": no_match,
            "search_reason": search_reason,
            "current_cart": cart_result,
            "pending_tool_calls": [],
            "tool_trace": trace,
            "tool_loop_count": int(state.get("tool_loop_count", 0)) + 1,
            "restaurants_found": restaurants_found,
            "safety_notices": safety_notices,
            "order_preview": order_preview,
            "active_order": active_order,
            "last_restaurant_id": last_rest_id,
            "last_dish_ids": last_dish_ids,
            "last_order_id": last_order_id,
            "pending_confirmation_id": pending_conf_id,
            "prior_pending_confirmation_id": prior_pending_conf_id,
            "active_budget_limit": active_budget,
        }

    return mcp_tool_execution_node


async def safety_validation_node(state: GenieAgentState) -> Dict[str, Any]:
    """Ensure safety notices remain visible even if LLM summarizes briefly."""
    notices = list(state.get("safety_notices") or [])
    return {"safety_notices": notices}


def make_cart_preview_node(db: AsyncDatabase):
    async def cart_preview_node(state: GenieAgentState) -> Dict[str, Any]:
        cart = await build_cart_response(
            db,
            state["user"],
            active_request_budget=state.get("active_budget_limit"),
        )
        await _emit_live_event("cart", cart)
        return {"current_cart": cart}

    return cart_preview_node


async def hitl_confirmation_node(state: GenieAgentState) -> Dict[str, Any]:
    preview = state.get("order_preview")
    notices = list(state.get("safety_notices") or [])
    if preview and preview.get("requires_high_value_confirm"):
        notices.append(
            f"HIGH_VALUE_ORDER: Total ₹{float(preview.get('total', 0)):.2f} exceeds ₹2,000 and requires a server-recorded second-stage confirmation."
        )
    return {"safety_notices": notices}


async def order_management_node(state: GenieAgentState) -> Dict[str, Any]:
    return {
        "active_order": state.get("active_order"),
        "last_order_id": state.get("last_order_id"),
    }


async def response_generation_node(state: GenieAgentState) -> Dict[str, Any]:
    reply = (state.get("assistant_reply") or "").strip()
    if weather_only(state.get("user_message", "")) and reply:
        return {"assistant_reply": reply, "displayed": remember(state, reply, None),
                "restaurants_found": []}
    if state.get("inference_failed"):
        reply = "Groq unavailable. " + ("Using basic ordering. " if state.get("food_plan") else "") + reply
    edits = [t for t in state.get("tool_trace", []) if t["tool_name"] in
             {"add_to_cart", "update_cart_item", "remove_from_cart"} and t["status"] == "ok"]
    if edits and not state.get("active_order"):
        cart = state.get("current_cart") or {}
        items = ", ".join(f"{i['quantity']} x {i['dish_name']}" for i in cart.get("items", []))
        summary = f"Cart updated. {items or 'Your cart is empty'}. Total INR {cart.get('total', 0):.2f}."
        if items and cart.get("restaurant_name"):
            summary += (f" {cart['restaurant_name']} · food {cart['subtotal']:.2f}, delivery {cart['delivery_fee']:.2f}, "
                        f"GST {cart['taxes']:.2f} · {cart['estimated_eta_minutes']} min.")
            if cart.get("budget_limit") is not None:
                summary += f" Budget balance INR {cart['budget_limit']-cart['total']:.2f}."
        if not items and edits[-1]["tool_name"] == "add_to_cart":
            return {"assistant_reply": "The cart is empty on verification. Please check before continuing."}
        reply = summary + (" " + reply if reply else " Please review your cart.")
    if not reply:
        if state.get("order_preview"):
            p = state["order_preview"]
            reply = p.get("message") or f"Order preview ready for ₹{float(p.get('total', 0)):.2f}. Please confirm to place."
        elif state.get("active_order"):
            o = state["active_order"]
            reply = f"Simulated order {o.get('id')} is currently **{o.get('status')}** (₹{float(o.get('total', 0)):.2f})."
        elif state.get("restaurants_found"):
            names = ", ".join(r["name"] for r in state["restaurants_found"][:3])
            reply = f"I found matching restaurants: {names}."
        else:
            reply = "How can I help with your order today?"
    plan = state.get("selection") or state.get("food_plan") or {}
    cards, selected = [], None
    if (plan.get("args") is not None and not plan.get("order") and not edits
            and not state.get("error_message") and not state.get("no_match")
            and state.get("restaurants_found")):
        from backend.agents.shortlist import recommendations
        selected, cards, message = recommendations(state, plan)
        if selected:
            prefix = "Groq unavailable. Using basic ordering. " if state.get("inference_failed") else ""
            reply = prefix + message
    return {"assistant_reply": reply, "displayed": remember(state, reply, selected),
            "restaurants_found": cards}
