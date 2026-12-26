import os, uuid, secrets, json, hashlib, hmac, sqlite3
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from .db import init_db, seed, connect
from . import commerce as co
from . import agent
from contextlib import asynccontextmanager
from mcp_server.server import app as mcp_asgi, mcp as mcp_server
@asynccontextmanager
async def lifespan(_):
    init_db(); seed()
    async with mcp_server.session_manager.run(): yield
app=FastAPI(title="Twiggy Genie Commerce API",version="1.0.0",lifespan=lifespan)
app.add_middleware(CORSMiddleware,allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:8000").split(","),allow_methods=["GET","POST"],allow_headers=["Authorization","Content-Type"])
def user(auth):
    if not auth or not auth.lower().startswith("bearer "): raise HTTPException(401,"Bearer token required")
    try: return co.get_user(auth.split(" ",1)[1])
    except co.CommerceError as e: raise HTTPException(401,str(e))
def run(fn,*a,**kw):
    try: return fn(*a,**kw)
    except co.CommerceError as e: raise HTTPException(400,str(e))
class Profile(BaseModel):
    diet:str=Field(pattern="^(veg|jain|eggetarian|nonveg)$")
    allergens:list[str]=[]
    city:str
    budget:float=500
    address:str|None=None
    lat:float|None=None
    lng:float|None=None
class Signup(Profile):
    email:str=Field(min_length=3)
    password:str=Field(min_length=8)
class Login(BaseModel):
    email:str
    password:str
def hash_pw(pw,salt=None):
    salt=salt or secrets.token_bytes(16)
    return salt.hex()+":"+hashlib.pbkdf2_hmac("sha256",pw.encode(),salt,200_000).hex()
def create_user(p,email=None,password_hash=None):
    allergens=run(co.normalize_allergens,p.allergens)
    token=secrets.token_urlsafe(32)
    c=connect()
    try:
        token_hash=hashlib.sha256(token.encode("utf-8")).hexdigest()
        c.execute("INSERT INTO users(id,token,diet,allergens,city,budget,address,lat,lng,email,password_hash) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                  (str(uuid.uuid4()),token_hash,p.diet,json.dumps(allergens),p.city,p.budget,p.address,p.lat,p.lng,email,password_hash)); c.commit()
    except sqlite3.IntegrityError: raise HTTPException(409,"Email already registered")
    finally: c.close()
    return {"token":token}
class AddItem(BaseModel):
    dish_id:str
    quantity:int=1
class Preview(BaseModel): pass
class Place(BaseModel):
    confirmation_id:str
    user_confirmation:str=Field(min_length=1, max_length=80)
    approve_high_value:bool=False
    high_value_confirmation:str|None=Field(default=None, max_length=100)
class Chat(BaseModel): message:str
@app.post("/api/eval/token")
def eval_token(p:Profile): return create_user(p)
@app.post("/api/auth/signup")
def signup(p:Signup): return create_user(p,p.email.strip().lower(),hash_pw(p.password))
@app.post("/api/auth/login")
def login(x:Login):
    c=connect(); row=c.execute("SELECT id,password_hash FROM users WHERE email=?",(x.email.strip().lower(),)).fetchone(); c.close()
    if not row or not hmac.compare_digest(hash_pw(x.password,bytes.fromhex(row["password_hash"].split(":")[0])),row["password_hash"]):
        raise HTTPException(401,"Wrong email or password")
    # Rotate the bearer token on every successful login; only its SHA-256 digest is stored.
    token=secrets.token_urlsafe(32)
    c=connect(); c.execute("UPDATE users SET token=? WHERE id=?",(hashlib.sha256(token.encode("utf-8")).hexdigest(),row["id"])); c.commit(); c.close()
    return {"token":token}
@app.get("/api/profile")
def profile(authorization:str|None=Header(None)):
    u=user(authorization); return {k:u[k] for k in ["id","diet","allergens","city","budget","address"]}
@app.get("/api/restaurants")
def restaurants(q:str="",cuisine:str|None=None,veg_only:bool=False,max_price:float|None=None,min_rating:float|None=None,max_eta:int|None=None,authorization:str|None=Header(None)):
    return run(co.search_restaurants,user(authorization),q,cuisine,veg_only,max_price,min_rating,max_eta)
@app.get("/api/restaurants/{restaurant_id}/menu")
def menu(restaurant_id:str,authorization:str|None=Header(None)): return run(co.get_menu,user(authorization),restaurant_id)
@app.post("/api/cart/items")
def add(x:AddItem,authorization:str|None=Header(None)): return run(co.add_to_cart,user(authorization),x.dish_id,x.quantity)
@app.get("/api/cart")
def cart(authorization:str|None=Header(None)): return co.view_cart(user(authorization))
@app.post("/api/orders/preview")
def preview(authorization:str|None=Header(None)): return run(co.preview_order,user(authorization))
@app.post("/api/orders")
def place(x:Place,authorization:str|None=Header(None)): return run(co.place_order,user(authorization),x.confirmation_id,x.approve_high_value,x.user_confirmation,x.high_value_confirmation)
@app.get("/api/orders/{order_id}")
def track(order_id:str,authorization:str|None=Header(None)): return run(co.track_order,user(authorization),order_id)
@app.post("/api/orders/{order_id}/cancel")
def cancel(order_id:str,authorization:str|None=Header(None)): return run(co.cancel_order,user(authorization),order_id)
@app.post("/api/chat")
async def chat(x:Chat,authorization:str|None=Header(None)):
    u=user(authorization)
    try: return await agent.handle(u["token"],x.message)
    except agent.AgentError as e: raise HTTPException(503,str(e))
@app.get("/track/{stage}")
def track_page(stage:str): return FileResponse(os.path.join(os.path.dirname(__file__),"..","web","track.html"))
@app.get("/")
def home(): return FileResponse(os.path.join(os.path.dirname(__file__),"..","web","index.html"))

# MCP endpoint on the same host: POST /mcp (must stay last so API routes win)
app.mount("/", mcp_asgi)
