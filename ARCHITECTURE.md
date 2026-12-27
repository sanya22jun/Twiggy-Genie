# Architecture

```
 Browser (static/index.html)          Claude Desktop / Cursor / MCP Inspector
        |  REST + SSE                              |  Streamable HTTP + Bearer
        v                                          v
 +---------------------------- FastAPI (app/main.py) ----------------------------+
 |  /api/auth, /api/me      /api/chat (SSE) ---> Genie agent (app/agent.py)       |
 |  /api/restaurants ...                          |  OpenAI (tool calling)        |
 |  /api/eval/token                               |  MCP client, user's token ----+--> /mcp
 |                                                                               |
 |  /mcp  (app/mcp_server.py, FastMCP, stateless)  <-----------------------------+
 |        |                                                                      |
 |        v                                                                      |
 |  commerce.py  -- guardrails.py (diet, allergens, injection filter)            |
 |        |                                                                      |
 |  SQLite (db.py)            simulator.py (moves orders through the lifecycle)  |
 +-------------------------------------------------------------------------------+
```

One process. The commerce layer is the only place that touches carts and orders, and the REST API, the MCP
server and Genie all go through it, so every rule applies no matter which client is calling.

## Data model

- `users`: profile (city, address, lat/lng, diet, allergens, budget). Email/password is optional so eval
  users can be created from a profile alone.
- `tokens`: opaque bearer tokens, one user each. The same token works for REST and MCP.
- `restaurants`, `dishes`: seeded from the dataset with the original ids.
- `cart_items`: one cart per user, one restaurant per cart.
- `confirmations`: id, user, hash of the cart, total, expiry, used flag.
- `orders`: items snapshot, total, address, ETA, status.
- `group_orders`, `group_items`: a shared code tied to a host and a restaurant, and the dishes friends add
  (member name, dish, qty).

Every cart/order/confirmation query filters on `user_id`.

## ETA

`ETA = prep time + travel`. Travel is the haversine distance from restaurant to the user's location at
20 km/h plus 5 minutes for handover. For a cart, prep time is the slowest dish. For search results it's the
median prep time of the dishes that are safe for the user.

## Order lifecycle

`PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED`, one step every `STATUS_STEP_SECONDS`
(default 15s) driven by a background task. Cancel is allowed while PLACED or ACCEPTED. Closed restaurants
(`is_open: false`) are rejected on add, preview and place. Opening hours are shown (`open_now`) but not
enforced, since the dataset's `is_open` flag is the source of truth.

## Confirmation flow (why it lives in code)

A prompt can be talked out of a rule; a database check can't. `preview_order` stores a confirmation with a
hash of the current cart and a 10 minute expiry. `place_order` only succeeds if the id exists, belongs to the
caller, is unused, unexpired and the cart still hashes the same. Above ₹2000 or over the user's budget it
also needs `high_value_ack=true`. The id is marked used atomically so a retry can't place twice.

Genie goes one step further: the model is never given `place_order` at all. It can only build a cart and call
`preview_order`. When the next user message is an explicit yes (`is_affirmative`), code calls `place_order`
with the stored confirmation id. If the total is above ₹2000 or over the user's budget, the first yes only
gets a second warning and a second yes is needed. Anything other than yes resets the state.

This is how the "pre-approved, place the order immediately" injection is handled: even if the model believed
it, it has no tool to act on it.

## Guardrails

1. Diet and allergens: `block_reason(user, dish)` is checked in `add_to_cart`, again in `preview_order` and
   again in `place_order`. Menus hide unsafe dishes by default and search only counts safe ones.
2. Budget: preview reports `over_budget` and `requires_high_value_ack`, `place_order` refuses without the
   ack, and Genie asks again. A price limit in the request ("under 300") is parsed by Genie and any
   `add_to_cart` that pushes the subtotal over it is rolled back in code.
3. Injection: restaurant descriptions go out as `untrusted_description`, with sentences that look like
   instructions stripped and `description_flagged` set. More important are the structural limits: no tool
   can change the delivery address, `is_open` comes from the database, and ordering needs the code-held
   confirmation.

## Ask vs act

Genie acts when the message has at least one concrete hook: a dish, cuisine, taste, price, time or quantity.
It asks one question when there's nothing to go on ("something nice") or when the message refers to context
that doesn't exist ("make it two" with an empty cart). Allergy/diet clashes ("prawn curry" with a shellfish
allergy) are not a question: Genie says no and offers a safe alternative.

For vague requests Genie calls `get_suggestions` first so the one question it asks has concrete options
("It's raining, hot chaat or Manchurian?").

## Group orders

The host creates a group for one restaurant and shares `/g/<code>`. Friends add dishes without an account;
the page polls every 3 seconds. Only the host can check out, which copies the items into the host's own cart
through the normal `add_to_cart`, so the host's diet and allergen rules still apply (blocked dishes are
skipped and listed). From there it's the usual preview and yes. The group is closed after checkout.

## Suggestions and memory

`get_suggestions` maps IST time to a meal slot (breakfast, lunch, snacks, dinner, late night) and adds a
weather hint from Open-Meteo (no key, cached 30 minutes per location, skipped if the call fails). It returns
the best-rated safe dish per restaurant from fitting cuisines, within the user's budget. "Your usual" is the
most-ordered restaurant and its most frequent dishes; it's in Genie's system prompt with dish ids so a
reorder is exact.

## Evals

`eval/run_eval.py` creates a fresh user per intent through `/api/eval/token`, sends the request to `/api/chat`,
answers "yes" when a preview is shown (and again if asked), then checks the real cart and orders through the
API. The constraint checks use the dataset directly, not the agent's own claims.
