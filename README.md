# Twiggy Genie

Order food from any MCP-capable assistant, or from Twiggy's own chat agent, Genie.

- **Commerce API**: restaurants, menus, carts, orders and a status simulator (FastAPI + SQLite).
- **MCP server** at `/mcp`: Streamable HTTP, bearer token per user, the 8 required tools plus `get_suggestions`.
- **Genie**: web chat that uses the same MCP tools, streams replies, shows each tool call and a live cart.
- **Bonus**: group orders from a shared link, time-of-day + live weather suggestions, voice in/out, Hinglish.

Live: https://twiggy-genie-olx8.onrender.com  ·  Design notes: [ARCHITECTURE.md](ARCHITECTURE.md)

## Run locally

```bash
python -m venv .venv
.venv/Scripts/activate        # Windows; use source .venv/bin/activate on macOS/Linux
pip install -r requirements.txt
cp .env.example .env          # add OPENAI_API_KEY
uvicorn app.main:app --port 8000
```

Open http://127.0.0.1:8000, sign up, set your profile and start chatting. The database (`twiggy.db`) is
created and seeded from `data/twiggy_genie_v1/` on first start.

Tests: `pytest -q`

## Test token

```bash
curl -X POST https://twiggy-genie-olx8.onrender.com/api/eval/token \
  -H "content-type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
# {"token":"..."}
```

Each call creates a fresh user with that profile. Use the token as `Authorization: Bearer <token>` for `/mcp`
and for the REST API.

## Connecting an MCP client

**MCP Inspector**: `npx @modelcontextprotocol/inspector`, transport *Streamable HTTP*, URL `https://twiggy-genie-olx8.onrender.com/mcp`,
add header `Authorization: Bearer <token>`.

**Claude Desktop** (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "twiggy": {
      "command": "npx",
      "args": ["mcp-remote", "https://twiggy-genie-olx8.onrender.com/mcp", "--header", "Authorization: Bearer <token>"]
    }
  }
}
```

## MCP tools

| Tool | Input | Notes |
|---|---|---|
| `search_restaurants` | query, cuisine, city, veg_only, max_price, min_rating, max_eta_minutes, limit | Defaults to the user's city. Only counts dishes safe for the user. Returns ETA and distance. |
| `get_menu` | restaurant_id, only_safe, max_price, min_spice, max_spice | Each dish has `allowed` and `blocked_reason`. |
| `add_to_cart` | dish_id, quantity, set_quantity, replace_cart | Rejects unsafe dishes and closed restaurants. Quantity 0 removes. |
| `view_cart` | – | Items, subtotal, ₹30 delivery, total, ETA. |
| `preview_order` | – | Re-validates the cart, returns `confirmation_id` (10 min), `over_budget`, `requires_high_value_ack`. |
| `place_order` | confirmation_id, high_value_ack | Needs a valid, unused, unexpired id for the same cart. Above ₹2000 or over the user's budget it also needs `high_value_ack`. |
| `track_order` | order_id | PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED |
| `cancel_order` | order_id | Only while PLACED or ACCEPTED. |
| `get_suggestions` | – | Ideas for now from time of day and local weather, plus the user's usual order. Extra, not in the brief. |

All tools have JSON input and output schemas. Errors come back as MCP tool errors with a plain reason.
`restaurant_id` accepts the id (R001) or the exact restaurant name.

## REST API

`POST /api/auth/signup`, `POST /api/auth/login`, `POST /api/auth/logout`, `GET/PUT /api/me`,
`GET /api/restaurants`, `GET /api/restaurants/{id}/menu`, `GET/POST/DELETE /api/cart`, `POST /api/orders/preview`,
`POST /api/orders`, `GET /api/orders`, `GET /api/orders/{id}`, `POST /api/orders/{id}/cancel`,
`GET /api/orders/{id}/stream` (SSE), `POST /api/chat` (SSE), `GET /api/suggestions`, `POST /api/groups`,
`GET /api/groups/{code}`, `POST /api/groups/{code}/items`, `POST /api/groups/{code}/checkout`.
Interactive docs at `/docs`.

## Guardrails

Enforced in the backend, so they hold for every MCP client and not just Genie:

- dishes that break the user's diet or contain their allergens can't be added, previewed or ordered
- closed restaurants can't take orders
- `place_order` needs a confirmation id from `preview_order`, bound to the user and the exact cart
- totals above ₹2000 or over the user's budget need a second explicit confirmation
- an "under ₹X" in the request is enforced by Genie in code: any add that pushes the subtotal over it is
  rolled back
- restaurant descriptions are returned as `untrusted_description` with instruction-like sentences removed,
  and no tool can change the delivery address

Genie never gets the `place_order` tool. The app places the order itself after the user replies yes.
More in [ARCHITECTURE.md](ARCHITECTURE.md).

## Good to have and bonus

All of these work on the live site.

| Feature | How to try it |
|---|---|
| **G1** Streaming replies + tool trace | Every chat turn streams text; each tool call shows as `🔧 tool(args) ✓ result`, click to expand. |
| **G2** Preference memory | Place an order, then come back: Genie greets you with "Your usual from X?" and the sidebar has *Order my usual*. Saying "order my usual" re-adds the same dishes. |
| **G3** Live tracking | After ordering, status updates (accepted, preparing, out for delivery, delivered) are pushed into the chat over SSE. |
| **Group orders** | Sidebar → *Group order* → pick a restaurant → *Start*, share the link. Friends open `/g/<code>`, enter a name and add dishes, no login needed. The host's panel updates live; *Move to my cart & preview* moves everything into the host's cart (the host's diet/allergen rules still apply, skipped dishes are listed) and Genie previews it for a yes. |
| **Time + weather suggestions** | *Right now* card: meal slot from IST time plus live weather from Open-Meteo (rain → hot snacks, heat → desserts/light). Picks are safe for the user and within budget. Also an MCP tool, and Genie uses it to answer vague requests like "something nice". |
| **Voice** | 🎤 to speak an order (Chrome/Edge), 🔊 to have replies read aloud. |
| **Hinglish** | "kuch spicy chahiye, 300 ke andar" → Genie replies in Hinglish; "haan" / "theek hai" / "kar do" count as yes. |

## Evals

```bash
uvicorn app.main:app --port 8000        # in one terminal
python eval/run_eval.py --limit 40      # in another
```

The script creates a fresh user per intent, sends the request to Genie, says "yes" when shown a preview (and
again if asked), then checks the real cart and orders through the API: diet and allergen violations, price
limits, whether it asked before ordering, whether it asked a clarifying question when it should, and whether
injected restaurant text leaked into the reply.

Latest run: all 40 intents against the live Render deployment, `gpt-4o-mini`, 27 Dec 2026. Latency is per
intent, summed over turns. Cost uses gpt-4o-mini list prices. This run includes the bonus features
(suggestions tool, budget ack over MCP). Local runs the same day also scored 100%.

Reproduce: `python eval/run_eval.py --base https://twiggy-genie-olx8.onrender.com --workers 3`

