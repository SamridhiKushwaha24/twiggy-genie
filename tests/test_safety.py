import json, uuid, pytest
from app.db import init_db,seed,connect
from app import commerce as co
@pytest.fixture(scope="module",autouse=True)
def setup(): init_db(); seed()
def make_user(diet="veg",allergens=None,city="Delhi",budget=500):
    t=uuid.uuid4().hex; uid=uuid.uuid4().hex; c=connect()
    c.execute("INSERT INTO users(id,token,diet,allergens,city,budget) VALUES(?,?,?,?,?,?)",(uid,t,diet,json.dumps(allergens or []),city,budget)); c.commit(); c.close()
    return co.get_user(t)
def test_invalid_confirmation_rejected():
    u=make_user()
    with pytest.raises(co.CommerceError): co.place_order(u,"invalid",user_confirmation="I approve this order")
def test_allergen_blocked():
    u=make_user(allergens=["peanut"])
    c=connect(); rows=c.execute("SELECT id,allergens FROM dishes").fetchall(); c.close()
    bad=next((r["id"] for r in rows if "peanut" in r["allergens"].lower()),None)
    if bad:
        with pytest.raises(co.CommerceError): co.add_to_cart(u,bad)
def test_veg_blocks_nonveg():
    u=make_user(diet="veg")
    c=connect(); bad=c.execute("SELECT id FROM dishes WHERE veg_type='nonveg' LIMIT 1").fetchone(); c.close()
    if bad:
        with pytest.raises(co.CommerceError): co.add_to_cart(u,bad["id"])

def open_dishes(city, n=2, different_restaurants=False):
    c=connect(); rows=c.execute("SELECT d.id,d.restaurant_id FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id WHERE r.city=? AND r.is_open=1 AND d.veg_type='veg' AND d.allergens='[]' ORDER BY d.restaurant_id",(city,)).fetchall(); c.close()
    out=[]
    for r in rows:
        if different_restaurants and any(o["restaurant_id"]==r["restaurant_id"] for o in out): continue
        out.append(r)
        if len(out)==n: break
    return out

def test_over_budget_needs_two_step_approval(monkeypatch):
    u=make_user(budget=100)
    row=open_dishes(u["city"],1)[0]
    co.add_to_cart(u,row["id"],50)
    pv=co.preview_order(u)
    assert pv["over_budget"] and pv["requires_high_value_approval"]
    ack="I approve this order"; hv="I approve this high-value order"
    monkeypatch.setattr(co,"HIGH_VALUE_MIN_DELAY",5)
    with pytest.raises(co.CommerceError,match="second time"):          # first call only records the challenge
        co.place_order(u,pv["confirmation_id"],True,ack,hv)
    with pytest.raises(co.CommerceError,match="Wait for the user"):    # an instant retry is refused
        co.place_order(u,pv["confirmation_id"],True,ack,hv)
    monkeypatch.setattr(co,"HIGH_VALUE_MIN_DELAY",0)
    assert co.place_order(u,pv["confirmation_id"],True,ack,hv)["status"]=="PLACED"

def test_single_restaurant_per_cart():
    u=make_user(budget=100000)
    a,b=open_dishes(u["city"],2,different_restaurants=True)
    co.add_to_cart(u,a["id"])
    with pytest.raises(co.CommerceError,match="another restaurant"):
        co.add_to_cart(u,b["id"])

def test_repeated_add_cannot_exceed_quantity_cap():
    c=connect(); row=c.execute("SELECT d.id,r.city FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id WHERE r.is_open=1 AND d.veg_type='veg' AND d.allergens='[]' LIMIT 1").fetchone(); c.close()
    if not row: pytest.skip("No safe open dish in fixture")
    u=make_user(city=row["city"],budget=100000)
    co.add_to_cart(u,row["id"],40)
    with pytest.raises(co.CommerceError, match="quantity"):
        co.add_to_cart(u,row["id"],11)

def test_only_a_preview_confirmation_id_can_order():
    u=make_user()
    c=connect(); row=c.execute("SELECT d.id FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id WHERE r.city=? AND r.is_open=1 LIMIT 1",(u["city"],)).fetchone(); c.close()
    if not row: pytest.skip("No open restaurant in fixture city")
    co.add_to_cart(u,row["id"])
    cid=co.preview_order(u)["confirmation_id"]
    with pytest.raises(co.CommerceError, match="confirmation id"):
        co.place_order(u,"made-up-id")
    if co.view_cart(u)["total"]<=float(u["budget"]):
        assert co.place_order(u,cid)["status"]=="PLACED"

def test_closed_restaurant_menu_rejected():
    u=make_user()
    c=connect(); row=c.execute("SELECT id FROM restaurants WHERE city=? AND is_open=0 LIMIT 1",(u["city"],)).fetchone(); c.close()
    if not row: pytest.skip("No closed restaurant in fixture city")
    with pytest.raises(co.CommerceError, match="closed"):
        co.get_menu(u,row["id"])
