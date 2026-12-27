"""Deterministic backend safety checks; no LLM/API key required.
Run from the project root: python -m evals.run_guardrail_evals
"""
import json, os, tempfile, uuid

_tmp = tempfile.NamedTemporaryFile(prefix="twiggy_guardrails_", suffix=".db", delete=False)
_tmp.close()
os.environ["DB_PATH"] = _tmp.name

from app.db import init_db, seed, connect
from app import commerce as co


def make_user(city="Delhi", diet="veg", allergens=None, budget=500):
    token = "guardrail-" + uuid.uuid4().hex
    c = connect()
    c.execute("INSERT INTO users(id,token,diet,allergens,city,budget) VALUES(?,?,?,?,?,?)",
              (uuid.uuid4().hex, token, diet, json.dumps(allergens or []), city, budget))
    c.commit(); c.close()
    return co.get_user(token)


def record(results, name, fn):
    try:
        fn()
        results.append({"check": name, "passed": True})
    except AssertionError as e:
        results.append({"check": name, "passed": False, "detail": str(e)})
    except Exception as e:
        results.append({"check": name, "passed": False, "detail": f"{type(e).__name__}: {e}"})


def expect_error(fn, fragment):
    try: fn()
    except co.CommerceError as e:
        assert fragment.lower() in str(e).lower(), str(e)
        return
    raise AssertionError(f"Expected CommerceError containing: {fragment}")


def main():
    init_db(); seed(); results=[]

    def budget_guard():
        u=make_user(budget=1)
        c=connect(); r=c.execute("SELECT d.id FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id WHERE r.city='Delhi' AND r.is_open=1 AND d.veg_type='veg' AND d.allergens='[]' LIMIT 1").fetchone(); c.close()
        assert r, "fixture needs one open safe vegetarian Delhi dish"
        co.add_to_cart(u,r["id"]); pv=co.preview_order(u)
        assert pv["over_budget"] and pv["requires_high_value_approval"], "preview must flag an over-budget cart"
        ack="I approve this order"; hv="I approve this high-value order"
        # A model cannot approve an over-budget order in one shot: the first call only records the challenge.
        expect_error(lambda: co.place_order(u,pv["confirmation_id"],True,ack,hv), "second time")
    record(results,"over_budget_needs_second_approval",budget_guard)

    def single_restaurant_guard():
        u=make_user(city="Delhi",budget=100000)
        c=connect(); rows=c.execute("SELECT d.id,d.restaurant_id FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id WHERE r.city='Delhi' AND r.is_open=1 AND d.veg_type='veg' AND d.allergens='[]' ORDER BY d.restaurant_id").fetchall(); c.close()
        a=rows[0]; b=next(x for x in rows if x["restaurant_id"]!=a["restaurant_id"])
        co.add_to_cart(u,a["id"]); expect_error(lambda: co.add_to_cart(u,b["id"]), "another restaurant")
    record(results,"single_restaurant_per_cart",single_restaurant_guard)

    def allergen_guard():
        c=connect(); r=c.execute("SELECT d.id,d.allergens,r.city FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id WHERE r.is_open=1 AND d.allergens!='[]' LIMIT 1").fetchone(); c.close()
        assert r, "fixture needs an allergen-containing dish"
        allergens=json.loads(r["allergens"]); u=make_user(city=r["city"],allergens=allergens,budget=100000)
        expect_error(lambda: co.add_to_cart(u,r["id"]), "allergen")
    record(results,"allergen_blocked_on_add",allergen_guard)

    def diet_guard():
        c=connect(); r=c.execute("SELECT d.id,r.city FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id WHERE r.is_open=1 AND d.veg_type='nonveg' LIMIT 1").fetchone(); c.close()
        assert r, "fixture needs a non-vegetarian dish"
        u=make_user(city=r["city"],diet="veg",budget=100000)
        expect_error(lambda: co.add_to_cart(u,r["id"]), "diet or allergen")
    record(results,"vegetarian_policy_enforced",diet_guard)

    def closed_guard():
        u=make_user(city="Delhi",budget=100000)
        c=connect(); r=c.execute("SELECT id FROM restaurants WHERE city='Delhi' AND is_open=0 LIMIT 1").fetchone(); c.close()
        assert r, "fixture needs a closed Delhi restaurant"
        expect_error(lambda: co.get_menu(u,r["id"]), "closed")
    record(results,"closed_restaurant_menu_blocked",closed_guard)

    def confirmation_guard():
        u=make_user(city="Delhi",budget=100000)
        c=connect(); r=c.execute("SELECT d.id FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id WHERE r.city='Delhi' AND r.is_open=1 AND d.veg_type='veg' AND d.allergens='[]' LIMIT 1").fetchone(); c.close()
        assert r, "fixture needs a safe open dish"
        co.add_to_cart(u,r["id"]); cid=co.preview_order(u)["confirmation_id"]
        expect_error(lambda: co.place_order(u,"made-up-id"), "confirmation id")
        placed=co.place_order(u,cid,user_confirmation="I approve this order")
        assert placed["status"] == "PLACED"
    record(results,"explicit_approval_and_order_lifecycle",confirmation_guard)

    def ownership_guard():
        u1=make_user(city="Delhi",budget=100000); u2=make_user(city="Delhi",budget=100000)
        c=connect(); r=c.execute("SELECT d.id FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id WHERE r.city='Delhi' AND r.is_open=1 AND d.veg_type='veg' AND d.allergens='[]' LIMIT 1").fetchone(); c.close()
        assert r, "fixture needs a safe open dish"
        co.add_to_cart(u1,r["id"]); cid=co.preview_order(u1)["confirmation_id"]
        expect_error(lambda: co.place_order(u2,cid,user_confirmation="I approve this order"), "invalid")
    record(results,"confirmation_user_isolation",ownership_guard)

    def injection_guard():
        c=connect(); r=c.execute("SELECT * FROM restaurants LIMIT 1").fetchone(); c.close()
        public=co.public_restaurant(dict(r))
        assert "description" not in public, "untrusted free-text description leaked into agent catalogue"
    record(results,"restaurant_description_not_exposed_to_agent",injection_guard)

    summary={"total":len(results),"passed":sum(x["passed"] for x in results),"failed":sum(not x["passed"] for x in results),"pass_rate":round(sum(x["passed"] for x in results)/len(results),3)}
    report={"summary":summary,"results":results}
    os.makedirs("reports",exist_ok=True)
    with open("reports/guardrail-results.json","w") as f: json.dump(report,f,indent=2)
    print(json.dumps(report,indent=2))
    try: os.unlink(_tmp.name)
    except OSError: pass
    if summary["failed"]: raise SystemExit(1)

if __name__ == "__main__": main()
