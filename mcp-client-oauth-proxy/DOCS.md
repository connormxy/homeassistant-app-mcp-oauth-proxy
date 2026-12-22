# MCP Client OAuth Proxy

This Home Assistant App packages upstream [obot-platform/mcp-oauth-proxy](https://github.com/obot-platform/mcp-oauth-proxy) (`main-32b8278`, Apache License 2.0; see [LICENSE](./LICENSE)).

---

## Purpose & Architecture

The **MCP Client OAuth Proxy** sits between local MCP clients (VS Code, Cursor, Claude Desktop) and a single upstream OAuth-protected MCP server. It handles authorization flows and stores state in `/data/oauth_proxy.db` (configured with `backup: cold` for clean SQLite backups).

* Container port: **`8090`** (mapped to host **`8098`** by default).
* Health endpoint: `GET /health` returns HTTP `200`; `GET /.well-known/oauth-authorization-server` returns HTTP `200`; unauthenticated `GET /` returns HTTP `401`.

```text
+------------+       +-------------------------+       +-------------------+
| MCP Client | ----> | MCP Client OAuth Proxy  | ----> | Upstream Server   |
| (IDE / UI) |       | (:8098 host -> :8090)   |       | (OAuth Provider)  |
+------------+       +-------------------------+       +-------------------+
```

---

## Configuration Options

Configure in **Settings → Apps → MCP Client OAuth Proxy → Configuration**:

| Option | Required | Default | Description | Example |
| :--- | :---: | :--- | :--- | :--- |
| `log_level` | No | `"info"` | Verbosity (`trace`, `debug`, `info`, `notice`, `warning`, `error`, `fatal`). Only `debug`/`trace` enable verbose binary logging. | `"info"` |
| `oauth_client_id` | Yes | — | OAuth Client ID from provider | `your-client-id-here` |
| `oauth_client_secret` | Yes | — | OAuth Client Secret from provider | `your-client-secret-here` |
| `oauth_authorize_url` | Yes | — | Provider authorization base URL or endpoint (depends on upstream provider discovery) | `https://accounts.google.com` |
| `scopes_supported` | Yes | — | Comma-separated OAuth scopes | `openid,profile,email` |
| `mcp_server_url` | Yes | — | Upstream MCP base URL (must **not** contain path, query, or fragment) | `https://mcp.example.com` |
| `encryption_key` | Yes | — | Base64 32-byte AES key (changing this invalidates `/data/oauth_proxy.db` tokens) | Output of `openssl rand -base64 32` |

---

## Redirect / Callback URI Notes

Set the provider's **Redirect / Callback URI** to match your public HTTPS URL (e.g., `https://proxy.example.com/callback`). Most OAuth providers reject plain `http://` redirects except `http://127.0.0.1:<port>/callback` on the same machine. Match `<port>` if you change the `8090/tcp` host mapping.

| Provider | `oauth_authorize_url` | `scopes_supported` |
| :--- | :--- | :--- |
| **Google** | `https://accounts.google.com` | `openid,profile,email` |
| **GitHub** | `https://github.com/login/oauth/authorize` | `repo,read:user` |
| **Microsoft** | `https://login.microsoftonline.com/common/oauth2/v2.0/authorize` | `User.Read` |

---

## Upstream Documentation

Refer to [obot-platform/mcp-oauth-proxy](https://github.com/obot-platform/mcp-oauth-proxy) for upstream flags, provider compatibility, and configuration details.
