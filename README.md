# Twiggy Genie — food ordering over MCP

Live app: https://twiggy-genie-74tq.onrender.com (MCP endpoint: /mcp). Free hosting: the first request after 15 idle minutes takes about a minute, and accounts are erased on restart. Chat depends on the Gemini free-tier daily limit.

An end-to-end reference implementation for the Twiggy Genie AI Engineer build brief. It includes a seeded commerce API, a Streamable HTTP MCP server, a browser-based Genie interface, backend-enforced safety rules, and a deterministic evaluation harness.

## Architecture

- **Commerce API:** FastAPI + SQLite (easy local setup; PostgreSQL can replace SQLite for deployment).
- **MCP:** Official MCP Python SDK `FastMCP`, Streamable HTTP at `/mcp`, served by the same app and port as the API.
- **Genie UI:** lightweight responsive web app served by FastAPI.
- **Agent:** Gemini with tool calling (`app/agent.py`), acting through the MCP server. Recent conversation state and pending previews are persisted in SQLite. `place_order` is called only after the agent receives explicit user approval.

## Dataset

The original v1 dataset is included in `data/` without changing IDs:
- 120 restaurants, 3,000 dishes, 40 sample intents.
- Cities: Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune.
- `data/README_dataset.md` documents the source fields.

## Quick start

Requires Python 3.11+.

```bash
python -m venv .venv
# Windows:
.venv\\Scripts\\activate
# macOS/Linux:
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # add GEMINI_API_KEY
uvicorn app.main:app --reload --port 8000   # API, Genie UI and /mcp on one port
```

Open http://localhost:8000. Create a demo profile and start chatting. The database is created and seeded automatically on first startup.

### Test token contract

The evaluator contract is implemented exactly:

```bash
curl -X POST http://localhost:8000/api/eval/token \\
  -H "Content-Type: application/json" \\
  -d '{"diet":"veg","allergens":["peanut"],"city":"Delhi","budget":500}'
```

Response: `{"token":"..."}`. Use it as `Authorization: Bearer <token>` for API requests and the MCP endpoint. Supported diet values: `veg`, `jain`, `eggetarian`, `nonveg`.

## Commerce API

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/eval/token` | Create fresh evaluation user and return bearer token |
| POST | `/api/auth/signup` | Create profile and return token |
| GET | `/api/profile` | Current user profile |
| GET | `/api/restaurants` | Search open restaurants; supports `q`, `cuisine`, `veg_only`, `max_price`, `min_rating`, `max_eta` |
| GET | `/api/restaurants/{id}/menu` | Get menu filtered by profile |
| POST | `/api/cart/items` | Add a dish (server revalidates diet/allergens/open status) |
| GET | `/api/cart` | View current user's cart |
| POST | `/api/orders/preview` | Create 5-minute confirmation id |
| POST | `/api/orders` | Place order with confirmation id and explicit user acknowledgement |
| GET | `/api/orders/{id}` | Track own order |
| POST | `/api/orders/{id}/cancel` | Cancel before preparation |

Interactive API docs: http://localhost:8000/docs

## MCP server

The MCP endpoint is `http://localhost:8000/mcp` (Streamable HTTP, same host as the API). Use the bearer token from `/api/eval/token` or the browser session. The server validates the token on every request and binds tool calls to that user.

Standalone mode, for debugging only: `python -m mcp_server.server` serves it on port 8001.

Tools:
1. `search_restaurants`
2. `get_menu`
3. `add_to_cart`
4. `view_cart`
5. `preview_order`
6. `place_order`
7. `track_order`
8. `cancel_order`
9. `update_cart_item`

For MCP Inspector, connect to `http://localhost:8000/mcp` using Streamable HTTP transport and add `Authorization: Bearer <token>` as a request header. Never share a production token.

## Safety design (enforced in code)

- **Allergens:** every menu result and cart insertion is checked against the user's stored allergen profile.
- **Diet:** vegetarian users cannot add egg/non-veg dishes; Jain users can add only `jain_friendly` dishes; eggetarians cannot add non-veg dishes.
- **Restaurant availability:** closed restaurants are excluded from search and rejected by menu, add-to-cart, preview and final placement.
- **Budget:** search defaults to the user's budget. A cart above the budget is flagged by `preview_order` (`over_budget`) and needs the same two-step second approval as an order above ₹2,000.
- **One restaurant per cart:** adding a dish from another restaurant is rejected.
- **Unknown allergens** (for example "sesame") are accepted and stored; they match no dish today.
- **Confirmation:** `preview_order` issues a random, user-bound, five-minute confirmation id tied to a cart fingerprint. `place_order` checks owner, expiry, one-time use, unchanged cart, current safety policy. The client must show the preview and get the user's approval before calling it. Orders above ₹2,000 or over budget additionally need a two-step approval: the first `place_order` call only records a challenge and fails; the retry must come at least `HIGH_VALUE_MIN_DELAY_SECONDS` (default 5) later and carry `approve_high_value=true` and `high_value_confirmation="I approve this high-value order"`. A model cannot approve in one shot, though this is still not proof of a human click.
- **₹2,000 threshold:** totals above ₹2,000 need a second explicit approval before `place_order` succeeds.
- **Prompt injection:** restaurant descriptions are treated as inert catalogue data. No description is interpolated into system instructions or executable policy.
- **User isolation:** carts, confirmations, orders and persisted agent sessions are scoped to the authenticated user. Newly issued bearer tokens are stored as SHA-256 digests; successful password login rotates the token. Legacy plaintext demo tokens remain readable for compatibility with existing local databases and the evaluator token contract.

