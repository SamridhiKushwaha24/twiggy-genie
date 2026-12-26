"""Regression tests. Uses a scripted fake LLM against a real MCP server."""
import asyncio, json, os, socket, subprocess, sys, time, uuid
import pytest
from app.db import init_db, seed
from app import commerce as co, agent
from evals.run_evals import new_user

@pytest.fixture(scope="module", autouse=True)
def server():
    init_db(); seed()
    with socket.socket() as s: s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    os.environ["MCP_URL"] = f"http://127.0.0.1:{port}/mcp"
    p = subprocess.Popen([sys.executable, "-m", "mcp_server.server"], env={**os.environ, "MCP_PORT": str(port)},
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        try: socket.create_connection(("127.0.0.1", port), 1).close(); break
        except OSError: time.sleep(0.1)
    yield
    p.terminate()

def user(**k): return new_user({"diet": "veg", "allergens": [], "city": "Bengaluru", **k})

def test_allergen_aliases():
    assert co.normalize_allergens(["Peanuts "]) == ["peanut"]
    assert co.normalize_allergens(["Sesame"]) == ["sesame"]   # unknown allergens are kept, not rejected

def test_tracking_and_cancel_in_ist(monkeypatch):
    monkeypatch.setenv("TZ", "Asia/Kolkata")
    if hasattr(time, "tzset"): time.tzset()
    u = user(); co.add_to_cart(u, "D0001")
    o = co.place_order(u, co.preview_order(u)["confirmation_id"], user_confirmation="I approve this order")
    assert co.track_order(u, o["order_id"])["status"] == "PLACED"
    monkeypatch.setattr(co, "STAGE_SECONDS", 0.001); time.sleep(1.1)
    with pytest.raises(co.CommerceError): co.cancel_order(u, o["order_id"])

def test_high_value_needs_second_approval():
    u = user(budget=5000); co.add_to_cart(u, "D0001", 10)
    cid = co.preview_order(u)["confirmation_id"]
    with pytest.raises(co.CommerceError, match="second time"): co.place_order(u, cid, user_confirmation="I approve this order")
    with pytest.raises(co.CommerceError, match="high-value approval"):
        co.place_order(u, cid, approve_high_value=True, user_confirmation="I approve this order")
    assert co.place_order(u, cid, approve_high_value=True, user_confirmation="I approve this order",
                          high_value_confirmation="I approve this high-value order")["status"] == "PLACED"

def fake_llm(monkeypatch, quantity):
    steps = [("add_to_cart", {"dish_id": "D0001", "quantity": quantity}), ("preview_order", {}), ("place_order", {"confirmation_id": "x"})]
    async def llm(messages, tools):
        assert "place_order" not in [t["function"]["name"] for t in tools]
        if not steps: return {"role": "assistant", "content": "done"}, {}
        name, args = steps.pop(0)
        return {"role": "assistant", "tool_calls": [{"id": uuid.uuid4().hex, "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)}}]}, {}
    monkeypatch.setattr(agent, "call_llm", llm)

def test_agent_orders_only_after_yes(monkeypatch):
    u = user(); fake_llm(monkeypatch, 1)
    first = asyncio.run(agent.handle(u["token"], "a dosa"))
    assert 'Reply "yes"' in first["reply"] and "error" in first["tool_calls"][-1]["result"]
    assert "Order placed" in asyncio.run(agent.handle(u["token"], "Yes!"))["reply"]

def test_agent_asks_twice_above_2000(monkeypatch):
    u = user(budget=5000); fake_llm(monkeypatch, 10)
    asyncio.run(agent.handle(u["token"], "10 dosas"))
    assert "2,000" in asyncio.run(agent.handle(u["token"], "yes"))["reply"]
    assert "Order placed" in asyncio.run(agent.handle(u["token"], "confirm high value"))["reply"]
