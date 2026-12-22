# MCP Server OAuth Proxy

A FastAPI proxy for Home Assistant (default container port `8090`, host port mapping disabled by default for Docker bridge access) that bridges **OAuth 2.0 / 2.1 AI clients** (such as Google Spark, Claude, Cursor, ChatGPT) to upstream **MCP (Model Context Protocol)** backends.

> **Security Status Note:** Downstream OAuth endpoints currently serve OAuth discovery and token exchange compatibility, but **do not yet enforce** single-use auth codes, PKCE `code_challenge` verification, strict `redirect_uri` matching, or persisted Dynamic Client Registration (`/register`). Run behind a trusted reverse proxy/tunnel and review configuration carefully before exposing publicly.

---

## Architecture

1. **Downstream (AI Client → Proxy):**
   * Discovery: `/.well-known/oauth-authorization-server`, `/.well-known/oauth-protected-resource{,/*}`, `/.well-known/openid-configuration`, `/.well-known/jwks.json`, `/jwks.json`.
   * OAuth endpoints (plus `/oauth/*` aliases): `/authorize`, `/token`, `/register` (ephemeral placeholder, not persisted), `/revoke`, `/introspect`, `/userinfo`.
   * Upstream interactive linking: `/login` (`/link`) and `/callback`.
   * Challenges unauthenticated requests with `401 Unauthorized` + `WWW-Authenticate` + RFC `Link` headers.
   * `OPTIONS` → `204 No Content` with CORS headers.
   * Health: `GET /health` (local, no upstream calls) and `GET /health?deep=true` (probes upstreams).

2. **Upstream (Proxy → Backends):**
   * **Static Bearer Token:** Attaches `Authorization: Bearer <bearer_token>`.
   * **Upstream OAuth Auto-Refresh:** Uses `server_refresh_token`, `server_token_url`, `server_client_id`, and `server_client_secret` to renew third-party access tokens.
   * **Persistent SSE-to-POST Bridge:** Bridges stateless HTTP JSON-RPC `POST` calls into persistent SSE streams (for `/sse` backends returning `405` on `POST`), replaying `initialize` on reconnect.
   * **Keepalive SSE Wrapper:** Emits `: keepalive` comments every `15s` via a decoupled queue to prevent reverse-proxy idle timeouts without cancelling upstream reads.

3. **Routing Precedence:** `X-Forwarded-Host` / `Host` (normalized with `clean_host()`, stripping scheme/port/path) → longest `path_prefix` → `client_id` / HMAC Bearer token → single-server fallback.

---

## Configuration Reference (`servers:` List)

Navigate to **Settings → Apps → MCP Server OAuth Proxy → Configuration**. All fields below live inside entries of the `servers:` list:

| Field | Type | Required | Description |
| :--- | :--- | :---: | :--- |
| `client_id` | String | Yes | Client ID configured in the AI client. |
| `client_secret` | String | Yes | Client Secret configured in the AI client. |
| `client_name` | String | No | Display label for the connecting client (e.g. `"Google Spark"`). |
| `server_name` | String | No | Display label for the upstream MCP service (e.g. `"n8n"`, `"Playwright"`). |
| `server_url` | String | No | Full HTTP/SSE target URL (overridden by modular fields when `server_host` is set). |
| `server_scheme` | String | No | Protocol for modular address (`"http"` or `"https"`, defaults to `"http"`). |
| `server_host` | String | No | Docker DNS name, LAN IP, or hostname (e.g. `"mcp.example.local"` or `"192.168.1.100"`). |
| `server_port` | Int | No | Target service port (e.g. `5678`, `8082`, `9876`). |
| `server_path` | String | No | Target path route (e.g. `"/mcp-server/http"`, `"/sse"`). |
| `bearer_token` | String | No | Static Bearer token required by target server (if not using upstream OAuth refresh). |
| `allowed_redirect_uris` | String | No | Comma-separated permitted OAuth redirect URIs. |
| `host` | String | No | Public hostname routing traffic to this server (e.g. `"n8n-oauth.example.com"`). |
| `path_prefix` | String | No | Optional URL path prefix stripped when forwarding on single-domain deployments (e.g. `"/n8n"`). |
| `server_authorize_url` | String | No | (Upstream OAuth) Third-party authorize URL. |
| `server_token_url` | String | No | (Upstream OAuth) Third-party token exchange URL. |
| `server_client_id` | String | No | (Upstream OAuth) Client ID registered with the third-party provider. |
| `server_client_secret` | String | No | (Upstream OAuth) Client Secret registered with the third-party provider. |
| `server_refresh_token` | String | No | (Upstream OAuth) Initial refresh token used to renew access tokens. |

---

## Setup Examples

### 1. Static Bearer (`server_url`)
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

### 2. Modular Address + `path_prefix`
```yaml
servers:
  - client_name: "AI Client"
    server_name: "Internal MCP"
    server_scheme: "http"
    server_host: "192.168.1.50"
    server_port: 8082
    server_path: "/sse"
    bearer_token: "your-upstream-token-here"
    client_id: "client-internal"
    client_secret: "secret-internal"
    allowed_redirect_uris: "https://oauth-redirect.googleusercontent.com"
    path_prefix: "/internal"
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
