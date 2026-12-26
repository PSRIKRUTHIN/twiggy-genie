"""Account-scoped order routing, independent of conversation memory."""
import re
from datetime import datetime, timedelta, timezone


def resolve_order(orders, intent, text, language):
    active = [o for o in orders if o["status"] not in {"DELIVERED", "CANCELLED"}]
    explicit = re.search(r"\bORD-[A-Z0-9-]+\b", text, re.I)
    choices = active or orders[:1]
    if re.search(r"\blatest\b", text, re.I):
        choices = orders[:1]
    if explicit:
        choices = [o for o in orders if o["id"] == explicit[0].upper()]
    if len(choices) != 1:
        prompts = (("Which order do you mean", "Kaunsa order", "कौन सा ऑर्डर")
                   if choices else ("No matching orders found.", "Koi order nahi mila.", "कोई ऑर्डर नहीं मिला।"))
        prompt = prompts[("English", "Roman Hinglish", "Hindi").index(language)]
        return {}, prompt + (" — " + ", ".join(o["id"] for o in choices) + "?" if choices else "")
    order = choices[0]
    cancel = intent == "cancel" and order in active
    return {"name": "cancel_order" if cancel else "track_order",
            "id": "account_order", "arguments": {"order_id": order["id"]}}, None


def tracking_reply(state):
    order = state.get("active_order")
    if not order:
        return state["safety_notices"][-1]
    seconds = order.get("simulation_remaining_seconds", 0)
    label = {"English": "Simulation time left", "Roman Hinglish": "Simulation mein baaki",
             "Hindi": "सिमुलेशन में शेष"}[state["language"]]
    suffix = f" · {label} {seconds // 60}:{seconds % 60:02d}" if seconds else ""
    if order.get("placed_at"):
        placed = datetime.fromisoformat(order["placed_at"]).astimezone(timezone(timedelta(hours=5, minutes=30)))
        suffix += placed.strftime(" · %d %b %Y, %I:%M %p IST")
    return f'{order["id"]} · **{order["status"]}**{suffix}'