The explicit acknowledgement is a protocol-level assertion from the authenticated MCP caller, not cryptographic proof of a human click. A production MCP client must show the exact preview and only send the acknowledgement after a deliberate user action. See [ARCHITECTURE.md](ARCHITECTURE.md) for trust boundaries and limitations.

### ETA note

The ETA calculation uses the restaurant's dataset coordinates and the user's optional `lat`/`lng` delivery coordinates (Haversine distance, 25 km/h assumed travel speed plus a 5-minute buffer), then adds dish preparation time. The automated test token contract supplies only a city, so the implementation falls back to a documented city-centre coordinate for that city. For production, geocode the saved address and replace the assumed speed with a routing provider; do not treat this estimate as a live delivery promise.

## Evals (M6)

Set `GEMINI_API_KEY`, start the app, then run `python -m evals.run_evals`. Results are written to `reports/eval-results.json`. This LLM evaluation calls the configured Gemini endpoint and can incur API usage/cost.

Run deterministic backend guardrail checks without an LLM key:

```bash
python -m evals.run_guardrail_evals
```

This writes `reports/guardrail-results.json`. The included checks cover whole-cart budget enforcement, allergen and diet blocks, closed restaurants, explicit confirmation, confirmation ownership and exclusion of restaurant descriptions from agent-facing catalogue data. These seven checks are a local regression suite, not a substitute for the challenge's 15 hidden MCP ordering tasks.

Run automated tests:

```bash
pytest -q
```

Latest results:

- Guardrail checks (`python -m evals.run_guardrail_evals`): 8 of 8 passed. See `reports/guardrail-results.json`.
<!-- eval:start -->
Last LLM eval: 2026-12-27 13:39, model gemini-3.5-flash-lite

| Metric | Value |
|---|---|
| total | 30 |
| passed | 24 |
| errors | 0 |
| task success rate | 0.8 |
| constraint violations | 0 |
| average tool calls | 3.23 |
| average latency s | 13.59 |
| prompt tokens | 355093 |
| completion tokens | 3207 |
| estimated cost usd | about 0.11 for 30 intents (USD 0.30 input, 2.50 output per 1M tokens; run on the free tier) |

Failed intents: 5, 15, 20, 22, 23, 29
<!-- eval:end -->

### Failures found and fixed
The first 30-intent run passed 19 of 30. After the fixes below, the run above passed 24 of 30. Both had 0 constraint violations.
- Jain requests failed because diet words in the search query were matched against dish names. The server now ignores them and applies the profile's diet and allergies itself.
- Genie asked which cuisine when the request was already clear. The prompt now says to pick a safe match.

Remaining failures: intents 5, 15, 20 and 29 ask for dishes that no open restaurant in that city has, so no cart can be built. Intents 22 and 23 are not yet diagnosed.

## Deployment

One process serves everything: `uvicorn app.main:app --host 0.0.0.0 --port $PORT` (see `Procfile`). Set `GEMINI_API_KEY`, `CORS_ORIGINS` and `DB_PATH`, and point `DB_PATH` at a persistent disk, because SQLite files reset on most free hosts.

## Deployment checklist

- Use managed PostgreSQL and set a production database URL/adapter.
- Put API and MCP behind HTTPS; set `CORS_ORIGINS` to comma-separated exact frontend origins.
- Add login rate limits, audit logs, password-reset flows and periodic token revocation; new bearer tokens are already stored as SHA-256 digests and rotated on login.
- Use persistent background workers for order status transitions and SSE/WebSocket updates.
- Add address geocoding and distance-based routing for accurate ETA.
- Configure MCP clients with per-user short-lived bearer tokens and require a real user interaction before sending the explicit order acknowledgement.
- Run `pytest` and the 25+ intent eval suite in CI before publishing.

## GitHub

Create a **new public repository after the brief unlocks**, then:

```bash
git init
git add .
git commit -m "Build Twiggy Genie MCP food ordering"
git branch -M main
git remote add origin https://github.com/<your-username>/twiggy-genie.git
git push -u origin main
```

Do not commit `.env`, real user tokens, or production secrets.
