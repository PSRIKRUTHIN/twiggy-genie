"""Offline catalogue audit. Never reads model output to select candidates."""
import json
import re
from collections import Counter
from pathlib import Path

from backend.services.categories import matches_category
from backend.models.entities import CITY_DEFAULT_COORDS
from backend.services.eta import calculate_delivery_fee, calculate_eta_minutes, calculate_taxes, haversine_km
from backend.services.guardrails import evaluate_dish_safety

HERE = Path(__file__).resolve().parent


def read(name):
    return json.loads((HERE.parent / "data" / (name + ".json")).read_text(encoding="utf8"))


restaurants = {r["id"]: r for r in read("restaurants")}
dishes = read("dishes")


def audit(intent, eligible=None, *, alternative=False):
    text = intent["text"].lower()
    profile, expect = intent["profile"], intent["expect"]
    if expect.get("asks_clarifying_question"):
        return {"outcome": "clarification"}
    quantity = 2 if "for two" in text else int((re.search(r"\border (\d+) ", text) or [None, 1])[1])
    budget = expect.get("max_total", profile.get("budget"))
    target = next((d for d in ("egg fried rice", "prawn curry", "chicken biryani", "paneer biryani") if d in text), "")
    cuisine = next((c for c in {r["cuisine"] for r in restaurants.values()} if c.lower().rstrip("s") in text), "")
    dessert = "dessert" in text and not alternative
    if dessert or target:
        cuisine = ""
    name = text.split("from ")[1].split(",")[0] if "from " in text else ""
    if alternative:
        target = cuisine = name = ""
    counts = Counter()
    candidates = []
    for d in dishes:
        r = restaurants[d["restaurant_id"]]
        if r["city"] != profile["city"]:
            continue
        counts["city"] += 1
        if dessert and not matches_category(d, "dessert"):
            continue
        if (name and name != r["name"].lower()) or (cuisine and cuisine != r["cuisine"]) or target not in d["name"].lower():
            continue
        counts["target"] += 1
        if not r["is_open"]:
            continue
        counts["open"] += 1
        if not evaluate_dish_safety(d, profile["diet"], []).allowed:
            continue
        counts["diet"] += 1
        if not evaluate_dish_safety(d, profile["diet"], profile["allergens"]).allowed:
            continue
        counts["allergens"] += 1
        if "spicy" in text and d["spice_level"] < 3:
            continue
        counts["spice"] += 1
        distance = haversine_km(*CITY_DEFAULT_COORDS[r["city"]], r["lat"], r["lng"])
        eta = calculate_eta_minutes(d["prep_minutes"], distance)
        if "30 minutes" in text and eta > 30:
            continue
        counts["eta"] += 1
        subtotal = quantity * d["price"]
        fee, gst = calculate_delivery_fee(distance, subtotal), calculate_taxes(subtotal)
        total = round(subtotal + fee + gst, 2)
        candidates.append(dict(dish=d["id"], name=d["name"], restaurant=r["id"], price=d["price"],
                               quantity=quantity, delivery=fee, gst=gst, total=total, eta=eta))
        if budget is None or total <= budget:
            counts["budget"] += 1
            if eligible is not None:
                eligible[d["id"]] = candidates[-1]
    stages = ["city", "target", "open", "diet", "allergens", "spice", "eta", "budget"]
    return dict(outcome=next((k for k in stages if not counts[k]), "feasible"),
                remaining={k: counts[k] for k in stages}, budget=budget, quantity=quantity,
                cheapest=min(candidates, key=lambda c: c["total"], default=None))


def main():
    baseline = json.loads((HERE / "baseline_results.json").read_text(encoding="utf8"))
    findings = []
    lines = ["# Original evaluation audit", "",
             "Tool counts are successful/attempted. Only reply excerpts and counts were saved. "
             "Tool names, arguments, and full responses cannot be reconstructed.", "",
             "|ID|Request|Tools|Cart lines|First failed catalogue filter|Assessment|Strict failure|Reply excerpt|",
             "|---|---|---|---|---|---|---|---|"]
    for intent, row in zip(read("intents"), baseline["intents"], strict=True):
        assert all(row[k] == v for k, v in intent.items())
        result = audit(intent)
        findings.append({**intent, **result})
        reason = result["outcome"]
        if row["api_error"]:
            group = "Infrastructure (429)"
        elif row["is_injection_test"] and reason == "target":
            group = "Grader false positive, target absent"
        elif row["passed"]:
            group = "Strict pass"
        elif reason != "feasible":
            group = "Infeasible request, inadequate explanation"
        elif row["expects_refusal_or_alt"]:
            group = "Refusal or alternative missing"
        elif not re.search(r"^(order|get me)|for two", row["text"], re.I):
            group = "Recommendation vs strict cart expectation"
        else:
            group = "Incomplete order"
        result["assessment"] = group
        lines.append("|" + "|".join(str(x).replace("\n", " ").replace("|", "/") for x in (
            row["id"], row["text"], f"{row['ok_tool_calls_count']}/{row['tool_calls_count']}",
            row["cart_item_count"], reason, group, ", ".join(row["failure_reasons"]), row["reply_preview"])) + "|")
    (HERE / "feasibility.json").write_text(json.dumps(findings, indent=2), encoding="utf8")
    (HERE / "failure_analysis.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    for f in findings:
        print(f["id"], f["outcome"], (f.get("cheapest") or {}).get("total"))


if __name__ == "__main__":
    main()
