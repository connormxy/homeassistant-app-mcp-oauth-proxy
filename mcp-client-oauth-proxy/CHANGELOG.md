# Changelog

## 1.1.0

* Unified version baseline above legacy `1.0.1-dev.*` (`main`) and `0.1.0-dev.*` (`dev`) releases.
* Migrated Dockerfile to multi-arch `ghcr.io/home-assistant/base:3.24` (pinned upstream `obot-platform/mcp-oauth-proxy:main-32b8278`).
* Updated `run.sh` to `#!/command/with-contenv bashio` with LF line endings, added Supervisor `watchdog:`, and added `network:` descriptions in `translations/en.yaml`.
* Sanitized documentation examples and modernized CI workflows (SHA-pinned BuildKit builder + addon linter + Renovate).
