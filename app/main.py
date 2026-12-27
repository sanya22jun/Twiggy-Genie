import asyncio
import contextlib
import json
import logging
import os
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import agent, auth, commerce, db, groups, simulator, suggestions
from .mcp_server import mcp

STATIC = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static")
PORT = int(os.getenv("PORT", "8000"))
MCP_URL = os.getenv("MCP_INTERNAL_URL", f"http://127.0.0.1:{PORT}/mcp/")

mcp_app = mcp.streamable_http_app()


@contextlib.asynccontextmanager
async def lifespan(_):
    db.init_db()
    task = asyncio.create_task(simulator.run())
    async with mcp.session_manager.run():
        yield
    task.cancel()


api = FastAPI(title="Twiggy", lifespan=lifespan)


@api.exception_handler(commerce.CommerceError)
async def commerce_error(_, exc):
    return JSONResponse({"detail": str(exc)}, status_code=400)


class Profile(BaseModel):
    name: Optional[str] = None
    city: str = "Bengaluru"
    address: Optional[str] = None
    diet: str = "veg"
    allergens: list[str] = []
    budget: int = 500


class Signup(BaseModel):
    email: str
    password: str
    profile: Profile = Profile()


class Login(BaseModel):
    email: str
    password: str


class CartAdd(BaseModel):
    dish_id: str
    quantity: int = 1
    set_quantity: bool = False
    replace_cart: bool = False


class PlaceOrder(BaseModel):
    confirmation_id: str
    high_value_ack: bool = False


class ChatIn(BaseModel):
    session_id: str
    message: str


class GroupIn(BaseModel):
    restaurant_id: str


class GroupItemIn(BaseModel):
    member: str
    dish_id: str
    qty: int = 1


# ---- auth ----

@api.post("/api/eval/token")
def eval_token(profile: Profile):
    return {"token": auth.issue_token(auth.create_user(profile.model_dump()))}


@api.post("/api/auth/signup")
def signup(body: Signup):
    return {"token": auth.signup(body.email, body.password, body.profile.model_dump())}


@api.post("/api/auth/login")
def login(body: Login):
    return {"token": auth.login(body.email, body.password)}


@api.post("/api/auth/logout")
def logout(request: Request, user=Depends(auth.current_user)):
    auth.revoke_token(auth.bearer_token(request.headers.get("authorization")))
    return {"ok": True}


@api.get("/api/me")
def me(user=Depends(auth.current_user)):
    return user


@api.put("/api/me")
def update_me(profile: Profile, user=Depends(auth.current_user)):
    auth.update_profile(user["id"], profile.model_dump())
    return auth.get_user(user["id"])


# ---- catalogue ----

@api.get("/api/restaurants")
def restaurants(query: Optional[str] = None, city: Optional[str] = None, cuisine: Optional[str] = None,
                veg_only: bool = False, max_price: Optional[int] = None, min_rating: Optional[float] = None,
                max_eta_minutes: Optional[int] = None, limit: int = 10, user=Depends(auth.current_user)):
    return commerce.search_restaurants(user, query, city, cuisine, veg_only, max_price, min_rating,
                                       max_eta_minutes, limit)


