# Before hosting

The Compose setup is meant for one machine: the API is only published on localhost. Do these before making it public. They come from the security review on 2027-01-01. TLS and backups are also needed ([ADR-0011](adr/0011-docker-and-ci.md)).

| To do | Where | Why |
|---|---|---|
| Limit requests: `--limit-concurrency` for uvicorn, and a limit per client in the reverse proxy | `Dockerfile`, proxy | Each request opens its own database connection, and `/connections` runs up to three heavy queries. The 5 s timeout limits each query, not the number of requests |
| Require a database password: `${POSTGRES_PASSWORD:?set it in .env}` in both places | `docker-compose.yml` | The default is `postgres` |
| Give the API its own database role with only `SELECT` | `docker-compose.yml`, `db/` | It connects as the superuser `postgres`, and read-only is only a session setting |
| Turn off `/docs` or host its files, and send `Content-Security-Policy` and `X-Content-Type-Options` headers | `src/api/main.py` or proxy | `/docs` loads scripts from a CDN without integrity checks. The page needs map tiles from `cache.kartverket.no` |
| Pin GitHub Actions to commit SHAs and Docker images to digests | `.github/workflows/ci.yml`, `Dockerfile`, `docker-compose.yml` | Tags can be moved to other code |

Changes to the API or the database setup need an ADR first.
