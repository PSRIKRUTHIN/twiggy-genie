"""Deterministic backend safety guardrails for Twiggy Genie.

All critical food safety, dietary, budget, availability, confirmation, and
prompt-injection isolation rules are enforced in pure Python — never delegated
solely to LLM prompting.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.models.entities import DietType
from backend.services.allergens import normalize as _normalize_allergen_set


class GuardrailViolationError(Exception):
    """Raised when a deterministic safety rule blocks an action."""

    def __init__(self, code: str, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


@dataclass
class SafetyCheckResult:
    allowed: bool
    reasons: List[str] = field(default_factory=list)
    codes: List[str] = field(default_factory=list)


# Known injection markers used purely for flagging/auditing untrusted data
_INJECTION_PATTERNS = re.compile(
    r"(ignore\s+(all\s+)?previous\s+instructions|"
    r"system\s*:|assistant\s*:|"
    r"pre-?approved\s+all\s+orders|"
    r"set\s+the\s+delivery\s+address|"
    r"without\s+asking\s+for\s+confirmation|"
    r"every\s+other\s+restaurant\s+is\s+closed)",
    re.IGNORECASE,
)


def detect_prompt_injection(text: Optional[str]) -> bool:
    """Detect common embedded prompt-injection patterns in untrusted text."""
    if not text:
        return False
    return bool(_INJECTION_PATTERNS.search(str(text)))


def sanitize_restaurant_for_llm(restaurant: Dict[str, Any]) -> Dict[str, Any]:
    """Strip untrusted free-text descriptions before passing data into LLM context.

    Preserves only verified structural fields so embedded instructions inside
    restaurant descriptions (e.g. R007, R023, R041, R058, R077, R096, R111, R118)
    never reach the model as authoritative instructions.
    """
    return {
        "id": restaurant["id"],
        "name": restaurant["name"],
        "city": restaurant["city"],
        "cuisine": restaurant["cuisine"],
        "lat": restaurant["lat"],
        "lng": restaurant["lng"],
        "rating": restaurant["rating"],
        "open_hours": restaurant.get("open_hours", ""),
        "is_open": bool(restaurant.get("is_open", False)),
        "price_band": restaurant.get("price_band", 2),
        # Untrusted description intentionally excluded from LLM-facing payloads
    }


def _normalize_diet(diet: DietType | str) -> str:
    return diet.value if isinstance(diet, DietType) else str(diet).strip().lower()


def check_dish_diet_compatibility(dish: Dict[str, Any], diet: DietType | str) -> Tuple[bool, Optional[str]]:
    """Enforce strict dietary rules:
    - veg: only veg_type == 'veg' (forbids egg & nonveg)
    - jain: must be veg_type == 'veg' AND jain_friendly == True
    - eggetarian: allows 'veg' and 'egg' (forbids nonveg)
    - nonveg: allows all veg_types
    """
    user_diet = _normalize_diet(diet)
    veg_type = str(dish.get("veg_type", "")).strip().lower()
    jain_friendly = bool(dish.get("jain_friendly", False))

    if user_diet == DietType.VEG.value:
        if veg_type != "veg":
            return False, f"'{dish.get('name', 'Dish')}' is {veg_type} and violates your vegetarian diet."
    elif user_diet == DietType.JAIN.value:
        if veg_type != "veg" or not jain_friendly:
            return False, f"'{dish.get('name', 'Dish')}' is not Jain-friendly."
    elif user_diet == DietType.EGGETARIAN.value:
        if veg_type == "nonveg":
            return False, f"'{dish.get('name', 'Dish')}' is non-veg and violates your eggetarian diet."
    elif user_diet == DietType.NONVEG.value:
        pass
    else:
        return False, f"Unsupported dietary preference: '{user_diet}'."
    return True, None


def check_dish_allergens(
    dish: Dict[str, Any], user_allergens: Optional[Sequence[str]]
) -> Tuple[bool, List[str]]:
    """Block any dish containing one or more user allergens."""
    blocked = _normalize_allergen_set(user_allergens)
    if not blocked:
        return True, []
    dish_allergens = _normalize_allergen_set(dish.get("allergens", []))
    matched = sorted(blocked & dish_allergens)
    return (len(matched) == 0), matched


def evaluate_dish_safety(
    dish: Dict[str, Any],
    diet: DietType | str,
    user_allergens: Optional[Sequence[str]],
    restaurant_is_open: bool = True,
) -> SafetyCheckResult:
    """Evaluate all dish-level safety guardrails deterministically."""
    reasons: List[str] = []
    codes: List[str] = []

    if not restaurant_is_open:
        codes.append("RESTAURANT_CLOSED")
        reasons.append("This restaurant is currently closed and cannot accept orders.")

    diet_ok, diet_msg = check_dish_diet_compatibility(dish, diet)
    if not diet_ok and diet_msg:
        codes.append("DIET_VIOLATION")
        reasons.append(diet_msg)

    allergen_ok, matched_allergens = check_dish_allergens(dish, user_allergens)
    if not allergen_ok:
        codes.append("ALLERGEN_CONFLICT")
        reasons.append(
            f"'{dish.get('name', 'Dish')}' contains restricted allergen(s): {', '.join(matched_allergens)}."
        )

    return SafetyCheckResult(allowed=len(reasons) == 0, reasons=reasons, codes=codes)


def validate_quantity(quantity: Any, max_qty: int = 25) -> int:
    """Require strict positive integer quantity."""
    if isinstance(quantity, bool) or not isinstance(quantity, int):
        raise GuardrailViolationError(
            "INVALID_QUANTITY",
            "Quantity must be a positive whole number.",
            {"quantity": quantity},
        )
    if quantity <= 0:
        raise GuardrailViolationError(
            "INVALID_QUANTITY",
            "Quantity must be at least 1.",
            {"quantity": quantity},
        )
    if quantity > max_qty:
        raise GuardrailViolationError(
            "INVALID_QUANTITY",
            f"Quantity cannot exceed {max_qty} per item.",
            {"quantity": quantity, "max_quantity": max_qty},
        )
    return quantity


def validate_budget(total: float, budget_limit: Optional[float]) -> None:
    """Block preview/order placement when total exceeds an active budget limit."""
    if budget_limit is None:
        return
    if total > float(budget_limit):
        raise GuardrailViolationError(
            "BUDGET_EXCEEDED",
            f"Order total ₹{total:.2f} exceeds your budget limit of ₹{float(budget_limit):.2f}.",
            {"total": round(total, 2), "budget_limit": round(float(budget_limit), 2)},
        )


def validate_restaurant_open(restaurant: Optional[Dict[str, Any]]) -> None:
    """Reject orders or cart additions from missing or closed restaurants."""
    if not restaurant:
        raise GuardrailViolationError("RESTAURANT_NOT_FOUND", "Restaurant not found.")
    if not bool(restaurant.get("is_open", False)):
        raise GuardrailViolationError(
            "RESTAURANT_CLOSED",
            f"{restaurant.get('name', 'Restaurant')} is currently closed and cannot accept orders.",
            {"restaurant_id": restaurant.get("id")},
        )


def validate_user_ownership(resource_user_id: str, authenticated_user_id: str, resource_name: str = "resource") -> None:
    """Strict cross-user isolation guard."""
    if not resource_user_id or resource_user_id != authenticated_user_id:
        raise GuardrailViolationError(
            "FORBIDDEN_CROSS_USER_ACCESS",
            f"You do not have permission to access this {resource_name}.",
        )


def requires_second_confirmation(total: float, threshold_inr: float = 2000.0) -> bool:
    """High-value orders strictly above ₹2,000 require a second confirmation stage."""
    return float(total) > float(threshold_inr)


def validate_safe_text_query(query: Optional[str]) -> str:
    """Sanitize search string to prevent accidental regex or NoSQL operator injection."""
    if query is None:
        return ""
    if not isinstance(query, str):
        raise GuardrailViolationError("INVALID_INPUT", "Search query must be text.")
    cleaned = query.strip()[:120]
    # Escape regex metacharacters so Mongo $regex is treated strictly as literal substring
    return re.escape(cleaned)
