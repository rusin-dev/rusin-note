# Vercel (Serverless, Recommended)

> Prerequisites (SECRET_KEY, env vars, proxy/cookie defaults) live in the [Deployment Overview](index-en.md).

The repository ships with Vercel configuration (`vercel.json` + `api/index.py`):

[Vercel Demo](https://rusin-note.vercel.app)

[![Deploy to Vercel](https://vercel.com/button)](https://vercel.com/new/clone?repository-url=https%3A%2F%2Fgithub.com%2Frusin-dev%2Frusin-note&&env=RUSIN_SECRET_KEY)

1. Import this repository on [Vercel](https://vercel.com) (the Python runtime is auto-detected).
2. Pick a storage backend:
   - **Neon (PostgreSQL)**: install [Neon](https://vercel.com/marketplace/neon) from the Vercel Storage / Marketplace — Vercel injects `DATABASE_URL` automatically (Vercel KV has been sunset; Neon is the recommended persistent option).
   - **Upstash Redis**: install Upstash Redis from the Vercel Marketplace and set `KV_REST_API_URL` / `KV_REST_API_TOKEN` manually. Upstash wins if both are set.
3. Add `RUSIN_SECRET_KEY` (a long random string used for session/CSRF signing). This is strongly recommended; a persistent backend can generate and retain one automatically, while the `memory` backend cannot preserve it across cold starts.
4. Deploy. Notes, media, users, sessions, shares, feeds, comments, and organization data use Neon/Upstash, are shared across instances, and survive cold starts.

> Attaching Neon injects `DATABASE_URL`, and the app switches to the `postgres` backend automatically (shared across instances, survives cold starts). See [Storage Backends](storage-backends-en.md).

## Optional: third-party login (CP OAuth)

Do not commit secrets into `config.json`; inject them under `Settings → Environment Variables` (enable for Production and Preview, then `Redeploy`):

| Variable | Value |
|---|---|
| `RUSIN_SITE_URL` | `https://note.rusin7.com` (OAuth callbacks are built from it and must match the registered redirect URI) |
| `RUSIN_OAUTH_ENABLED` | `1` (master switch for third-party login) |
| `RUSIN_OAUTH_CPOAUTH_CLIENT_ID` | Client ID from the cpoauth console |
| `RUSIN_OAUTH_CPOAUTH_CLIENT_SECRET` | Client secret from the cpoauth console |

The redirect URI registered at cpoauth is fixed to `https://note.rusin7.com/auth/cpoauth/v1/callback` (the path is hard-coded; changing the domain means updating both sides). The `oauth_cpoauth` feature flag defaults to on — if the flags were saved wholesale from the admin panel, make sure it is enabled.

Checks: the login page shows "Sign in with CP OAuth"; authorizing creates an account and returns to the home page; signed-in users can link/unlink under Settings → Third-party accounts.

Common failures: `invalid_client` means wrong credentials; `invalid_redirect_uri` means `RUSIN_SITE_URL` does not match the registered URI; a missing button means one of master switch / feature flag / credentials is off.

Optional: set `REDIS_URL` (a Redis connection string, e.g. Upstash or self-hosted Redis) so page caching switches to shared Redis and rate-limit counters are shared across instances. Without it, the cache first tries `cache.redis_url` (the repository default is `redis://localhost:6379/0`, usually unreachable on serverless platforms), falls back to the in-process SimpleCache when unreachable, and rate limiting counts per instance.

> Note: `config.json` defaults to `trust_proxy_headers: true` and `secure_cookies: true` for serverless platforms. Change them back for local/VPS use if needed. Real client IP and `trusted_proxies` are covered in [IP Rate Limiting and XFF Forgery Protection](ip-and-proxy-en.md).
