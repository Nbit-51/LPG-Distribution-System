# Security

Report suspected vulnerabilities privately to the repository owner through GitHub
private vulnerability reporting when available. Do not include credentials, tokens,
consumer identities or production database dumps in public issues.

The application uses bearer authentication. Requests that act on bookings, inventory,
invoices or delivery assignments must enforce role, ownership and agency scope on the
server. Browser state is never an authorization source.

Only sandbox credit and Razorpay test payments are supported. Keep real-money keys
out of this application. Webhook signatures are checked against the original bytes;
callbacks additionally require authoritative captured-payment verification.

Set a persistent random SECRET_KEY (at least 32 characters) for deployed instances.
Changing it signs everyone out. Password resets invalidate older issued tokens.
The development fallback key is ephemeral and unsuitable for multiple workers.

Run explicit migrations before serving new features. Use a DDL-capable migration
account separately from the runtime account. HTTP requests must not alter the schema.
Back up existing data first. Never run historical reseeding or bulk-reset scripts
against production. Do not use seeded weak credentials for deployed access.

Known boundaries: login throttling is process-local; deployments requiring shared
limits should put rate limiting at their ingress. Third-party CDN assets and
browser-local bearer tokens remain a tradeoff; strict CSP without inline scripts
and HttpOnly-cookie sessions are future hardening work for legacy admin templates.
