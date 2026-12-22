# MCP Client OAuth Proxy

This Home Assistant App packages the upstream [obot-platform/mcp-oauth-proxy](https://github.com/obot-platform/mcp-oauth-proxy) project (Apache License 2.0; see [LICENSE](./LICENSE)).

---

## Purpose & Architecture

The **MCP Client OAuth Proxy** is an OAuth 2.1 proxy server sitting between MCP clients (e.g. VS Code, Cursor, Claude Desktop) and an upstream MCP server requiring OAuth token exchange, storing state in `/data/oauth_proxy.db`.

```text
+------------+       +-------------------------+       +-------------------+
| MCP Client | ----> | MCP Client OAuth Proxy  | ----> | Upstream Server   |
| (IDE / UI) |       | (Home Assistant :8098)  |       | (OAuth Provider)  |
+------------+       +-------------------------+       +-------------------+
                                  |
                                  v
                       +-----------------------+
                       | OAuth Provider        |
                       | (accounts.google.com) |
                       +-----------------------+
```

---

## Configuration Options

Configure these in **Settings → Apps → MCP Client OAuth Proxy → Configuration**:

| Option | Required | Description | Example |
| :--- | :---: | :--- | :--- |
| `oauth_client_id` | Yes | OAuth Client ID from provider | `your-client-id-here` |
| `oauth_client_secret` | Yes | OAuth Client Secret from provider | `your-client-secret-here` |
| `oauth_authorize_url` | Yes | Provider Base Auth URL | `https://accounts.google.com` |
| `scopes_supported` | Yes | Comma-separated OAuth scopes | `openid,profile,email` |
| `mcp_server_url` | Yes | Base upstream MCP server URL (no path/query/fragment) | `https://mcp.example.com` |
| `encryption_key` | Yes | Base64 32-byte AES encryption key | Output of `openssl rand -base64 32` |

---

## Generating the Encryption Key

```bash
openssl rand -base64 32
```

---

## Common Provider Base URLs & Redirect URIs

Set the provider **Redirect / Callback URI** to:
`http://<YOUR_HA_HOST>:8098/callback` (or `http://127.0.0.1:8098/callback`)

| Provider | `oauth_authorize_url` | Scope |
| :--- | :--- | :--- |
| **Google** | `https://accounts.google.com` | `openid,profile,email` |
| **GitHub** | `https://github.com/login/oauth/authorize` | `repo,read:user` |
| **Microsoft** | `https://login.microsoftonline.com/common/oauth2/v2.0/authorize` | `User.Read` |

---

## Upstream Documentation

Refer to the [obot-platform/mcp-oauth-proxy repository](https://github.com/obot-platform/mcp-oauth-proxy) for advanced details.
