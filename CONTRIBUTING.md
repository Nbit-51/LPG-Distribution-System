# Contributing

Use Python 3.11+ and a virtual environment. Follow README setup, create a separate
development database, apply versioned migrations, then run `python -m pytest`.

Keep business changes atomic using `app.database.transaction`. Lock authoritative
rows before making state changes. Use integer paise for money, idempotency keys for
settlement, and server-side object/agency checks on every endpoint.

Never change an applied migration. Add an additive revision under
`migrations/versions`; implement `migrate(execute_query, add_column, add_index)`.
MySQL DDL commits implicitly, so migrations must safely resume after partial failure.
Include concurrency, replay and authorization tests for shared state changes.

Use existing FastAPI/Pydantic and vanilla JS conventions. Render user-provided text
with textContent or escapeHtml. Keep operational statistics database-backed and
label demo/test data. Simulations must not import or call the database layer.

Preserve the MIT license and existing user data. Do not commit `.env`, keys,
screenshots containing personal data, caches or virtual environments.
