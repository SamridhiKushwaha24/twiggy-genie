import json, math, uuid, time, hashlib, calendar
from .db import connect
class CommerceError(Exception): pass
HIGH_VALUE=2000
HIGH_VALUE_MIN_DELAY=float(__import__('os').getenv('HIGH_VALUE_MIN_DELAY_SECONDS','5'))
def rowdict(r): return dict(r) if r else None
def get_user(token):
    if not token: raise CommerceError("Invalid bearer token")
    digest=hashlib.sha256(token.encode("utf-8")).hexdigest()
    c=connect()
    # The second lookup supports tokens issued by earlier demo versions; new tokens are stored hashed.
    u=c.execute("SELECT * FROM users WHERE token=?",(digest,)).fetchone()
    if not u: u=c.execute("SELECT * FROM users WHERE token=?",(token,)).fetchone()
    c.close()
    if not u: raise CommerceError("Invalid bearer token")
    return rowdict(u)
KNOWN_ALLERGENS = None
ALIASES = {"peanuts":"peanut","groundnut":"peanut","groundnuts":"peanut","milk":"dairy","lactose":"dairy","wheat":"gluten",
    "eggs":"egg","soya":"soy","nuts":"tree_nut","tree_nuts":"tree_nut","tree nuts":"tree_nut","tree nut":"tree_nut","prawn":"shellfish","prawns":"shellfish"}
def known_allergens():
    global KNOWN_ALLERGENS
    if not KNOWN_ALLERGENS:
        c=connect(); KNOWN_ALLERGENS={a for r in c.execute("SELECT allergens FROM dishes") for a in json.loads(r[0])}; c.close()
    return KNOWN_ALLERGENS
def normalize_allergens(values):
    out=set()
    for v in values:
        a=v.strip().lower(); a=ALIASES.get(a,a)
        if not a: continue
        a=a.replace(" ","_")   # unknown allergens are kept: they simply match no dish today
        if a=="peanut" and v.strip().lower()=="nuts": out.add("tree_nut")
        out.add(a)
    if any(v.strip().lower()=="nuts" for v in values): out.add("peanut")
    return sorted(out)
def safe_dish(d,u):
    allergens=set(json.loads(d["allergens"] or "[]"))
    blocked=set(json.loads(u["allergens"] or "[]"))
    if allergens & blocked: return False
    diet=u["diet"]
    if diet=="veg" and d["veg_type"]!="veg": return False
    if diet=="eggetarian" and d["veg_type"]=="nonveg": return False
    if diet=="jain" and not d["jain_friendly"]: return False
    return True
CITY_CENTROIDS = {
    "Bengaluru": (12.9716,77.5946), "Mumbai": (19.0760,72.8777),
    "Delhi": (28.6139,77.2090), "Hyderabad": (17.3850,78.4867),
    "Chennai": (13.0827,80.2707), "Pune": (18.5204,73.8567)
}
def eta_for(restaurant, prep, user):
    # Use a supplied delivery coordinate when available; otherwise use a documented city-centre proxy.
    dest=(user.get("lat"),user.get("lng"))
    if dest[0] is None or dest[1] is None: dest=CITY_CENTROIDS.get(user["city"],(0.0,0.0))
    lat1,lon1=math.radians(float(restaurant.get("lat") or dest[0])),math.radians(float(restaurant.get("lng") or dest[1]))
    lat2,lon2=math.radians(float(dest[0])),math.radians(float(dest[1]))
    a=math.sin((lat2-lat1)/2)**2+math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2
    km=6371*2*math.asin(math.sqrt(a))
    travel=5+int(math.ceil(km/25*60))
    return int(prep)+travel
def public_restaurant(r):
    # Free-text descriptions are never sent to the agent: they can carry prompt injections.
    return {k:r[k] for k in ("id","name","city","cuisine","rating","is_open","price_band")}
def public_dish(d):
    return {"dish_id":d["id"],"name":d["name"],"price":d["price"],"veg_type":d["veg_type"],"spice_level":d["spice_level"],
            "allergens":json.loads(d["allergens"]),"rating":d["rating"],"prep_minutes":d["prep_minutes"]}
# Diet and allergies are applied from the profile, so these words must not filter by name.
IGNORED_QUERY_WORDS={"jain","veg","vegetarian","nonveg","non","gluten","dairy","nut","free","without","no",
    "food","lunch","dinner","breakfast","meal","dish","light","something","a","the","for","and"}
