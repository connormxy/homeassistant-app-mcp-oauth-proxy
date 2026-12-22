# Dev Branch

# Home Assistant MCP OAuth Proxies

A repository of Home Assistant Apps providing OAuth 2.0 / 2.1 bridging, discovery, and protocol adaptation for the Model Context Protocol (MCP).

![Supports aarch64 Architecture][aarch64-shield] ![Supports amd64 Architecture][amd64-shield]

[aarch64-shield]: https://img.shields.io/badge/aarch64-yes-green.svg
[amd64-shield]: https://img.shields.io/badge/amd64-yes-green.svg

**Dev Branch:** [![Open your Home Assistant instance and show the add app repository dialog with a specific repository URL pre-filled.](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fconnormxy%2Fhomeassistant-app-mcp-oauth-proxy%23dev)

---

## Which App Do I Need?

| App | Direction | Use Case |
| :--- | :--- | :--- |
| **[MCP Server OAuth Proxy](./mcp-server-oauth-proxy/DOCS.md)** (`mcp-server-oauth-proxy/`) | AI Client → Multiple MCP Backends | Front one or more internal/third-party MCP backends (static Bearer, SSE-to-POST bridge, or upstream OAuth refresh) for OAuth-requiring AI clients (Google Spark, Claude, Cursor, ChatGPT). |
| **[MCP Client OAuth Proxy](./mcp-client-oauth-proxy/DOCS.md)** (`mcp-client-oauth-proxy/`) | Local MCP Client → One OAuth MCP Server | Packages [obot-platform/mcp-oauth-proxy](https://github.com/obot-platform/mcp-oauth-proxy) (Apache License 2.0) so local MCP clients can call a single external OAuth-protected MCP server. |

---

## Key Features

### 1. MCP Server OAuth Proxy (`mcp-server-oauth-proxy/`)
* **OAuth 2.0 / Discovery Endpoints:** Serves RFC 8414 (`/.well-known/oauth-authorization-server`), RFC 9728 (`/.well-known/oauth-protected-resource`), OIDC (`/.well-known/openid-configuration`), and `/jwks.json`, plus `/authorize`, `/token`, `/register`, `/revoke`, `/introspect`, `/userinfo`, `/login`, and `/callback`. *(Note: downstream PKCE verification, single-use auth code storage, strict redirect validation, and persistent `/register` are not yet enforced — see `DOCS.md`.)*
* **Static Bearer & Upstream OAuth Auto-Refresh:** Injects static Bearer tokens or refreshes third-party OAuth tokens via cached refresh tokens.
* **Persistent SSE Session Bridge:** Bridges stateless HTTP JSON-RPC calls into persistent SSE streams with reconnect and `initialize` replay.
* **Ordered Request Routing:** Matches `X-Forwarded-Host`/`Host` (`clean_host()`), then longest `path_prefix`, then `client_id`/HMAC Bearer token, then single-server fallback.
* **Health Endpoint:** `GET /health` (local, no upstream calls) and `GET /health?deep=true` (upstream reachability probe).

### 2. MCP Client OAuth Proxy (`mcp-client-oauth-proxy/`)
* Packages `obot-platform/mcp-oauth-proxy:main-32b8278` (Apache License 2.0) with SQLite persistence (`/data/oauth_proxy.db`) and `backup: cold`.

---

## Repository Structure

```text
homeassistant-app-mcp-oauth-proxy/
├── mcp-server-oauth-proxy/        # FastAPI OAuth discovery & protocol bridge
├── mcp-client-oauth-proxy/        # Obot Platform MCP Client Proxy (Apache 2.0)
├── .github/workflows/             # SHA-pinned multi-arch BuildKit & linter CI
├── renovate.json                  # Automated dependency update PRs (dev branch)
├── repository.yaml                # Home Assistant App Store metadata
└── README.md
```
