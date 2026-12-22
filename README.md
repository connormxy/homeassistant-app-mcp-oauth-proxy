# Dev Branch

# Home Assistant MCP OAuth Proxies

A repository of Home Assistant OS Apps providing OAuth 2.0 / 2.1 bridging, authentication, and protocol adaptation for the Model Context Protocol (MCP).

![Supports aarch64 Architecture][aarch64-shield] ![Supports amd64 Architecture][amd64-shield]

[aarch64-shield]: https://img.shields.io/badge/aarch64-yes-green.svg
[amd64-shield]: https://img.shields.io/badge/amd64-yes-green.svg

**Dev Branch:** [![Open your Home Assistant instance and show the add app repository dialog with a specific repository URL pre-filled.](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fconnormxy%2Fhomeassistant-app-mcp-oauth-proxy%23dev)

---

## Included Apps

### 1. MCP Server OAuth Proxy (`mcp-server-oauth-proxy/`)
* **Direction:** Downstream OAuth 2.1 AI Client → Upstream MCP Backends.
* **Use Case:** Allows strict OAuth 2.0 / 2.1 AI clients (such as Google Spark, Claude, Cursor, ChatGPT) to connect to internal or third-party MCP servers (such as n8n, GitHub, Playwright, or custom HTTP/SSE containers).
* **Key Features:**
  * **OAuth 2.1 & OIDC Discovery:** RFC 8414 (`/.well-known/oauth-authorization-server`), RFC 9728 protected-resource metadata, and OpenID discovery (`/.well-known/openid-configuration`).
  * **Static Bearer Token Injection:** Attaches upstream API keys / Bearer tokens for backends without native OAuth.
  * **Upstream OAuth Auto-Refresh:** Renews third-party OAuth access tokens via background caching and refresh flows.
  * **Persistent SSE Session Bridge:** Bridges stateless HTTP JSON-RPC calls into persistent SSE streams with self-healing reconnect and `initialize` replay.
  * **Multi-Factor Routing:** Routes by Host header / subdomain (`host`), URL path prefix (`path_prefix`), or Client ID.
  * **Health Endpoint:** `GET /health` (fast local check) and `GET /health?deep=true` (upstream reachability probe).

### 2. MCP Client OAuth Proxy (`mcp-client-oauth-proxy/`)
* **Direction:** Local MCP Client → Upstream OAuth-Protected Services.
* **Use Case:** Packages [obot-platform/mcp-oauth-proxy](https://github.com/obot-platform/mcp-oauth-proxy) (Apache License 2.0) so local MCP clients can securely call external OAuth-protected MCP servers.

---

## Repository Structure

```text
homeassistant-app-mcp-oauth-proxy/
├── mcp-server-oauth-proxy/        # FastAPI OAuth 2.1 Server & Protocol Bridge
├── mcp-client-oauth-proxy/        # Obot Platform MCP Client Proxy (Apache 2.0)
├── .github/workflows/             # SHA-pinned multi-arch BuildKit & linter CI
├── renovate.json                  # Automated dependency update PRs (dev branch)
├── repository.yaml                # Home Assistant App Store metadata
└── README.md
```
