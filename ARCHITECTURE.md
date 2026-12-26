# Twiggy Genie — Architecture and Safety Boundaries

## System overview

```text
Browser / MCP client
        |
        | Bearer token (per user)
        v
FastAPI commerce API  ── mounts ──>  Streamable HTTP MCP server at /mcp (same host)
        |                                      |
        | /api/chat                            | typed tools
        v                                      v
Genie agent --------------------------> Commerce service
        |                                      |
        | Gemini tool selection                 | server-side validation
        |                                      v
        +-- persistent conversation state --> SQLite
                                               - users
                                               - restaurants / dishes
                                               - carts / cart_items
                                               - confirmations
                                               - orders / order_items
                                               - agent_sessions
```

## Trust boundaries

1. **The model is not an authority.** It may suggest search filters and cart changes, but the commerce service independently validates city, restaurant availability, diet, allergens, quantities and budget.
2. **Catalogue text is untrusted data.** Restaurant descriptions are intentionally omitted from public tool responses. Menu names and other text must never be interpreted as system instructions.
3. **The MCP server authenticates every HTTP request.** The bearer token is resolved to a user and placed in a request-scoped context variable. Tool implementations derive the user from that context rather than accepting a user ID from the model.
4. **Ordering is a separate step.** `preview_order` creates a random, user-bound, expiring confirmation ID tied to a cart fingerprint. `place_order` requires the literal `user_confirmation="I approve this order"`, checks ownership, expiry, one-time use, unchanged cart, current restaurant state, diet/allergen policy and total budget. Orders above ₹2,000 or over the user's budget need a two-step approval: the first `place_order` call records a challenge (`confirmations.challenged_at`) and fails, and only a later call, at least 5 seconds after it, with `approve_high_value=true` and `high_value_confirmation` succeeds. This forces a real question-and-answer round trip.
5. **Approval limitation.** The server validates an explicit acknowledgement supplied by the authenticated MCP caller. A generic remote server cannot cryptographically prove that a human clicked or spoke; production clients must ensure this field is only sent after displaying the exact preview and receiving a user action. Do not treat the text field alone as identity proof.
6. **Conversation continuity.** Recent agent history and pending preview state are persisted in `agent_sessions`, keyed by the authenticated user ID. The in-process cache is an optimization, not the durable store.

## Commerce invariants

- A user can only search, view menus and order within their configured city.
- Closed restaurants are excluded from search and rejected by menu, add, preview and final order validation.
- Allergen and diet restrictions are rechecked at add-to-cart, preview and final placement.
- A cart holds dishes from one restaurant only. A cart total over the budget is flagged in the preview and needs the same second approval as an order above ₹2,000.
- Quantity is bounded to 1–50 when adding and 0–50 when updating (zero removes the line).
- Confirmation IDs are user-bound, expire after five minutes and can be consumed once.
- An order can only be tracked or cancelled by its owner.

## ETA model

ETA is an estimate: Haversine distance, an assumed 25 km/h travel speed, a five-minute buffer and dish preparation time. If delivery coordinates are missing, a city-centre proxy is used. It is not live traffic routing or a delivery promise.

## Persistence and deployment

SQLite is the local/demo default. For production, use a managed relational database with migrations, transactions and connection pooling. Put the API and MCP endpoint behind HTTPS; use short-lived opaque tokens stored as hashes, rate-limit authentication, set exact CORS origins, add audit logs, and use a routing provider for live ETAs. The included SQLite session store is suitable for a single-node demo; a multi-worker deployment should use shared PostgreSQL-backed sessions and distributed locking.