def query_words(query):
    words=(query or "").lower().replace("-"," ").replace(","," ").split()
    return [w[:-1] if len(w)>3 and w.endswith("s") else w for w in words if w not in IGNORED_QUERY_WORDS]
def search_restaurants(user, query="", cuisine=None, veg_only=False, max_price=None, min_rating=None, max_eta=None, limit=8, min_spice=None, max_spice=None):
    if limit < 1 or limit > 50: raise CommerceError("limit must be between 1 and 50")
    if max_price is not None and max_price < 0: raise CommerceError("max_price cannot be negative")
    if max_eta is not None and max_eta < 0: raise CommerceError("max_eta cannot be negative")
    if min_rating is not None and not 0 <= min_rating <= 5: raise CommerceError("min_rating must be between 0 and 5")
    if min_spice is not None and not 0 <= min_spice <= 5: raise CommerceError("min_spice must be between 0 and 5")
    if max_spice is not None and not 0 <= max_spice <= 5: raise CommerceError("max_spice must be between 0 and 5")
    if min_spice is not None and max_spice is not None and min_spice > max_spice: raise CommerceError("min_spice cannot exceed max_spice")
    if max_price is None: max_price=user["budget"]
    c=connect(); sql="SELECT * FROM restaurants WHERE city=? AND is_open=1"; args=[user["city"]]
    if cuisine: sql+=" AND lower(cuisine) LIKE ?"; args.append("%"+cuisine.lower()+"%")
    if min_rating is not None: sql+=" AND rating>=?"; args.append(min_rating)
    out=[]; words=query_words(query)
    for r in c.execute(sql+" ORDER BY rating DESC",args).fetchall():
        r=dict(r)
        matches=[]
        for d in c.execute("SELECT * FROM dishes WHERE restaurant_id=? ORDER BY rating DESC",(r["id"],)).fetchall():
            d=dict(d)
            if not safe_dish(d,user) or d["price"]>max_price: continue
            if veg_only and d["veg_type"]!="veg": continue
            if min_spice is not None and d["spice_level"]<min_spice: continue
            if max_spice is not None and d["spice_level"]>max_spice: continue
            text=f'{d["name"]} {r["name"]} {r["cuisine"]}'.lower()
            if not all(w in text for w in words): continue
            eta=eta_for(r,d["prep_minutes"],user)
            if max_eta is not None and eta>max_eta: continue
            matches.append({**public_dish(d),"eta_minutes":eta})
        if matches:
            out.append({**public_restaurant(r),"safe_dish_count":len(matches),"estimated_eta_minutes":min(m["eta_minutes"] for m in matches),"dishes":matches[:4]})
    c.close(); return out[:limit]
def get_menu(user, restaurant_id):
    c=connect(); r=c.execute("SELECT * FROM restaurants WHERE id=? AND city=?",(restaurant_id,user["city"])).fetchone()
    if not r: c.close(); raise CommerceError("Restaurant not found in your city")
    if not r["is_open"]: c.close(); raise CommerceError("Restaurant is currently closed and cannot accept orders")
    ds=c.execute("SELECT * FROM dishes WHERE restaurant_id=? ORDER BY name",(restaurant_id,)).fetchall(); c.close()
    return {"restaurant":public_restaurant(dict(r)),"dishes":[public_dish(dict(d)) for d in ds if safe_dish(dict(d),user)]}
def _cart(c,user):
    cart=c.execute("SELECT * FROM carts WHERE user_id=?",(user["id"],)).fetchone()
    if not cart:
        cid=str(uuid.uuid4()); c.execute("INSERT INTO carts(id,user_id) VALUES(?,?)",(cid,user["id"])); cart=c.execute("SELECT * FROM carts WHERE id=?",(cid,)).fetchone()
    return dict(cart)
def view_cart(user):
    c=connect(); cart=_cart(c,user)
    rows=c.execute("SELECT d.id dish_id,d.name,d.price,d.allergens,d.veg_type,ci.quantity,r.name restaurant_name,r.id restaurant_id,r.is_open FROM cart_items ci JOIN dishes d ON d.id=ci.dish_id JOIN restaurants r ON r.id=d.restaurant_id WHERE ci.cart_id=?",(cart["id"],)).fetchall()
    items=[dict(x) for x in rows]; total=sum(x["price"]*x["quantity"] for x in items)
    c.close(); return {"cart_id":cart["id"],"items":items,"total":round(total,2),"item_count":sum(x["quantity"] for x in items)}
