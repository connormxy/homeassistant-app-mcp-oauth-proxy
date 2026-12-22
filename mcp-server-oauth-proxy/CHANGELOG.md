# Changelog

## 1.1.0

*Status: Unreleased dev baseline (currently `1.1.0-dev0`).*

* Unified version baseline above legacy `1.0.1-dev.*` (`main`) and `0.1.0-dev.*` (`dev`). **Breaking change for legacy `1.0.1-dev.*` installs:** migrate flat options (`upstream_url`, `n8n_token`, `client_id`, `client_secret`, `allowed_redirect_uris`) into the `servers:` list format.
* Pooled `httpx` lifespan client, self-healing SSE session recovery with `initialize` replay, non-cancelling `asyncio.Queue` 15s SSE keepalives, uvicorn `--timeout-keep-alive 75`, and `GET /health` (`?deep=true`). *(Note: downstream OAuth 2.1 hardening — single-use auth codes, PKCE verification, strict redirect URI matching, persisted `/register` — is tracked for a future release.)*
* Migrated Dockerfile to multi-arch `ghcr.io/home-assistant/base-python:3.14-alpine3.24` with native Docker `HEALTHCHECK` (`GET /health`). Verified via local HAOS build.
* Updated `run.sh` to `#!/command/with-contenv bashio` with LF line endings, added `network:` descriptions in `translations/en.yaml`, disabled default host port exposure (`8090/tcp: null`), and removed default `startup`/`boot` keys for `frenck/action-app-linter` compatibility.
* Sanitized docs/manifests and updated CI workflows (SHA-pinned BuildKit builder, `frenck/action-app-linter`, and Renovate).
