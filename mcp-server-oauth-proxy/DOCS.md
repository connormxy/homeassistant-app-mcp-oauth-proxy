# MCP Server OAuth Proxy

A lightweight FastAPI proxy for Home Assistant that bridges **OAuth 2.0 / 2.1 AI clients** (such as Google Spark, Claude, Cursor, ChatGPT) to upstream **MCP (Model Context Protocol)** backends.

---

## Purpose & Architecture

* Many OAuth 2.0 / 2.1 AI clients require OAuth discovery and token exchange to connect to MCP servers.
* Internal or custom MCP servers often expect static API keys, raw SSE streaming, or third-party upstream OAuth tokens.

```text
┌─────────────────────────┐          ┌──────────────────────────┐          ┌──────────────────────────┐
│                         │  OAuth   │                          │  Custom  │   Target MCP Servers     │
│     AI MCP Client       │ 2.0/2.1  │   MCP Server OAuth Proxy │ Protocols│ ─ n8n (Static Bearer)    │
│ (Demands OAuth Login)   ├─────────►│  (OAuth 2.1 Gateway)     ├─────────►│ ─ GitHub (SSE Bridge)    │
│                         │          │                          │          │ ─ 3rd-party OAuth        │
│                         │          │                          │          │ ─ Playwright (CDP Bridge)│
└─────────────────────────┘          └──────────────────────────┘          └──────────────────────────┘
```

1. **Downstream (Facing AI Client):**
   * Serves RFC 8414, RFC 9728, and OIDC discovery metadata (`/.well-known/oauth-authorization-server`, `/.well-known/oauth-protected-resource`, `/.well-known/openid-configuration`).
   * Issues `401 Unauthorized` + `WWW-Authenticate` challenges on unauthenticated probes.
   * Handles `/authorize`, `/token`, `/register`, `/revoke`, `/introspect`, and `/userinfo`.
   * Handles browser CORS preflight (`OPTIONS` → `204 No Content`).
   * Exposes `GET /health` and `GET /health?deep=true` for monitoring and Supervisor watchdog checks.

2. **Upstream (Facing Target Backends):**
   * **Static Bearer Token:** Attaches `Authorization: Bearer <bearer_token>`.
   * **Upstream OAuth Auto-Refresh:** Uses `server_refresh_token` + `server_token_url` to refresh third-party access tokens.
   * **Persistent SSE Session Bridge:** Bridges stateless HTTP JSON-RPC calls into persistent SSE streams with reconnect and `initialize` replay.
   * **Keepalive SSE Wrapper:** Emits `: keepalive` comments every 15s without cancelling upstream reads.

---

## Configuration Reference

In Home Assistant, navigate to **Settings → Apps → MCP Server OAuth Proxy → Configuration**.

| Field | Type | Description |
| :--- | :--- | :--- |
| `client_name` | String | Identifier for connecting client (e.g. `"Google Spark"`). |
| `server_name` | String | Name of the upstream MCP service (e.g. `"n8n"`, `"GitHub"`, `"Playwright"`). |
| `server_url` | String | Full HTTP/SSE target URL (e.g. `http://mcp.example.local:5678/mcp-server/http`). |
| `server_scheme` | String | Protocol for modular address (`"http"` or `"https"`). |
| `server_host` | String | Docker container name, LAN IP, or hostname (e.g. `"mcp.example.local"` or `"192.168.1.100"`). |
| `server_port` | Int | Target service port (e.g. `5678`, `8082`, `9876`). |
| `server_path` | String | Target path route (e.g. `"/mcp-server/http"`, `"/sse"`). |
| `bearer_token` | String | Static token required by target server (if not using upstream OAuth refresh). |
| `client_id` | String | Client ID configured in the AI client. |
| `client_secret` | String | Client Secret configured in the AI client. |
| `allowed_redirect_uris` | String | Comma-separated permitted OAuth redirect URIs. |
| `host` | String | Public hostname routing traffic to this server (e.g. `"n8n-oauth.example.com"`). |
| `path_prefix` | String | Optional path prefix for single-domain routing (e.g. `"/n8n"`). |
| `server_authorize_url` | String | (Upstream OAuth) Third-party authorize URL. |
| `server_token_url` | String | (Upstream OAuth) Third-party token exchange URL. |
| `server_client_id` | String | (Upstream OAuth) Client ID registered with the third-party provider. |
| `server_client_secret` | String | (Upstream OAuth) Client Secret registered with the third-party provider. |
| `server_refresh_token` | String | (Upstream OAuth) Initial refresh token used to renew access tokens. |

---

## Common Setup Examples

### 1. n8n Instance-Level MCP Server
```yaml
servers:
  - client_name: "AI Client"
    server_name: "n8n"
    server_url: "http://mcp.example.local:5678/mcp-server/http"
    bearer_token: "your-upstream-token-here"
    client_id: "client-n8n"
    client_secret: "secret-n8n"
    allowed_redirect_uris: "https://oauth-redirect.googleusercontent.com"
    host: "n8n-oauth.example.com"
```

### 2. HTTP/SSE Backend (Static Bearer)
```yaml
servers:
  - client_name: "AI Client"
    server_name: "GitHub"
    server_url: "http://192.168.1.50:8082/sse"
    bearer_token: "your-upstream-token-here"
    client_id: "client-github"
    client_secret: "secret-github"
    allowed_redirect_uris: "https://oauth-redirect.googleusercontent.com"
    host: "github-oauth.example.com"
```

### 3. Upstream OAuth Auto-Refresh
```yaml
servers:
  - client_name: "AI Client"
    server_name: "External OAuth"
    server_url: "https://api.example.com/mcp"
    client_id: "client-external"
    client_secret: "secret-external"
    allowed_redirect_uris: "https://oauth-redirect.googleusercontent.com"
    host: "external-oauth.example.com"
    server_authorize_url: "https://api.example.com/oauth/authorize"
    server_token_url: "https://api.example.com/oauth/token"
    server_client_id: "YOUR_UPSTREAM_CLIENT_ID"
    server_client_secret: "YOUR_UPSTREAM_CLIENT_SECRET"
    server_refresh_token: "YOUR_UPSTREAM_REFRESH_TOKEN"
```
