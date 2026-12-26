"""Script Groq only. Use the real graph, authenticated MCP and disposable MongoDB."""
import os

import httpx
import pytest
from pymongo import AsyncMongoClient

from backend.agents.genie_agent import run_genie_turn
from backend.tests.test_completion import client_fixture, completion
from backend.tests.test_ordering_eval import token

PROMPTS = [
    "Find me a spicy chicken biryani in Hyderabad under ₹350 including delivery charges and GST. "
    "I am allergic to peanuts. Show me the best three options.",
    "Find chicken biryani in Hyderabad under ₹350 including delivery and GST. Respect my saved peanut allergy. "
    "Show me up to three matching dishes with their spice levels and final prices. Do not add anything to my cart.",
]


@pytest.mark.skipif(os.getenv("TWIGGY_ISOLATED") != "1", reason="Disposable database only")
@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.parametrize("prompt", PROMPTS)
async def test_production_recommendations(monkeypatch, prompt):
    auth = await token("Hyderabad", "nonveg", ["peanut"] if "saved" in prompt else [], 1000)
    async with AsyncMongoClient(os.environ["MONGODB_URI"]) as mongo, httpx.AsyncClient(
            base_url=os.environ["TEST_BACKEND_URL"], headers={"Authorization": "Bearer " + auth}) as client:
        db = mongo[os.environ["MONGODB_DB_NAME"]]
        assert db.name.startswith("twiggy_test_")
        user = (await client.get("/api/profile")).json()
        before = await db.carts.find_one({"user_id": user["id"]})
        client_fixture(monkeypatch, [
            completion(tool="search_restaurants", purpose="meal", portions=3, limit=1,
                       dish_name="spicy chicken biryani", min_rating=4.9, min_price=300,
                       min_spice=5, cuisine="Indian", max_total=150),
            completion("Fake dish ₹1 at Fictional Cafe in 2 mins"),
        ])
        result = await run_genie_turn(db, user, prompt, bearer_token=auth)
        assert [t["tool_name"] for t in result["tool_trace"]] == ["search_restaurants"], result["reply"]
        args = result["tool_trace"][0]["arguments_preview"]
        assert args["dish_name"].lower() == "chicken biryani" and args["portions"] == 1
        assert args["max_total"] == 350 and args["exclude_allergens"] == ["peanut"]
        assert args.get("min_spice") == (3 if "spicy" in prompt else None)
        assert not {"min_rating", "min_price", "cuisine"} & args.keys()
        assert before == await db.carts.find_one({"user_id": user["id"]})
        assert not result["preview"] and "Fictional" not in result["reply"]
        cards = result["restaurants"]
        assert len({r["id"] for r in cards}) == len(cards) == 3, result["reply"]
        rows = [line for line in result["reply"].splitlines() if line.startswith("|")]
        assert len(rows) == 5
        for rest, row in zip(cards, rows[2:]):
            dish, = rest["matching_dishes"]
            assert "peanut" not in dish["allergens"] and dish["estimated_total"] <= 350
            assert dish["spice_level"] >= args.get("min_spice", 0)
            assert row.split(" | ")[1] == dish["name"] and rest["name"] in row
            assert f"{dish['eta_minutes']} min" in row and f"{dish['spice_level']}/5" in row
            assert f"{dish['rating']}/5" in row
            for field in ("price", "delivery_fee", "taxes", "estimated_total"):
                assert f"₹{dish[field]:.2f}" in row


def test_duplicate_records_and_fewer_matches():
    from backend.agents.shortlist import recommendations

    dish = dict(id="a", restaurant_id="r", name="Rice", rating=4, price=90, distance_km=2,
                veg_type="veg", jain_friendly=True, allergens=[], safety_compatible=True,
                spice_level=4, eta_minutes=24)
    rest = dict(id="r", name="Cafe", is_open=True, estimated_eta_minutes=15, matching_dishes=[
        dish, dict(dish, id="b", name=" RICE ", eta_minutes=40),
        dict(dish, id="c", name="Rice (Large)", spice_level=1),
        dict(dish, id="d", name="Rice (Combo)", allergens=["peanut"])])
    state = dict(user_message="Best three spicy dishes", restaurants_found=[rest],
                 user=dict(diet="veg", allergens=["peanut"]))
    selected, cards, reply = recommendations(state, dict(args=dict(min_spice=3), quantity=1, light=False))
    assert len(selected) == len(cards) == 1
    assert cards[0]["matching_dishes"][0]["id"] == "a"
    assert "24 min" in reply and "40 min" not in reply and "15 min" not in reply


def test_rating_floor_requires_user_evidence():
    from backend.tests.test_reliability import call
    from backend.agents.shortlist import result_count

    for suffix, expected in [("with ratings", None), ("rated at least 4.2", 4.2)]:
        state = dict(user_message="Find the best two spicy dishes " + suffix, user=dict(city="Delhi"))
        args = call(state, "search_restaurants", purpose="browse", min_rating=5)["selection"]["args"]
        assert args.get("min_rating") == expected
        assert args["min_spice"] == 3
        assert result_count(state["user_message"]) == 2