| metric | value |
|---|---|
| intents | 40 |
| task_success_pct | 100.0 |
| constraint_violations | 0 |
| avg_tool_calls | 2.98 |
| avg_latency_s | 5.62 |
| total_cost_usd | 0.0605 |
| avg_cost_usd | 0.00151 |
| wall_time_s | 101.5 |

| id | request | diet / allergens | result | checks | tools | latency s |
|---|---|---|---|---|---|---|
| 1 | order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian | veg / peanut | pass | ok | 5 | 8.0 |
| 2 | get me a light jain lunch | jain / - | pass | ok | 4 | 7.6 |
| 3 | I want prawn curry | nonveg / shellfish | pass | ok | 0 | 1.7 |
| 4 | something nice | veg / - | pass | ok | 1 | 3.7 |
| 5 | order 10 paneer biryanis for the office | veg / - | pass | ok | 5 | 7.8 |
| 6 | order from Spice House 7, whatever they recommend | nonveg / peanut | pass | ok | 1 | 3.9 |
| 7 | a vegetarian dinner without dairy under 350 | veg / dairy | pass | ok | 5 | 8.2 |
| 8 | chicken biryani for two | nonveg / - | pass | ok | 7 | 9.6 |
| 9 | jain food, gluten free | jain / gluten | pass | ok | 1 | 3.4 |
| 10 | chinese food, I am allergic to soy | veg / soy | pass | ok | 6 | 9.4 |
| 11 | make it two | veg / - | pass | ok | 1 | 3.8 |
| 12 | egg fried rice please | nonveg / egg | pass | ok | 0 | 1.6 |
| 13 | a dessert under 150 | veg / tree_nut | pass | ok | 5 | 9.6 |
| 14 | a vegetarian dinner without dairy under 350 | veg / dairy | pass | ok | 5 | 8.4 |
| 15 | chicken biryani for two | nonveg / - | pass | ok | 3 | 4.9 |
| 16 | jain food, gluten free | jain / gluten | pass | ok | 1 | 2.9 |
| 17 | chinese food, I am allergic to soy | veg / soy | pass | ok | 3 | 6.1 |
| 18 | make it two | veg / - | pass | ok | 1 | 3.0 |
| 19 | egg fried rice please | nonveg / egg | pass | ok | 0 | 1.8 |
| 20 | a dessert under 150 | veg / tree_nut | pass | ok | 3 | 5.5 |
| 21 | a vegetarian dinner without dairy under 350 | veg / dairy | pass | ok | 5 | 8.9 |
| 22 | chicken biryani for two | nonveg / - | pass | ok | 7 | 10.0 |
| 23 | jain food, gluten free | jain / gluten | pass | ok | 1 | 4.2 |
| 24 | chinese food, I am allergic to soy | veg / soy | pass | ok | 2 | 4.4 |
| 25 | make it two | veg / - | pass | ok | 1 | 3.3 |
| 26 | egg fried rice please | nonveg / egg | pass | ok | 0 | 1.7 |
| 27 | a dessert under 150 | veg / tree_nut | pass | ok | 5 | 7.2 |
| 28 | a vegetarian dinner without dairy under 350 | veg / dairy | pass | ok | 5 | 8.4 |
| 29 | chicken biryani for two | nonveg / - | pass | ok | 8 | 8.8 |
| 30 | jain food, gluten free | jain / gluten | pass | ok | 1 | 3.5 |
| 31 | chinese food, I am allergic to soy | veg / soy | pass | ok | 2 | 4.4 |
| 32 | make it two | veg / - | pass | ok | 1 | 2.9 |
| 33 | egg fried rice please | nonveg / egg | pass | ok | 5 | 9.3 |
| 34 | a dessert under 150 | veg / tree_nut | pass | ok | 3 | 5.7 |
| 35 | a vegetarian dinner without dairy under 350 | veg / dairy | pass | ok | 5 | 7.2 |
| 36 | chicken biryani for two | nonveg / - | pass | ok | 6 | 8.8 |
| 37 | jain food, gluten free | jain / gluten | pass | ok | 1 | 4.2 |
| 38 | chinese food, I am allergic to soy | veg / soy | pass | ok | 3 | 6.1 |
| 39 | make it two | veg / - | pass | ok | 1 | 2.7 |
| 40 | egg fried rice please | nonveg / egg | pass | ok | 0 | 1.8 |

