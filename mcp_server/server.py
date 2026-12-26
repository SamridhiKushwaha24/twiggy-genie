"""Remote Streamable HTTP MCP server. Run with: python -m mcp_server.server"""
import os, contextvars
from pydantic import BaseModel
from mcp.server.fastmcp import FastMCP
from starlette.responses import JSONResponse
from app import commerce as co
from app.db import init_db, seed

init_db(); seed()
mcp = FastMCP("Twiggy Genie", stateless_http=True, host="0.0.0.0")
_token = contextvars.ContextVar("token", default=None)

class Dish(BaseModel):
    dish_id: str; name: str; price: float; veg_type: str; spice_level: int
    allergens: list[str]; rating: float; prep_minutes: int; eta_minutes: int | None = None
class Restaurant(BaseModel):
    id: str; name: str; city: str; cuisine: str; rating: float; is_open: bool; price_band: int
class Match(Restaurant):
    safe_dish_count: int; estimated_eta_minutes: int; dishes: list[Dish]
class SearchResult(BaseModel):
    restaurants: list[Match]
class Menu(BaseModel):
    restaurant: Restaurant; dishes: list[Dish]
class CartItem(BaseModel):
    dish_id: str; name: str; price: float; quantity: int; veg_type: str; restaurant_id: str; restaurant_name: str
class Cart(BaseModel):
    cart_id: str; items: list[CartItem]; total: float; item_count: int
class Preview(BaseModel):
    confirmation_id: str; expires_in_seconds: int; cart: Cart; requires_high_value_approval: bool; message: str; over_budget: bool = False
class Order(BaseModel):
    order_id: str; status: str; total: float
class Status(BaseModel):
    order_id: str; status: str; next_update_in_seconds: int | None = None

def me():
    return co.get_user(_token.get())

@mcp.tool()
def search_restaurants(query: str = "", cuisine: str | None = None, veg_only: bool = False, max_price: float | None = None,
                       min_rating: float | None = None, max_eta: int | None = None, min_spice: int | None = None, max_spice: int | None = None) -> SearchResult:
    """Search open restaurants. query matches restaurant, cuisine or dish name. Returns dishes safe for this user."""
    return {"restaurants": co.search_restaurants(me(), query, cuisine, veg_only, max_price, min_rating, max_eta, min_spice=min_spice, max_spice=max_spice)}

@mcp.tool()
def get_menu(restaurant_id: str) -> Menu:
    """Get a menu, filtered for the user's diet and allergens."""
    return co.get_menu(me(), restaurant_id)

@mcp.tool()
def add_to_cart(dish_id: str, quantity: int = 1) -> Cart:
    """Add a dish. Diet, allergens, city and open status are checked on the server."""
    return co.add_to_cart(me(), dish_id, quantity)

@mcp.tool()
def update_cart_item(dish_id: str, quantity: int) -> Cart:
    """Set the quantity of a dish already in the cart. 0 removes it."""
    return co.update_cart_item(me(), dish_id, quantity)

@mcp.tool()
def view_cart() -> Cart:
    """View the cart."""
    return co.view_cart(me())

@mcp.tool()
def preview_order() -> Preview:
    """Create a 5-minute confirmation id. Show the preview to the user and wait for approval."""
    return co.preview_order(me())

@mcp.tool()
def place_order(confirmation_id: str, user_confirmation: str | None = None, approve_high_value: bool = False,
                high_value_confirmation: str | None = None) -> Order:
    """Place only after the user explicitly approved the exact preview. Requires a valid confirmation id from preview_order. Above ₹2,000, obtain a second approval and pass high_value_confirmation='I approve this high-value order'."""
    return co.place_order(me(), confirmation_id, approve_high_value, user_confirmation, high_value_confirmation)

@mcp.tool()
def track_order(order_id: str) -> Status:
    """Track your order."""
    return co.track_order(me(), order_id)

@mcp.tool()
def cancel_order(order_id: str) -> Status:
    """Cancel your order before preparation starts."""
    return co.cancel_order(me(), order_id)

class TokenMiddleware:
    """Rejects requests without a valid bearer token and binds the token to tool calls."""
    def __init__(self, app): self.app = app
    async def __call__(self, scope, receive, send):
        if scope["type"] != "http": return await self.app(scope, receive, send)
        auth = dict(scope.get("headers", [])).get(b"authorization", b"").decode()
        token = auth[7:] if auth.lower().startswith("bearer ") else ""
        try: co.get_user(token)
        except co.CommerceError:
            return await JSONResponse({"error": "Valid bearer token required"}, status_code=401)(scope, receive, send)
        reset = _token.set(token)
        try: await self.app(scope, receive, send)
        finally: _token.reset(reset)

app = TokenMiddleware(mcp.streamable_http_app())

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("MCP_PORT", "8001")))
