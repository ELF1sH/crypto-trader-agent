# API

REST for requests, WebSocket for live updates. All paths start with `/api/v1`.

The Swagger page is the exact reference for REST, because it is generated from the code. This file explains the ideas behind it, and is the reference for the WebSocket.

## 1. Swagger

FastAPI generates the documentation from the routes and types, so it cannot fall behind the code.

| Address | What it is |
|---|---|
| `/docs` | Swagger UI: every REST endpoint, with a form to try it |
| `/openapi.json` | The same description for tools, for example to generate a typed client |

- To try protected endpoints, enter an API key through the **Authorize** button.
- Requests sent from Swagger are real: they place real simulated orders.
- The page itself needs no key. It shows how the API works, but no data.
- **WebSocket messages are not in Swagger**, because the OpenAPI format does not cover them. [Section 7](#7-websocket) is their reference.

The dashboard's TypeScript types are generated from `/openapi.json`, so a changed field shows up as a build error.

## 2. Access

Every request except health checks and Swagger needs the header `X-API-Key`. Keys are never accepted in the address, because addresses end up in logs.

| Key | Can do |
|---|---|
| Account key | Read market data. Read and trade on its own account |
| Admin key | Everything, on every account |

If an account key asks for another account, the answer is `404`, the same as for an account that does not exist.

## 3. Conventions

- **Numbers.** Prices, quantities and money are sent as strings, such as `"100000.10"`, so no client loses precision. Requests must send them as strings too: a JSON number with a decimal point is refused.
- **Times** are ISO 8601 in UTC, such as `2026-12-27T08:00:00Z`.
- **Symbol.** Market endpoints take `symbol`, which is `BTCUSDT` by default.
- **Long lists** take `limit` (100 by default, 1,000 at most) and return `next_cursor`. Pass it as `cursor` to get the next page. Newest first, except candles and other time series, which are oldest first and take `start` and `end`, both included. Without `start` they return the newest rows, and have no next page.
- **Errors** always have the same shape:

```json
{
  "error": {
    "code": "prices_stale",
    "message": "No price for 14 seconds. New orders are rejected.",
    "details": {}
  }
}
```

| Status | Code | When |
|---|---|---|
| 401 | `invalid_api_key` | The key is missing, wrong or revoked |
| 403 | `admin_required` | An account key called an admin endpoint |
| 404 | `not_found` | It does not exist, or belongs to another account |
| 409 | `order_already_final` | Cancelling an order that is already filled, cancelled or rejected |
| 409 | `account_not_empty` | Reset or close with open positions or unfinished orders |
| 409 | `account_closed` | Trading on a closed account |
| 409 | `name_taken` | Another account already has this name |
| 422 | `invalid_request` | A field is missing or wrong, including price step, quantity step and minimum value |
| 503 | `prices_stale` | New order while prices are stale or recovery is running, or no price has arrived yet |

## 4. Market data

Any valid key.

| Method and path | Returns |
|---|---|
| `GET /market/instruments` | Steps, minimum value, fees and maximum leverage |
| `GET /market/ticker` | Last price, mark price, best bid and ask, their time, and whether they are stale |
| `GET /market/order-book` | The current 20 levels |
| `GET /market/candles` | Candles. `interval`: `1m`, `5m`, `15m`, `1h`, `4h`, `1d`. `price`: `last` (default) or `mark` |
| `GET /market/indicators` | Indicator values for the same intervals. `names`, for example `rsi_14,ema_20` |
| `GET /market/funding-rates` | Funding history |
| `GET /market/metrics` | Open interest and long/short ratios |
| `GET /market/order-book-snapshots` | Saved 20-level books |
| `GET /market/fear-greed` | Fear & Greed history |

**Indicators:** simple and exponential moving averages (`sma_N`, `ema_N`), RSI (`rsi_N`), MACD (`macd_12_26_9`) and average true range (`atr_N`). They use finished candles only. Up to 10 at once, each with a length of up to 500. MACD also returns its signal line and histogram.

## 5. Accounts and trading

An account key for its own account, or the admin key.

| Method and path | What it does |
|---|---|
| `GET /me` | Whether the key is an account or admin key, and which account it belongs to |
| `GET /accounts/{account_id}` | Balance, free balance, equity, margin in use |
| `POST /accounts/{account_id}/orders` | Places an order |
| `GET /accounts/{account_id}/orders` | Orders. Filters: `status`, `type`, `position_side` |
| `GET /accounts/{account_id}/orders/{order_id}` | One order with its trades |
| `DELETE /accounts/{account_id}/orders/{order_id}` | Cancels an order |
| `DELETE /accounts/{account_id}/orders` | Cancels all unfinished orders |
| `GET /accounts/{account_id}/positions` | Positions. Filter: `status` |
| `GET /accounts/{account_id}/trades` | Trade history, with the side, action and type of each trade's order |
| `GET /accounts/{account_id}/ledger` | Every balance change |
| `GET /accounts/{account_id}/equity` | Balance and equity over time. `interval`: `5m` (default, every value), `1h` or `1d` (the last value of each) |
| `GET /accounts/{account_id}/stats` | Statistics, defined in [trading rules](trading-rules.md#12-statistics) |

### Placing an order

| Field | Required | Notes |
|---|---|---|
| `position_side` | Yes | `long` or `short` |
| `action` | Yes | `open` (also adds to a position) or `close` |
| `type` | Yes | `market`, `limit`, `stop_loss` or `take_profit` |
| `quantity` | Yes | In BTC. A closing order larger than the position closes only what is left |
| `leverage` | For `open` only | A whole number from 1 to 20. There is no default. Orders with different leverage can add to the same position, and its `leverage` is then [the average](trading-rules.md#4-opening-and-adding-to-a-position) |
| `limit_price` | For `limit` only | |
| `trigger_price` | For `stop_loss` and `take_profit` only | These two need `action: close` and an open position |
| `client_order_id` | No, but recommended | Your own ID. Sending the same one again returns the first order, so retrying is safe |
| `symbol` | No | `BTCUSDT` by default |

```json
{
  "client_order_id": "my-order-42",
  "position_side": "long",
  "action": "open",
  "type": "limit",
  "quantity": "0.010",
  "leverage": 5,
  "limit_price": "99500.00"
}
```

The answer is `202 Accepted`, with the order in status `pending`. It means the order was saved, **not** that it was filled. If the `client_order_id` was used before, the answer is `200` with the first order.

The result arrives over WebSocket a moment later. Clients without a WebSocket can read the order again. A rejected order has a `reject_reason`, listed in [trading rules](trading-rules.md#2-path-of-an-order).

There is no separate "close position" endpoint. Closing is a market order with `action: close`.

## 6. Admin and system

| Method and path | Key | What it does |
|---|---|---|
| `GET /accounts` | Admin | All accounts with balance, equity and return |
| `POST /accounts` | Admin | Creates an account: name, starting balance |
| `PATCH /accounts/{account_id}` | Admin | Renames an account |
| `POST /accounts/{account_id}/reset` | Admin | Back to the starting balance. History stays |
| `POST /accounts/{account_id}/close` | Admin | Closes the account and revokes its keys |
| `GET /accounts/{account_id}/api-keys` | Admin | Keys, without the secret part |
| `POST /accounts/{account_id}/api-keys` | Admin | Creates a key. The full key is in this answer only |
| `DELETE /accounts/{account_id}/api-keys/{key_id}` | Admin | Revokes a key |
| `GET /system/status` | Any | `live`, `stale` or `recovering`, and the age of the last price |
| `GET /system/data-health` | Admin | Age and gaps of each kind of data, database size, free disk space |
| `GET /health` | None | For Docker: whether the API runs and can reach Postgres |

## 7. WebSocket

One connection at `/api/v1/ws`, with the same `X-API-Key` header when connecting. A wrong key closes the connection with code `1008`.

### Client to server

```json
{ "action": "subscribe", "channels": ["ticker", "candles:1m", "account:7d0c1f9e-5a0b-4f0e-9a51-2f7f0c1b7f11"] }
```

`unsubscribe` has the same shape.

| Channel | Content | Key |
|---|---|---|
| `ticker` | Last and mark price, best bid and ask, about once a second | Any |
| `order_book` | The 20-level book, about once a second | Any |
| `candles:{interval}` | Each candle when it finishes | Any |
| `status` | Changes between `live`, `stale` and `recovering` | Any |
| `account:{account_id}` | Orders, trades, positions and balance of one account | Its own key, or admin |

### Server to client

Every message has the same outer shape:

```json
{
  "channel": "account:7d0c1f9e-5a0b-4f0e-9a51-2f7f0c1b7f11",
  "type": "order_updated",
  "time": "2026-12-27T08:00:00.412Z",
  "data": {}
}
```

| Type | `data` is |
|---|---|
| `subscribed`, `unsubscribed` | The list of channels |
| `snapshot` | The current state of the channel, sent once after subscribing |
| `ticker`, `order_book`, `candle`, `status` | The same as the matching REST answer |
| `order_updated`, `trade_created`, `position_updated`, `balance_updated` | The same as the matching REST answer |
| `recovery_finished` | The recovered trades of this account |
| `error` | The same `code` and `message` as REST errors |

- Revoking a key closes its open connections at once, with code `1008`.
- After reconnecting, subscribe again. The snapshot brings the client up to date. Messages missed in between are not sent again, but trades and orders can be read through REST.
- The server sends a ping regularly and closes connections that do not answer.
- A client that reads too slowly loses old ticker and book messages, never account messages. If its queue still grows too long, it is disconnected with code `1013`.