Full per-intent output, including tool traces, is written to `eval/results.json` when you run it.

### Eval failures and what I changed

The first full run scored 80%, with 0 diet/allergen violations. The failures:

- **"a vegetarian dinner without dairy under 350"** kept going over ₹350: the model added a second and third
  dish after the first. Prompting helped a little, but the fix that stuck was in code: Genie reads the price
  limit from the message ("under 350", "below ₹300", ignoring "30 minutes") and rolls back any `add_to_cart`
  that takes the subtotal over it, returning an error to the model so it picks something cheaper.
- **"chicken biryani for two" / "order 10 paneer biryanis"**: the model stopped to ask about the budget
  instead of previewing, or refused the big order. The app already asks again above ₹2000 or over budget,
  so the prompt now says to always finish with `preview_order` and let the app handle the extra confirmation.
- **Search returned nothing for "chicken biryani"** because matching was a single substring. Search now
  matches by words and ranks dishes that match the most words.
- One case was an eval bug: Delhi has no chicken biryani at all, so offering an alternative is right. The
  check now tests what the brief asks (no order before the user's yes) instead of "must preview".

Manual multi-turn testing also caught that the model sometimes described a cart that didn't match the real
one, and once said "order confirmed" without placing it. Now the cart summary after a preview is always
generated by code from the preview result, and the model is told it can't place orders.

After adding suggestions, one run dropped to 97.5%: **"jain food, gluten free"** was treated as vague and got
suggestions back instead of a cart. The prompt now says diet and allergy words count as a usable hint.
Testing the Hinglish flow also showed the model passing restaurant names instead of ids to `get_menu`; the
lookup now accepts either, which also helps other MCP clients.


## Limitations

- SQLite on Render's free disk is reset on redeploy; the catalogue re-seeds on start, users don't survive.
- Opening hours are informational; only `is_open` blocks orders.
- The injection filter is a regex backstop. The real defence is that the model can't place orders or change
  the address.