@api.get("/api/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str, only_safe: bool = True, user=Depends(auth.current_user)):
    return commerce.get_menu(user, restaurant_id, only_safe)


# ---- cart and orders ----

@api.get("/api/cart")
def cart(user=Depends(auth.current_user)):
    return commerce.view_cart(user)


@api.post("/api/cart")
def cart_add(body: CartAdd, user=Depends(auth.current_user)):
    return commerce.add_to_cart(user, body.dish_id, body.quantity, body.set_quantity, body.replace_cart)


@api.delete("/api/cart")
def cart_clear(user=Depends(auth.current_user)):
    return commerce.clear_cart(user)


@api.post("/api/orders/preview")
def preview(user=Depends(auth.current_user)):
    return commerce.preview_order(user)


@api.post("/api/orders")
def place(body: PlaceOrder, user=Depends(auth.current_user)):
    return commerce.place_order(user, body.confirmation_id, body.high_value_ack)


@api.get("/api/orders")
def orders(user=Depends(auth.current_user)):
    return commerce.list_orders(user)


@api.get("/api/orders/{order_id}")
def order(order_id: str, user=Depends(auth.current_user)):
    return commerce.track_order(user, order_id)


@api.post("/api/orders/{order_id}/cancel")
def cancel(order_id: str, user=Depends(auth.current_user)):
    return commerce.cancel_order(user, order_id)


def _sse(data):
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


@api.get("/api/orders/{order_id}/stream")
async def order_stream(order_id: str, token: str):
    # EventSource can't send headers, so the token comes as a query param
    user = auth.user_from_token(token)
    if not user:
        raise HTTPException(401, "invalid token")
    commerce.track_order(user, order_id)

    async def events():
        last = None
        while True:
            o = commerce.track_order(user, order_id)
            if o["status"] != last:
                last = o["status"]
                yield _sse(o)
            if last in ("DELIVERED", "CANCELLED"):
                return
            await asyncio.sleep(2)

    return StreamingResponse(events(), media_type="text/event-stream")


# ---- Genie ----

@api.post("/api/chat")
async def chat(body: ChatIn, request: Request, user=Depends(auth.current_user)):
    token = auth.bearer_token(request.headers.get("authorization"))

    async def events():
        try:
            async for ev in agent.run_turn(user, token, body.session_id, body.message, MCP_URL):
                yield _sse(ev)
        except Exception as e:
            logging.exception("chat turn failed")
            yield _sse({"type": "error", "message": f"Genie hit an error: {e.__class__.__name__}"})

    return StreamingResponse(events(), media_type="text/event-stream")


@api.post("/api/chat/reset")
def chat_reset(body: ChatIn, user=Depends(auth.current_user)):
    agent.reset_session(user["id"], body.session_id)
    return {"ok": True}


@api.get("/api/suggestions")
def get_suggestions(user=Depends(auth.current_user)):
    return {**suggestions.suggestions(user), "usual": suggestions.usual(user)}


# ---- group orders: friends add items from a shared link without logging in ----

@api.post("/api/groups")
def group_create(body: GroupIn, user=Depends(auth.current_user)):
    return groups.create_group(user, body.restaurant_id)


@api.get("/api/groups/{code}")
def group_get(code: str):
    return groups.get_group(code, with_menu=True)


@api.post("/api/groups/{code}/items")
def group_add(code: str, body: GroupItemIn):
    return groups.add_item(code, body.member, body.dish_id, body.qty)


@api.delete("/api/groups/{code}/items/{item_id}")
def group_remove(code: str, item_id: int):
    return groups.remove_item(code, item_id)


@api.post("/api/groups/{code}/checkout")
def group_checkout(code: str, user=Depends(auth.current_user)):
    return groups.checkout(user, code)


@api.get("/g/{code}")
def group_page(code: str):
    return FileResponse(os.path.join(STATIC, "group.html"))


@api.get("/healthz")
def health():
    return {"ok": True}


@api.get("/")
def index():
    return FileResponse(os.path.join(STATIC, "index.html"))


api.mount("/static", StaticFiles(directory=STATIC), name="static")
api.mount("/mcp", mcp_app)


class McpAuth:
    """Rejects /mcp calls without a valid bearer token before they reach the MCP app."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and (scope["path"] == "/mcp" or scope["path"].startswith("/mcp/")):
            if scope["path"] == "/mcp":
                scope = dict(scope, path="/mcp/", raw_path=b"/mcp/")
            headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
            if not auth.user_from_token(auth.bearer_token(headers.get("authorization"))):
                resp = JSONResponse(
                    {"error": "unauthorized", "hint": "POST /api/eval/token to get a bearer token"},
                    status_code=401, headers={"WWW-Authenticate": "Bearer"})
                await resp(scope, receive, send)
                return
        await self.inner(scope, receive, send)


app = McpAuth(api)
