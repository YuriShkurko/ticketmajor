# TicketMajor

TicketMajor is a small ticket booking demo for the take-home assignment. It supports event
creation, one-ticket reservations with five-minute holds, checkout at a locked price,
dynamic pricing, and live browser updates.

The scope is intentionally narrow: no users, auth, payments, seat maps, or production
deployment. The goal is to show the booking lifecycle, pricing rules, and concurrency
correctness clearly.

Stack: Python 3.12, FastAPI, SQLAlchemy, psycopg, PostgreSQL 16, React, TypeScript, Vite,
pytest, Vitest, and Playwright.

## Quick start with Docker

Requires Docker with Docker Compose.

The main reviewer path runs PostgreSQL, the FastAPI backend, and the Vite frontend together:

```bash
make docker-dev
```

Open:

- Frontend: `http://localhost:5173`
- Backend health: `http://localhost:8000/health`
- API docs: `http://localhost:8000/docs`

No `.env` file is required for the default Docker setup. The backend container connects to
PostgreSQL at `postgres:5432` on the Compose network. The frontend is served on port `5173`,
and `make docker-dev` injects `VITE_API_BASE_URL` so browser requests reach the backend on
port `8000`.

For phone testing on the same Wi-Fi, use the LAN frontend URL printed by `make docker-dev`.
If it scrolls past in the logs, you can print it again on Linux/WSL with:

```bash
echo "http://$(hostname -I | awk '{print $1}'):5173"
```

Open that URL on the phone. Ignore Vite's `172.x.x.x` address; that is Docker's internal
network address, not the phone URL.

Useful Docker commands:

```bash
make docker-dev-detached
make docker-dev-logs
make docker-dev-stop
```

## Local development

Requires Python 3.12 and Node.js/npm.

The local workflow remains available for faster iteration:

```bash
make setup
make db-up
make db-init
make backend
```

In a second terminal:

```bash
make frontend
```

Local URLs are the same as Docker: frontend on `http://localhost:5173`, backend health on
`http://localhost:8000/health`, and API docs on `http://localhost:8000/docs`.

`make setup` installs backend and frontend dependencies and creates `frontend/.env` from
`frontend/.env.example` if needed. Local backend commands use PostgreSQL exposed by Compose
on `localhost:5433`.

Environment variables: `DATABASE_URL` for the backend, `TEST_DATABASE_URL` for backend tests,
and `VITE_API_BASE_URL` for the frontend API base URL.

## Tests

For local test commands, run `make setup` once first. Backend and e2e tests use the
PostgreSQL service from Docker Compose.

```bash
make test-backend
make test-frontend
make test-e2e
make test-e2e-mobile
make test-e2e-concurrency
```

`make test-backend` covers domain rules, service behavior, API behavior, SSE, and
PostgreSQL integration. `make test-frontend` runs lint, unit tests, and a production build.
`make test-e2e` is the real frontend/backend/PostgreSQL Playwright smoke. The other e2e
targets cover mobile layout and the HTTP concurrency acceptance scenario.

The concurrency e2e releases 100 HTTP workers together against capacity 5 and expects 5
successful reservations and 95 clean sold-out responses. It cannot prove literal
same-millisecond arrival, but it verifies all workers wait behind one gate, the gate is
released once, and overlapping requests through real FastAPI and PostgreSQL cannot create
more successful reservations than capacity.

## API

```text
GET  /health
GET  /events
GET  /events/stream
POST /events
GET  /events/{event_id}
GET  /events/{event_id}/stream
POST /events/{event_id}/reserve
POST /reservations/{reservation_id}/checkout
```

Money is represented as integer cents. One reservation represents one general-admission
ticket. Event snapshots include capacity, sold count, active hold count, availability, live
price, and base price so the demo UI can show the system state honestly.

## Booking flow

1. Create or select an event.
2. Reserve one ticket with `POST /events/{event_id}/reserve`.
3. The backend creates a `held` reservation with `expires_at` five minutes in the future and
   stores the current `locked_price_cents`.
4. Availability decreases while the hold is active.
5. Checkout with `POST /reservations/{reservation_id}/checkout`.
6. Checkout converts a valid hold to `purchased` and charges the locked price.
7. Expired holds stop reducing availability without requiring cleanup.

The assignment wording refers to 100 users hitting a checkout endpoint. In this API, users
compete for remaining inventory at reserve time; checkout finalizes an existing valid hold.

## Design notes

### 5-minute holds

A hold is active when status is `held` and the current time is before `expires_at`. Expired
holds do not need a cleanup job to release inventory because availability is derived from
only active holds:

```text
availability = capacity - sold_count - active_hold_count
```

This keeps availability and expiry state honest even if no background worker runs.

### Dynamic pricing and locked prices

Live price depends on sold tickets, not active holds. Every completed 10% of capacity sold
adds 5% of the original base price. For capacity `100` and base price `10000` cents: `0-9`
sold costs `10000`, `10` sold costs `10500`, and `20` sold costs `11000`.

When a reservation is created, the current live price is stored as `locked_price_cents`.
Checkout charges that locked price even if the live price changes later. Prices are stored
as integer cents instead of floats to avoid decimal rounding surprises in money math; when a
percentage calculation does not divide evenly, the result rounds half-up.

### Concurrency safety

PostgreSQL is the source of truth for inventory. It provides row-level locks, constraints,
database time, and transactions; `SELECT ... FOR UPDATE` serializes competing changes for a
single event.

Reserve and checkout both run in transactions. `POST /events/{event_id}/reserve` is where
users compete for remaining inventory: it locks the event row before checking availability
and creating a hold. `POST /reservations/{reservation_id}/checkout` locks the same event row
and then the reservation row before converting a valid hold to a purchase.

The test suite checks this at both the PostgreSQL service/integration layer and over HTTP.
Repeated checkout of an already purchased reservation returns the existing purchase result
and does not increment `sold_count` again.

### Live updates

The frontend uses Server-Sent Events for live state:

- `GET /events/stream` sends catalog updates with event name `catalog`.
- `GET /events/{event_id}/stream` sends selected-event snapshots with event name `snapshot`.

After create, reserve, or newly purchased checkout, the backend publishes a notification so
open streams update quickly. The selected-event stream also performs a 5-second correction
refresh to catch time-based hold expiry. If `EventSource` fails, the frontend falls back to
polling.

The UI shows availability, live price, locked price, countdown, expiry, sold-out state, and
simple live/offline status labels. The layout is responsive for mobile browser testing.

## Trade-offs and assumptions

- No auth, users, or payments: the reservation ID acts as the checkout handle.
- The event catalog is unpaginated because the demo uses a small local dataset.
- The frontend tracks one active local hold at a time because there is no user/account model.
- Expired holds are released logically by snapshot calculations, not by a cleanup job.
- SSE notifications are process-local, which is fine for the single-backend local demo. A
  multi-worker deployment would use PostgreSQL `LISTEN/NOTIFY`, Redis pub/sub, or another
  shared event bus.
- Schema migrations are deferred. Local/test setup uses SQLAlchemy `create_all`; production
  would use Alembic.
- Checkout is modeled as a simple confirmation step with a receipt-style charged price;
  customer details and payment fields are outside scope.