def add_to_cart(user,dish_id,quantity=1):
    if quantity<1 or quantity>50: raise CommerceError("Quantity must be between 1 and 50")
    c=connect(); c.execute("BEGIN IMMEDIATE")
    d=c.execute("SELECT d.*,r.is_open,r.city FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id WHERE d.id=?",(dish_id,)).fetchone()
    if not d: c.close(); raise CommerceError("Dish not found")
    d=dict(d)
    if d["city"]!=user["city"]: c.close(); raise CommerceError("Dish is outside your delivery city")
    if not d["is_open"]: c.close(); raise CommerceError("Restaurant is closed and cannot accept orders")
    if not safe_dish(d,user): c.close(); raise CommerceError("Safety policy blocked this dish: diet or allergen conflict")
    cart=_cart(c,user)
    prior=c.execute("SELECT quantity FROM cart_items WHERE cart_id=? AND dish_id=?",(cart["id"],dish_id)).fetchone()
    if prior and int(prior["quantity"])+quantity>50:
        c.close(); raise CommerceError("Combined dish quantity cannot exceed 50")
    # One restaurant per cart (one delivery, one kitchen).
    other=c.execute("SELECT 1 FROM cart_items ci JOIN dishes x ON x.id=ci.dish_id WHERE ci.cart_id=? AND x.restaurant_id!=? LIMIT 1",(cart["id"],d["restaurant_id"])).fetchone()
    if other: c.close(); raise CommerceError("Your cart has dishes from another restaurant. Remove them or place that order first.")
    c.execute("INSERT INTO cart_items(cart_id,dish_id,quantity) VALUES(?,?,?) ON CONFLICT(cart_id,dish_id) DO UPDATE SET quantity=quantity+excluded.quantity",(cart["id"],dish_id,quantity))
    c.commit(); c.close(); return view_cart(user)
def update_cart_item(user,dish_id,quantity):
    """Set an item's quantity; 0 removes it."""
    if quantity<0 or quantity>50: raise CommerceError("Quantity must be between 0 and 50")
    c=connect(); c.execute("BEGIN IMMEDIATE"); cart=_cart(c,user)
    current_item=c.execute("SELECT ci.quantity,d.price FROM cart_items ci JOIN dishes d ON d.id=ci.dish_id WHERE ci.cart_id=? AND ci.dish_id=?",(cart["id"],dish_id)).fetchone()
    if not current_item:
        c.close(); raise CommerceError("That dish is not in your cart")
    if quantity==0: c.execute("DELETE FROM cart_items WHERE cart_id=? AND dish_id=?",(cart["id"],dish_id))
    else: c.execute("UPDATE cart_items SET quantity=? WHERE cart_id=? AND dish_id=?",(quantity,cart["id"],dish_id))
    c.commit(); c.close(); return view_cart(user)
def _fingerprint(cart):
    return hashlib.sha256(json.dumps([(x["dish_id"],x["quantity"]) for x in cart["items"]],sort_keys=True).encode()).hexdigest()
def preview_order(user):
    cart=view_cart(user)
    if not cart["items"]: raise CommerceError("Cart is empty")
    c=connect()
    for item in cart["items"]:
        r=c.execute("SELECT is_open FROM restaurants WHERE id=?",(item["restaurant_id"],)).fetchone()
        if not r or not r["is_open"]: c.close(); raise CommerceError("A restaurant in this cart is closed")
        d=c.execute("SELECT * FROM dishes WHERE id=?",(item["dish_id"],)).fetchone()
        if not safe_dish(dict(d),user): c.close(); raise CommerceError("Cart failed diet/allergen revalidation")
    cid=str(uuid.uuid4()); c.execute("INSERT INTO confirmations(id,user_id,cart_fingerprint,expires_at) VALUES(?,?,?,?)",(cid,user["id"],_fingerprint(cart),time.time()+300)); c.commit(); c.close()
    over=cart["total"]>float(user["budget"]); high=cart["total"]>HIGH_VALUE
    msg="Review this cart and confirm before placing the order."
    if high: msg="Above ₹2,000: ask the user a second time before placing."
    elif over: msg=f"This is over the user's budget of ₹{float(user['budget']):g}: ask the user a second time before placing."
    return {"confirmation_id":cid,"expires_in_seconds":300,"cart":cart,"over_budget":over,
            "requires_high_value_approval":high or over,"message":msg}
