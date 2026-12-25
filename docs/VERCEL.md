# Dealer on Vercel

Use the repository root as the Vercel project root. Keep framework and runtime settings under each service in [vercel.json](../vercel.json). Rewrites preserve the request path.

| Component | Route or trigger | Responsibilities |
|---|---|---|
| app | /api/* | FastAPI requires reviewer or viewer credentials. Existing unprefixed routes remain available in local and Compose installations. |
| frontend | All other paths | Vite serves the dashboard and /signup. Only the static shell is public. |
| worker | PostgreSQL queue, no inbound requests | A daemon runs python -m backend.worker with the native dealer_engine extension. |

No Vercel URL bindings are needed. The browser calls relative URLs. The API and worker communicate through PostgreSQL. Never inject a private service URL, database connection or password into the Vite bundle.

## Environment

- In Vercel, configure DATABASE_URL for the API and DATABASE_URL_UNPOOLED for the worker using the same Neon branch. The worker holds a session advisory lock. Use TLS. Keep DEAL_LOCAL_DB unset. Use a separate database branch for previews. Startup creates tables and seeds missing issue IDs.
- Set REVIEW_PASSWORD and optionally VIEW_PASSWORD in the server environment. Signing up does not grant either role.
- Set NEON_AUTH_BASE_URL or VITE_NEON_AUTH_URL to the public branch Auth URL at build time. Add the exact application origins to the Neon Auth trusted domains. Without a URL, the registration page displays an unavailable message. The CLI's local environment pull does not set Vercel project variables.
- The worker needs a reachable provider. For Gemini set DEAL_PROVIDER=gemini, GEMINI_MODEL and GEMINI_API_KEY. Confirm authorization to send documents to the provider before enabling it. Local workstation Ollama on loopback is inaccessible from hosted instances.
- The worker count is zero in Singapore (sin1), the same region as the Neon database (aws-ap-southeast-1). Set the project function region to Singapore too. Approve running costs before changing the count to one. Until then submitted jobs stay queued. Container-local checkpoints do not survive replacement. Reviews, events and reports persist in PostgreSQL.
- Ensure deploy/init.sql and policies are included in the Python deployment. Keep credentials and review artifacts out of the repository. Do not use a production database for development smoke checks.

## Limits

- Ten failed sign-ins from one address within 15 minutes block that address, including correct passwords, until the oldest failures expire. IPv6 callers are counted per /64.
- Uploads and corrections together are limited to 50 in any 24 hours. Set DEAL_DAILY_REVIEWS to change this. Retrying or resuming an existing review is not counted.
- vercel.json sends the security headers. The content security policy allows connections to this site and Neon Auth only. Add any new outside service to connect-src.

## Validation

Install the root and frontend npm dependencies using npm ci and npm --prefix frontend ci. Run npm run build and vercel dev --local with a disposable database and local reviewer password. For standalone Vite, DEAL_DEV_API_ORIGIN overrides the development proxy target. Vercel handles /api/* routing itself.

Check GET /, GET /signup, unauthenticated GET /api/operations (401), authenticated GET /api/operations (200), POST /api/reviews with a synthetic PDF (202), then GET /api/reviews/{id}. Test new account registration, session restoration and sign-out separately from reviewer access. Development and preview do not run daemons. For an isolated worker test build deploy/Dockerfile with --target worker and run it against the same disposable database. Confirm the review reaches a report and check the worker restart path before enabling production.
