# Changelog

## 1.1.0

*Status: Unreleased dev baseline (currently `1.1.0-dev0`).*

* Unified version baseline above legacy `1.0.1-dev.*` (`main`) and `0.1.0-dev.*` (`dev`).
* Migrated Dockerfile to multi-arch `ghcr.io/home-assistant/base:3.24` (wrapping `ghcr.io/obot-platform/mcp-oauth-proxy:main-32b8278`), declared `ARG BUILD_FROM` before first `FROM`, copied Apache 2.0 `LICENSE` into the image, and added native Docker `HEALTHCHECK` (`GET /health`). Verified via local HAOS build.
* Set `backup: cold` (safe SQLite backups for `/data/oauth_proxy.db`), lowered default `log_level` from `debug` to `info`, and removed default `startup`/`boot` keys for `frenck/action-app-linter` compatibility.
* Updated `run.sh` to `#!/command/with-contenv bashio` with LF line endings, added `network:` descriptions in `translations/en.yaml`, sanitized docs, and updated CI workflows (SHA-pinned BuildKit builder, `frenck/action-app-linter`, and Renovate).