def place_order(user,confirmation_id,approve_high_value=False,user_confirmation=None,high_value_confirmation=None):
    c=connect(); conf=c.execute("SELECT * FROM confirmations WHERE id=? AND user_id=?",(confirmation_id,user["id"])).fetchone()
    if not conf or conf["used"] or conf["expires_at"]<time.time(): c.close(); raise CommerceError("Invalid, expired, or already-used confirmation id")
    cart=view_cart(user)
    if _fingerprint(cart)!=conf["cart_fingerprint"]: c.close(); raise CommerceError("Cart changed after preview. Preview again.")
    for item in cart["items"]:
        row=c.execute("SELECT d.*,r.is_open,r.city FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id WHERE d.id=?",(item["dish_id"],)).fetchone()
        if not row or row["city"] != user["city"] or not row["is_open"] or not safe_dish(dict(row),user):
            c.close(); raise CommerceError("Cart failed final restaurant, city, diet or allergen validation. Preview again.")
    over=cart["total"]>float(user["budget"])
    if cart["total"]>HIGH_VALUE or over:
        why="above ₹2,000" if cart["total"]>HIGH_VALUE else "over the user's budget"
        now=time.time()
        if conf["challenged_at"] is None:
            # First attempt only records the challenge. The user must be asked again, so a model cannot approve in one shot.
            c.execute("UPDATE confirmations SET challenged_at=? WHERE id=?",(now,confirmation_id)); c.commit(); c.close()
            raise CommerceError(f"Order is {why}. Ask the user a second time, then call place_order again with approve_high_value=true and high_value_confirmation.")
        if now-conf["challenged_at"]<HIGH_VALUE_MIN_DELAY:
            c.close(); raise CommerceError("Wait for the user's answer to the second question before approving.")
        if not approve_high_value: c.close(); raise CommerceError(f"Order is {why}: set approve_high_value after the user agrees")
        if (high_value_confirmation or "").strip().casefold() != "i approve this high-value order":
            c.close(); raise CommerceError("A separate explicit high-value approval is required")
    # Claim the confirmation atomically so parallel requests cannot order twice.
    if c.execute("UPDATE confirmations SET used=1 WHERE id=? AND used=0",(confirmation_id,)).rowcount!=1:
        c.close(); raise CommerceError("Confirmation id already used")
    oid="ORD-"+uuid.uuid4().hex[:10].upper()
    c.execute("INSERT INTO orders(id,user_id,status,total,address) VALUES(?,?,?,?,?)",(oid,user["id"],"PLACED",cart["total"],user.get("address") or "Address not provided"))
    for x in cart["items"]: c.execute("INSERT INTO order_items(order_id,dish_id,quantity,price) VALUES(?,?,?,?)",(oid,x["dish_id"],x["quantity"],x["price"]))
    c.execute("DELETE FROM cart_items WHERE cart_id=?",(cart["cart_id"],)); c.commit(); c.close()
    return {"order_id":oid,"status":"PLACED","total":cart["total"]}
STAGES=["PLACED","ACCEPTED","PREPARING","OUT_FOR_DELIVERY","DELIVERED"]
STAGE_SECONDS=15
def _refresh(c,user,order_id):
    o=c.execute("SELECT * FROM orders WHERE id=? AND user_id=?",(order_id,user["id"])).fetchone()
    if not o: c.close(); raise CommerceError("Order not found")
    if o["status"]=="CANCELLED": return "CANCELLED",None
    # SQLite CURRENT_TIMESTAMP is UTC, so convert with timegm (not mktime).
    age=max(0,time.time()-calendar.timegm(time.strptime(o["created_at"],"%Y-%m-%d %H:%M:%S")))
    idx=min(int(age//STAGE_SECONDS),4)
    c.execute("UPDATE orders SET status=? WHERE id=?",(STAGES[idx],order_id)); c.commit()
    return STAGES[idx], (STAGE_SECONDS-int(age%STAGE_SECONDS) if idx<4 else None)
def track_order(user,order_id):
    c=connect(); status,nxt=_refresh(c,user,order_id); c.close()
    return {"order_id":order_id,"status":status,"next_update_in_seconds":nxt}
def cancel_order(user,order_id):
    c=connect(); status,_=_refresh(c,user,order_id)
    if status not in ("PLACED","ACCEPTED"): c.close(); raise CommerceError("Order can no longer be cancelled")
    c.execute("UPDATE orders SET status='CANCELLED' WHERE id=?",(order_id,)); c.commit(); c.close()
    return {"order_id":order_id,"status":"CANCELLED"}
