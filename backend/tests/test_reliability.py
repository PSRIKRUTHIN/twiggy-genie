"""Provider-independent safety and completion regressions."""
import json
from unittest.mock import AsyncMock

import pytest

from backend.agents import nodes
from backend.agents.planner import conflict_reason, decision, validated_pick
from backend.services.allergens import mentions
from backend.services.guardrails import check_dish_allergens
from evals.metrics import compute_eval_metrics
from evals.run_evals import infrastructure_ids


def call(state, name, **args):
    return decision(state, [dict(name=name, arguments=json.dumps(args), id="fixture")])


@pytest.mark.parametrize("name,allergen", [
    ("scrambled eggs", "egg"), ("groundnut chutney", "peanut"), ("cashew gravy", "tree_nut"),
    ("tofu rolls", "soy"), ("shrimp broth", "shellfish"), ("wheat wraps", "gluten"),
    ("paneer tikka", "dairy"),
])
def test_conflicts(name, allergen):
    state = dict(user_message=f"Please bring me {name}", user=dict(allergens=[allergen], city="Pune"))
    assert allergen.replace("_", " ") in conflict_reason(state)
    assert not call(state, "search_restaurants", purpose="dish", dish_name=name)["selection"]["order"]


@pytest.mark.parametrize("text", ["eggless sponge", "egg-free noodles", "no eggs", "biryani without egg",
                                  "I am allergic to eggs", "avoid soy and eggs", "egg‑free wrap"])
def test_exclusions(text):
    included, excluded = mentions(text)
    assert "egg" not in included and "egg" in excluded
    assert not mentions("eggplant with nutmeg")[0]
    assert not check_dish_allergens({"allergens": ["Tree nuts"]}, ["cashews"])[0]


def turn(text, city="Delhi"):
    state = dict(user_message=text, intent="search", current_cart={}, user=dict(
        diet="jain", allergens=["gluten"], city=city))
    state.update(call(state, "search_restaurants", purpose="meal"))
    dish = dict(id="D5", name="Millet Bowl", restaurant_id="R4", restaurant_name="Cafe Four",
                jain_friendly=True, veg_type="veg", allergens=[], spice_level=1, rating=4,
                safety_compatible=True, distance_km=2, price=80, eta_minutes=21)
    state["restaurants_found"] = [dict(id="R4", name="Cafe Four", city=city, is_open=True,
                                       matching_dishes=[dish])]
    return state


def test_unique_menu_and_dish():
    state = turn("Choose a gluten-free Jain supper for three")
    menu = call(state, "get_menu", restaurant_id=" cafe FOUR ")
    assert menu["pending_tool_calls"][0]["arguments"]["restaurant_id"] == "R4"
    for rid in ("R404", "Cafe", "R3"):
        assert not call(state, "get_menu", restaurant_id=rid)["pending_tool_calls"]
    assert not call(state, "add_to_cart", dish_id="D7", quantity=3)["pending_tool_calls"]
    assert call(state, "add_to_cart", dish_id="Millet Bowl", quantity=3)["verify_add"]["dish_id"] == "D5"
    state["restaurants_found"].append(dict(state["restaurants_found"][0], id="R3"))
    assert not call(state, "get_menu", restaurant_id="Cafe Four")["pending_tool_calls"]
    state["restaurants_found"][0]["city"] = "Mumbai"
    assert not call(state, "get_menu", restaurant_id="R4")["pending_tool_calls"]


def test_authorization():
    state = turn("Only recommend a vegetarian milk-free dinner", "Mumbai")
    assert "dairy" in state["selection"]["args"]["exclude_allergens"]
    result = call(state, "add_to_cart", dish_id="D5", quantity=1)
    assert not result["pending_tool_calls"]
    assert all(word in result["assistant_reply"] for word in ("Cafe Four", "INR", "21 min"))
    order = turn("Pick a gluten-free Jain lunch for two")
    assert validated_pick(order)["verify_add"]["quantity"] == 2
    order["restaurants_found"][0]["matching_dishes"][0]["allergens"] = ["wheat"]
    assert not validated_pick(order)["pending_tool_calls"]


@pytest.mark.asyncio
async def test_search_cache_and_reply(monkeypatch):
    state = turn("Choose a Jain dinner for me")
    name = "search_restaurants"
    mock = AsyncMock(return_value=({"ok": True, "data": {"restaurants": state["restaurants_found"]}},
                                   {"tool_name": name, "status": "ok"}))
    monkeypatch.setattr(nodes, "call_mcp_tool", mock)
    execute = nodes.make_mcp_tool_execution_node(None)
    for _ in range(2):
        state.update(call(state, name, purpose="meal"))
        state.update(await execute(state))
    assert mock.await_count == 1 and state["restaurants_found"]
    assert (await nodes.tool_selection_node(state))["verify_add"]["quantity"] == 1
    reply = await nodes.response_generation_node(dict(tool_trace=[dict(tool_name="add_to_cart", status="ok")],
        current_cart=dict(items=[dict(quantity=2, dish_name="Millet Bowl")], total=190)))
    assert "2 x Millet Bowl" in reply["assistant_reply"] and "190.00" in reply["assistant_reply"]


def test_recovery_and_known_usage(tmp_path):
    rows = [dict(id=8, passed=False, usage_status="unknown", infrastructure_error="interrupted_unknown_outcome"),
            dict(id=9, passed=False, usage_status="reported", prompt_tokens=90, completion_tokens=20,
                 total_tokens=110, latency_ms=300, diagnostic_outcome="failed")]
    path = tmp_path / "previous.json"
    original = json.dumps(dict(intents=rows))
    path.write_text(original)
    assert infrastructure_ids(path) == [8] and path.read_text() == original
    metrics = compute_eval_metrics(rows)
    assert metrics["known_total_tokens"] == 110 and metrics["total_tokens"] is None
    assert metrics["known_estimated_cost_usd"] > 0 and metrics["estimated_cost_usd"] is None
    assert metrics["agent_behaviour_failures"] == metrics["infrastructure_errors"] == 1
    assert metrics["median_latency_ms"] == 300

def test_catalogue_conflict_lookup_retains_other_filters():
    state = dict(user_message="Bring two tofu soups without milk", intent="search",
                 user=dict(city="Mumbai", allergens=["soy"]))
    proposed = call(state, "search_restaurants", purpose="dish", dish_name="tofu soup",
                    portions=2, max_total=450, max_eta_minutes=40)
    result = nodes.conflict_lookup(state, proposed, conflict_reason(state))
    args = result["pending_tool_calls"][0]["arguments"]
    assert not result["selection"]["order"] and "soy" in result["search_reason"]
    assert args["dish_name"] == args["dish_category"] == "soup"
    assert args["max_total"] == 450 and args["max_eta_minutes"] == 40
    assert args["exclude_allergens"] == ["dairy"] and result["selection"]["quantity"] == 2
