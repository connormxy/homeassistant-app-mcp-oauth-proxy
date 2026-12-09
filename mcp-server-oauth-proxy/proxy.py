import os
import json
import logging
import time
import asyncio
import hmac
import hashlib
import base64
from contextlib import asynccontextmanager, suppress
from urllib.parse import urlparse, unquote
import uuid
from fastapi import FastAPI, Request, Response, HTTPException, status
from fastapi.responses import StreamingResponse, JSONResponse, HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
import httpx

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("mcp_oauth_proxy")

TOKEN_FILE = os.getenv("TOKEN_FILE", "/data/tokens.json")
OPTIONS_FILE = os.getenv("OPTIONS_FILE", "/data/options.json")
SSE_KEEPALIVE_SECONDS = 15.0
START_TIME = time.time()

CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS, HEAD, PUT, DELETE",
    "Access-Control-Allow-Headers": "*",
    "Access-Control-Expose-Headers": "*",
}


def load_token_cache() -> dict:
    if os.path.exists(TOKEN_FILE):
        try:
            with open(TOKEN_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.error(f"Error reading {TOKEN_FILE}: {e}")
    return {}


def save_token_cache():
    tmp_path = f"{TOKEN_FILE}.tmp"
    try:
        parent = os.path.dirname(TOKEN_FILE)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(TOKEN_CACHE, f, indent=2)
        os.replace(tmp_path, TOKEN_FILE)
    except Exception as e:
        logger.error(f"Error saving {TOKEN_FILE}: {e}")


TOKEN_CACHE = load_token_cache()
UPSTREAM_SESSIONS: dict[str, dict] = {}
SESSION_LOCKS: dict[str, asyncio.Lock] = {}
TOKEN_REFRESH_LOCKS: dict[str, asyncio.Lock] = {}
LAST_INIT_PAYLOADS: dict[str, bytes] = {}
SSE_BRIDGE_KEYS: set[str] = set()
HTTP_CLIENT: httpx.AsyncClient | None = None
_CONFIG_CACHE: dict = {"path": None, "mtime": None, "data": {}}


def get_http_client() -> tuple[httpx.AsyncClient, bool]:
    """Returns the shared pooled AsyncClient, or an ephemeral client if lifespan hasn't run."""
    if HTTP_CLIENT is not None:
        return HTTP_CLIENT, False
    client = httpx.AsyncClient(
        follow_redirects=True,
        limits=httpx.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=30.0),
        timeout=httpx.Timeout(connect=5.0, read=60.0, write=15.0, pool=5.0),
    )
    return client, True


def load_config() -> dict:
    if not os.path.exists(OPTIONS_FILE):
        _CONFIG_CACHE["path"] = OPTIONS_FILE
        _CONFIG_CACHE["mtime"] = None
        _CONFIG_CACHE["data"] = {}
        return {}
    try:
        mtime = os.path.getmtime(OPTIONS_FILE)
        if _CONFIG_CACHE["path"] == OPTIONS_FILE and _CONFIG_CACHE["mtime"] == mtime:
            return _CONFIG_CACHE["data"]
        with open(OPTIONS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        _CONFIG_CACHE["path"] = OPTIONS_FILE
        _CONFIG_CACHE["mtime"] = mtime
        _CONFIG_CACHE["data"] = data
        return data
    except Exception as e:
        logger.error(f"Error reading {OPTIONS_FILE}: {e}")
        return _CONFIG_CACHE.get("data") or {}


def build_effective_server_url(server: dict) -> str:
    """
    Constructs the target server URL either from modular fields
    (server_scheme, server_host, server_port, server_path) or from server_url.
    Guarantees clean formatting and slash normalization.
    """
    if not server:
        return ""

    server_host = (server.get("server_host") or "").strip()
    if server_host:
        scheme = (server.get("server_scheme") or "http").strip().lower()
        if "://" in scheme:
            scheme = scheme.split("://", 1)[0]

        if "://" in server_host:
            extracted_scheme, server_host = server_host.split("://", 1)
            if not server.get("server_scheme"):
                scheme = extracted_scheme.lower()

        port = server.get("server_port")
        if "/" in server_host:
            server_host = server_host.split("/", 1)[0]
        if ":" in server_host:
            host_part, port_part = server_host.split(":", 1)
            server_host = host_part
            if not port:
                try:
                    port = int(port_part)
                except ValueError:
                    pass

        path = (server.get("server_path") or "").strip()
        if path and not path.startswith("/"):
            path = "/" + path
        path = path.rstrip("/")

        port_str = f":{port}" if port else ""
        return f"{scheme}://{server_host}{port_str}{path}"

    return (server.get("server_url") or "").strip()


def get_server_display_name(server: dict) -> str:
    """Returns a clean, human-readable label for logging and identification (e.g. 'Google Spark > n8n')."""
    if not server:
        return "Unknown"
    c_name = (server.get("client_name") or "").strip()
    s_name = (server.get("server_name") or "").strip()
    if c_name and s_name:
        return f"{c_name} > {s_name}"
    if s_name:
        return s_name
    if c_name:
        return c_name
    if server.get("client_id"):
        return server["client_id"].strip()
    return server.get("host") or build_effective_server_url(server) or "Server"


def clean_host(raw_host: str) -> str:
    """Strips scheme, port numbers, and slashes from a hostname for robust comparison."""
    if not raw_host:
        return ""
    host = raw_host.strip().lower()
    if "://" in host:
        host = host.split("://", 1)[1]
    if "/" in host:
        host = host.split("/", 1)[0]
    if ":" in host:
        host = host.split(":", 1)[0]
    return host


def derive_downstream_token(server: dict, purpose: str = "access") -> str:
    """Derives a deterministic HMAC-SHA256 downstream token from (client_secret, client_id)."""
    cid = (server.get("client_id") or "").strip()
    csec = (server.get("client_secret") or "").strip()
    if cid and csec:
        digest = hmac.new(csec.encode("utf-8"), f"{purpose}:{cid}".encode("utf-8"), hashlib.sha256).hexdigest()
        return f"mcp_{purpose[:3]}_{digest}"
    return cid


def is_valid_downstream_token(presented: str, server: dict) -> bool:
    """Validates a presented Bearer token against HMAC token or exact legacy client_id."""
    server_cid = (server.get("client_id") or "").strip()
    if not server_cid:
        return True
    if not presented:
        return False
    if hmac.compare_digest(presented, server_cid):
        return True
    if (server.get("client_secret") or "").strip():
        return hmac.compare_digest(presented, derive_downstream_token(server, "access"))
    return False


def has_upstream_oauth_config(server: dict) -> bool:
    return bool(
        server.get("server_refresh_token")
        and server.get("server_token_url")
        and server.get("server_client_id")
        and server.get("server_client_secret")
    )


def get_server_for_request(request: Request, client_id: str = None, path: str = None) -> tuple[dict | None, str]:
    """
    Multi-factor server resolver:
    1. Host header match (e.g. host: 'n8n-oauth.connormoseley.com')
    2. Path prefix match (e.g. path_prefix: '/n8n')
    3. Client ID / Bearer token match
    4. Fallback to single server if only 1 configured
    Returns: (server_config, matched_path_prefix)
    """
    cfg = load_config()
    servers = cfg.get("servers", [])
    if not servers:
        return None, ""

    raw_incoming_host = request.headers.get("x-forwarded-host") or request.headers.get("host", "")
    incoming_host = clean_host(raw_incoming_host)
    if incoming_host:
        for s in servers:
            configured_host = clean_host(s.get("host", ""))
            if configured_host and configured_host == incoming_host:
                logger.info(f"[{get_server_display_name(s)}] Resolved server via Host '{incoming_host}' -> {build_effective_server_url(s)}")
                return s, ""

    if path:
        req_path = "/" + path.strip("/")
        prefix_servers = [s for s in servers if s.get("path_prefix", "").strip()]
        prefix_servers.sort(key=lambda s: len(s.get("path_prefix", "").strip()), reverse=True)
        for s in prefix_servers:
            pfx = "/" + s.get("path_prefix", "").strip("/").lower()
            if req_path.lower() == pfx or req_path.lower().startswith(pfx + "/"):
                logger.info(f"[{get_server_display_name(s)}] Resolved server via Path Prefix '{pfx}' -> {build_effective_server_url(s)}")
                return s, pfx

    if client_id:
        for s in servers:
            s_cid = (s.get("client_id") or "").strip()
            if s_cid and (s_cid == client_id or is_valid_downstream_token(client_id, s)):
                logger.info(f"[{get_server_display_name(s)}] Resolved server via Client ID -> {build_effective_server_url(s)}")
                return s, ""

    if len(servers) == 1:
        logger.info(f"[{get_server_display_name(servers[0])}] Single server fallback -> {build_effective_server_url(servers[0])}")
        return servers[0], ""

    return None, ""


def get_server_by_client_id(client_id: str) -> dict | None:
    cfg = load_config()
    for s in cfg.get("servers", []):
        if s.get("client_id") == client_id:
            return s
    return None


def build_unauthorized_response(request: Request, display_name: str = "Proxy") -> Response:
    proto = request.headers.get("x-forwarded-proto", "https")
    raw_host = request.headers.get("x-forwarded-host") or request.headers.get("host", "")
    base = f"{proto}://{raw_host}".rstrip("/") if raw_host else str(request.base_url).rstrip("/")
    auth_uri = f"{base}/authorize"
    token_uri = f"{base}/token"
    logger.info(f"[{display_name}] Unauthenticated {request.method} {request.url.path}. Responding with 401 WWW-Authenticate.")
    return Response(
        status_code=status.HTTP_401_UNAUTHORIZED,
        content=json.dumps({"error": "unauthorized", "message": "Authentication required"}),
        media_type="application/json",
        headers={
            **CORS_HEADERS,
            "WWW-Authenticate": (
                f'Bearer realm="{base}", authorization_uri="{auth_uri}", '
                f'token_uri="{token_uri}", as_uri="{base}", '
                f'error="invalid_token", error_description="Authentication required"'
            ),
            "Link": (
                f'<{base}/.well-known/oauth-protected-resource>; rel="oauth-protected-resource", '
                f'<{base}/.well-known/oauth-authorization-server>; rel="oauth-authorization-server"'
            ),
        },
    )


async def get_or_refresh_upstream_token(server: dict, force_refresh: bool = False) -> str | None:
    """Returns a valid upstream bearer token, automatically refreshing under lock if OAuth refresh is configured."""
    client_id = (server.get("client_id") or "default").strip()
    bearer_token = server.get("bearer_token", "")
    refresh_token = server.get("server_refresh_token", "")
    token_url = server.get("server_token_url", "")
    up_client_id = server.get("server_client_id", "")
    up_client_secret = server.get("server_client_secret", "")
    display_name = get_server_display_name(server)

    if not (refresh_token and token_url and up_client_id and up_client_secret):
        return bearer_token

    lock = TOKEN_REFRESH_LOCKS.setdefault(client_id, asyncio.Lock())
    async with lock:
        cached = TOKEN_CACHE.get(client_id, {})
        current_token = cached.get("access_token")
        expires_at = float(cached.get("expires_at", 0) or 0)
        cur_refresh = cached.get("refresh_token") or refresh_token

        if current_token and time.time() < (expires_at - 60) and not force_refresh:
            return current_token

        logger.info(f"[{display_name}] Refreshing server OAuth token at {token_url}...")
        c, ephemeral = get_http_client()
        try:
            body = {
                "grant_type": "refresh_token",
                "refresh_token": cur_refresh,
                "client_id": up_client_id,
                "client_secret": up_client_secret,
            }
            res = await c.post(
                token_url,
                data=body,
                timeout=httpx.Timeout(connect=5.0, read=15.0, write=10.0, pool=5.0),
            )
            if res.status_code == 200:
                data = res.json()
                new_access = data.get("access_token")
                expires_in = float(data.get("expires_in", 3600))
                new_refresh = data.get("refresh_token", cur_refresh)
                TOKEN_CACHE[client_id] = {
                    "access_token": new_access,
                    "expires_at": time.time() + expires_in,
                    "refresh_token": new_refresh,
                }
                save_token_cache()
                logger.info(f"[{display_name}] Successfully refreshed server OAuth token (valid for {expires_in}s)")
                return new_access

            logger.error(f"[{display_name}] Failed to refresh server OAuth token: {res.status_code} - {res.text}")
            if current_token and time.time() < expires_at and not force_refresh:
                return current_token
            return None
        except Exception as e:
            logger.error(f"[{display_name}] Exception during server OAuth token refresh: {e}")
            if current_token and time.time() < expires_at and not force_refresh:
                return current_token
            return None
        finally:
            if ephemeral:
                await c.aclose()


async def close_sse_session(session_key: str, session: dict | None, reason: str = "Session closed"):
    """Cleans up an upstream SSE session and fails any pending callers immediately."""
    if not session:
        return
    if UPSTREAM_SESSIONS.get(session_key) is session:
        UPSTREAM_SESSIONS.pop(session_key, None)

    pending = session.get("pending_requests") or {}
    for fut in list(pending.values()):
        if fut and not fut.done():
            fut.set_exception(ConnectionResetError(reason))
    pending.clear()

    reader_task = session.get("reader_task")
    current_task = asyncio.current_task()
    if reader_task and not reader_task.done() and reader_task is not current_task:
        reader_task.cancel()
        with suppress(asyncio.CancelledError, Exception):
            await reader_task

    sse_resp = session.get("sse_resp")
    if sse_resp:
        with suppress(Exception):
            await sse_resp.aclose()

    sse_client = session.get("sse_client")
    if sse_client:
        with suppress(Exception):
            await sse_client.aclose()


async def open_sse_session(session_key: str, target_url: str, headers: dict, display_name: str) -> tuple[dict | None, bool]:
    """Opens or returns a healthy persistent upstream SSE session under a per-key lock."""
    lock = SESSION_LOCKS.setdefault(session_key, asyncio.Lock())
    async with lock:
        existing = UPSTREAM_SESSIONS.get(session_key)
        if existing:
            sse_resp = existing.get("sse_resp")
            reader_task = existing.get("reader_task")
            if sse_resp and not sse_resp.is_closed and reader_task and not reader_task.done():
                return existing, False
            await close_sse_session(session_key, existing, reason="Replacing stale upstream SSE session")

        logger.info(f"[{display_name}] Opening new persistent upstream SSE session for {session_key}...")
        sse_headers = dict(headers)
        sse_headers.pop("content-length", None)
        sse_headers.pop("content-type", None)
        sse_headers["accept"] = "text/event-stream"

        sse_client = httpx.AsyncClient(
            follow_redirects=True,
            timeout=httpx.Timeout(connect=5.0, read=None, write=15.0, pool=5.0),
        )
        sse_resp = None
        try:
            sse_req = sse_client.build_request("GET", target_url, headers=sse_headers)
            sse_resp = await sse_client.send(sse_req, stream=True)
            if sse_resp.status_code >= 400:
                logger.error(f"[{display_name}] Upstream SSE open failed with status {sse_resp.status_code}")
                await sse_resp.aclose()
                await sse_client.aclose()
                return None, False

            parsed_base = f"{urlparse(target_url).scheme}://{urlparse(target_url).netloc}"
            sse_line_iter = sse_resp.aiter_lines()
            messages_endpoint = None

            async def _discover_endpoint():
                async for line in sse_line_iter:
                    if line.startswith("data:"):
                        raw_data = line[5:].strip()
                        if "/messages" in raw_data or "session_id" in raw_data:
                            return raw_data
                return None

            try:
                messages_endpoint = await asyncio.wait_for(_discover_endpoint(), timeout=10.0)
            except asyncio.TimeoutError:
                logger.error(f"[{display_name}] Timed out discovering SSE messages endpoint after 10s")
            except Exception as e:
                logger.error(f"[{display_name}] Error discovering SSE messages endpoint: {e}")

            if not messages_endpoint:
                await sse_resp.aclose()
                await sse_client.aclose()
                return None, False

            post_url = parsed_base + messages_endpoint if messages_endpoint.startswith("/") else messages_endpoint
            session = {
                "post_url": post_url,
                "sse_resp": sse_resp,
                "sse_client": sse_client,
                "parsed_base": parsed_base,
                "pending_requests": {},
                "line_iter": sse_line_iter,
            }

            async def background_sse_reader(sess: dict, dname: str, key: str):
                try:
                    async for sline in sess["line_iter"]:
                        if sline.startswith("data:"):
                            dstr = sline[5:].strip()
                            if dstr:
                                try:
                                    parsed_msg = json.loads(dstr)
                                    if isinstance(parsed_msg, dict) and "id" in parsed_msg and parsed_msg["id"] is not None:
                                        rid = str(parsed_msg["id"])
                                        fut = sess["pending_requests"].pop(rid, None)
                                        if fut and not fut.done():
                                            fut.set_result(dstr)
                                except Exception:
                                    if sess["pending_requests"]:
                                        _, first_fut = sess["pending_requests"].popitem()
                                        if not first_fut.done():
                                            first_fut.set_result(dstr)
                except asyncio.CancelledError:
                    pass
                except Exception as reader_err:
                    logger.error(f"[{dname}] SSE background reader error: {reader_err}")
                finally:
                    if UPSTREAM_SESSIONS.get(key) is sess:
                        UPSTREAM_SESSIONS.pop(key, None)
                    for pending_fut in list(sess["pending_requests"].values()):
                        if pending_fut and not pending_fut.done():
                            pending_fut.set_exception(ConnectionResetError("Upstream SSE stream ended"))
                    sess["pending_requests"].clear()

            session["reader_task"] = asyncio.create_task(background_sse_reader(session, display_name, session_key))
            UPSTREAM_SESSIONS[session_key] = session
            return session, True
        except Exception as e:
            logger.error(f"[{display_name}] Failed opening upstream SSE session: {e}")
            if sse_resp:
                with suppress(Exception):
                    await sse_resp.aclose()
            with suppress(Exception):
                await sse_client.aclose()
            return None, False


async def replay_initialize_on_session(session: dict, headers: dict, init_body: bytes, display_name: str):
    """Best-effort replay of cached initialize + notifications/initialized on a newly opened SSE session."""
    try:
        parsed_init = json.loads(init_body.decode("utf-8"))
    except Exception:
        return
    init_id = parsed_init.get("id") if isinstance(parsed_init, dict) else None
    post_headers = dict(headers)
    post_headers["content-type"] = "application/json"
    post_headers.pop("content-length", None)

    c, ephemeral = get_http_client()
    try:
        fut = None
        if init_id is not None:
            fut = asyncio.get_running_loop().create_future()
            session["pending_requests"][str(init_id)] = fut

        res = await c.post(
            session["post_url"],
            headers=post_headers,
            content=init_body,
            timeout=httpx.Timeout(connect=5.0, read=10.0, write=10.0, pool=5.0),
        )
        if res.status_code >= 400:
            if init_id is not None:
                session["pending_requests"].pop(str(init_id), None)
            logger.warning(f"[{display_name}] Replay initialize returned HTTP {res.status_code}")
            return
        if fut is not None:
            await asyncio.wait_for(fut, timeout=5.0)

        notif = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}).encode("utf-8")
        await c.post(
            session["post_url"],
            headers=post_headers,
            content=notif,
            timeout=httpx.Timeout(connect=5.0, read=5.0, write=5.0, pool=5.0),
        )
        logger.info(f"[{display_name}] Replayed MCP initialize handshake on fresh upstream SSE session.")
    except Exception as e:
        if init_id is not None:
            session["pending_requests"].pop(str(init_id), None)
        logger.warning(f"[{display_name}] Replay initialize skipped/failed: {e}")
    finally:
        if ephemeral:
            await c.aclose()


async def bridge_post_to_sse(session_key: str, target_url: str, headers: dict, body: bytes, display_name: str) -> Response:
    """Forwards a Stateless HTTP JSON-RPC POST into a self-healing upstream SSE session."""
    req_id = None
    is_notification = False
    method = None
    try:
        parsed_body = json.loads(body.decode("utf-8"))
        if isinstance(parsed_body, dict):
            method = parsed_body.get("method")
            if method == "initialize":
                LAST_INIT_PAYLOADS[session_key] = body
            if "id" in parsed_body and parsed_body["id"] is not None:
                req_id = str(parsed_body["id"])
            else:
                is_notification = True
    except Exception:
        pass

    post_headers = dict(headers)
    post_headers["content-type"] = "application/json"
    post_headers.pop("content-length", None)

    for attempt in range(2):
        session, is_new = await open_sse_session(session_key, target_url, headers, display_name)
        if not session:
            return JSONResponse(
                status_code=502,
                content={"error": "Bad Gateway: Failed to establish upstream SSE session"},
                headers=CORS_HEADERS,
            )

        if is_new and method != "initialize" and session_key in LAST_INIT_PAYLOADS:
            await replay_initialize_on_session(session, headers, LAST_INIT_PAYLOADS[session_key], display_name)

        post_url = session["post_url"]
        logger.info(f"[{display_name}] Forwarding JSON-RPC message to persistent session at: {post_url}")

        fut = None
        if req_id is not None:
            fut = asyncio.get_running_loop().create_future()
            session["pending_requests"][req_id] = fut

        c, ephemeral = get_http_client()
        try:
            post_res = await c.post(
                post_url,
                headers=post_headers,
                content=body,
                timeout=httpx.Timeout(connect=5.0, read=30.0, write=15.0, pool=5.0),
            )
        except httpx.RequestError as e:
            if req_id is not None:
                session["pending_requests"].pop(req_id, None)
            logger.warning(f"[{display_name}] Upstream POST error for {post_url}: {e}. Invalidating session.")
            await close_sse_session(session_key, session, reason=f"Upstream POST error: {e}")
            if attempt == 0:
                continue
            return JSONResponse(status_code=502, content={"error": f"Upstream POST failed: {e}"}, headers=CORS_HEADERS)
        finally:
            if ephemeral:
                await c.aclose()

        if post_res.status_code in (400, 404, 410, 500, 502, 503):
            if req_id is not None:
                session["pending_requests"].pop(req_id, None)
            logger.warning(
                f"[{display_name}] Upstream returned {post_res.status_code} for session URL {post_url}. "
                f"Invalidating stale session."
            )
            await close_sse_session(session_key, session, reason=f"Upstream returned {post_res.status_code}")
            if attempt == 0:
                continue
            return Response(
                content=post_res.text or json.dumps({"error": f"Upstream returned {post_res.status_code}"}),
                media_type="application/json",
                status_code=post_res.status_code,
                headers=CORS_HEADERS,
            )

        if is_notification:
            return Response(
                content=json.dumps({"jsonrpc": "2.0", "result": {}}),
                media_type="application/json",
                status_code=200,
                headers=CORS_HEADERS,
            )

        response_json = None
        if fut is not None:
            try:
                response_json = await asyncio.wait_for(fut, timeout=30.0)
            except ConnectionResetError as e:
                logger.warning(f"[{display_name}] Upstream SSE stream reset while waiting for id='{req_id}': {e}")
                await close_sse_session(session_key, session, reason=str(e))
                if attempt == 0:
                    continue
                return JSONResponse(status_code=502, content={"error": "Upstream SSE connection reset"}, headers=CORS_HEADERS)
            except asyncio.TimeoutError:
                logger.warning(f"[{display_name}] Timed out waiting for JSON-RPC response for id='{req_id}'")
                session["pending_requests"].pop(req_id, None)
                if post_res.text:
                    return Response(
                        content=post_res.text,
                        media_type="application/json",
                        status_code=post_res.status_code,
                        headers=CORS_HEADERS,
                    )
                return JSONResponse(
                    status_code=504,
                    content={"error": "Gateway Timeout waiting for upstream SSE response"},
                    headers=CORS_HEADERS,
                )

        if response_json:
            return Response(content=response_json, media_type="application/json", status_code=200, headers=CORS_HEADERS)
        if post_res.text:
            return Response(content=post_res.text, media_type="application/json", status_code=post_res.status_code, headers=CORS_HEADERS)
        return Response(
            content=json.dumps({"jsonrpc": "2.0", "result": {}}),
            media_type="application/json",
            status_code=200,
            headers=CORS_HEADERS,
        )

    return JSONResponse(status_code=502, content={"error": "Failed after SSE session recovery retry"}, headers=CORS_HEADERS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global HTTP_CLIENT
    HTTP_CLIENT = httpx.AsyncClient(
        follow_redirects=True,
        limits=httpx.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=30.0),
        timeout=httpx.Timeout(connect=5.0, read=60.0, write=15.0, pool=5.0),
    )

    async def proactive_oauth_refresher():
        await asyncio.sleep(2)
        while True:
            try:
                for s in load_config().get("servers", []):
                    if has_upstream_oauth_config(s):
                        cid = (s.get("client_id") or "default").strip()
                        cached = TOKEN_CACHE.get(cid, {})
                        current_token = cached.get("access_token")
                        expires_at = float(cached.get("expires_at", 0) or 0)
                        if not current_token or time.time() >= (expires_at - 300):
                            await get_or_refresh_upstream_token(s)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in proactive upstream OAuth refresher: {e}")
            await asyncio.sleep(60)

    refresher_task = asyncio.create_task(proactive_oauth_refresher())
    try:
        yield
    finally:
        refresher_task.cancel()
        with suppress(asyncio.CancelledError):
            await refresher_task
        for skey, sess in list(UPSTREAM_SESSIONS.items()):
            await close_sse_session(skey, sess, reason="Proxy shutting down")
        if HTTP_CLIENT is not None:
            await HTTP_CLIENT.aclose()
            HTTP_CLIENT = None


app = FastAPI(title="MCP OAuth Proxy", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health(deep: bool = False):
    cfg = load_config()
    servers = cfg.get("servers", [])
    now = time.time()

    upstream_oauth = []
    for s in servers:
        if has_upstream_oauth_config(s):
            cid = (s.get("client_id") or "default").strip()
            cached = TOKEN_CACHE.get(cid, {})
            exp = float(cached.get("expires_at", 0) or 0)
            upstream_oauth.append(
                {
                    "server": get_server_display_name(s),
                    "has_access_token": bool(cached.get("access_token")),
                    "has_refresh_token": bool(cached.get("refresh_token") or s.get("server_refresh_token")),
                    "expires_in_s": round(exp - now, 1) if exp else None,
                }
            )

    payload: dict = {
        "status": "ok",
        "uptime_s": round(now - START_TIME, 1),
        "servers_configured": len(servers),
        "active_sse_sessions": len(UPSTREAM_SESSIONS),
        "upstream_oauth": upstream_oauth,
    }

    if deep:
        c, ephemeral = get_http_client()

        async def _probe(srv: dict) -> dict:
            url = build_effective_server_url(srv)
            name = get_server_display_name(srv)
            if not url:
                return {"name": name, "reachable": False, "latency_ms": None, "status": None}
            t0 = time.perf_counter()
            try:
                res = await c.head(
                    url,
                    timeout=httpx.Timeout(connect=3.0, read=3.0, write=3.0, pool=3.0),
                )
                dt = round((time.perf_counter() - t0) * 1000, 1)
                return {"name": name, "reachable": True, "latency_ms": dt, "status": res.status_code}
            except Exception:
                dt = round((time.perf_counter() - t0) * 1000, 1)
                return {"name": name, "reachable": False, "latency_ms": dt, "status": None}

        try:
            payload["upstreams"] = await asyncio.gather(*[_probe(s) for s in servers])
        finally:
            if ephemeral:
                await c.aclose()

    return JSONResponse(content=payload, headers=CORS_HEADERS)


@app.get("/login")
@app.get("/link")
def login(request: Request, client_id: str = None):
    server, _ = get_server_for_request(request, client_id=client_id)
    if not server and client_id:
        server = get_server_by_client_id(client_id)
    if not server:
        raise HTTPException(status_code=400, detail="No matching server configuration found for login")

    auth_url = server.get("server_authorize_url") or "https://ifttt.com/oauth/authorize"
    up_client_id = server.get("server_client_id")
    if not up_client_id:
        raise HTTPException(status_code=400, detail="server_client_id is not configured for this server")

    proto = request.headers.get("x-forwarded-proto", "https")
    raw_host = request.headers.get("x-forwarded-host") or request.headers.get("host", "")
    base = f"{proto}://{raw_host}".rstrip("/") if raw_host else str(request.base_url).rstrip("/")
    callback_uri = f"{base}/callback"

    target = f"{auth_url}?client_id={up_client_id}&redirect_uri={callback_uri}&response_type=code&scope=mcp"
    logger.info(f"[{get_server_display_name(server)}] Redirecting user to upstream OAuth: {auth_url}")
    return Response(status_code=status.HTTP_302_FOUND, headers={"Location": target})


@app.get("/callback")
async def oauth_callback(request: Request, code: str = None, error: str = None, state: str = None):
    if error:
        return HTMLResponse(f"<h3 style='color:red;'>OAuth Error: {error}</h3>", status_code=400)
    if not code:
        return HTMLResponse("<h3 style='color:red;'>Missing authorization code</h3>", status_code=400)

    server, _ = get_server_for_request(request)
    if not server:
        for s in load_config().get("servers", []):
            if s.get("server_client_id"):
                server = s
                break

    if not server:
        return HTMLResponse("<h3 style='color:red;'>Error: No server configured with upstream OAuth credentials</h3>", status_code=400)

    display_name = get_server_display_name(server)
    token_url = server.get("server_token_url") or "https://ifttt.com/oauth/token"
    up_client_id = server.get("server_client_id")
    up_client_secret = server.get("server_client_secret")
    c_id = server.get("client_id", "default")

    proto = request.headers.get("x-forwarded-proto", "https")
    raw_host = request.headers.get("x-forwarded-host") or request.headers.get("host", "")
    base = f"{proto}://{raw_host}".rstrip("/") if raw_host else str(request.base_url).rstrip("/")
    callback_uri = f"{base}/callback"

    logger.info(f"[{display_name}] Exchanging authorization code at {token_url}...")
    c, ephemeral = get_http_client()
    try:
        body = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": callback_uri,
            "client_id": up_client_id,
            "client_secret": up_client_secret,
        }
        res = await c.post(
            token_url,
            data=body,
            timeout=httpx.Timeout(connect=5.0, read=15.0, write=10.0, pool=5.0),
        )
        if res.status_code == 200:
            data = res.json()
            new_access = data.get("access_token")
            new_refresh = data.get("refresh_token")
            expires_in = data.get("expires_in", 3600)

            TOKEN_CACHE[c_id] = {
                "access_token": new_access,
                "expires_at": time.time() + float(expires_in),
                "refresh_token": new_refresh,
            }
            save_token_cache()
            logger.info(f"[{display_name}] Successfully captured OAuth tokens! refresh_token_present={bool(new_refresh)}")

            server_name = server.get("server_name") or "Upstream Server"
            return HTMLResponse(
                f"<html><body style='font-family:sans-serif;text-align:center;padding:40px;background:#1e1e2e;color:#cdd6f4;'>"
                f"<h1 style='color:#a6e3a1;'>🎉 Successfully Connected to {server_name}!</h1>"
                f"<p>Authentication tokens have been captured and saved permanently.</p>"
                f"<p style='color:#89b4fa;'>Google Spark / your MCP client can now access {server_name} directly.</p>"
                f"<p style='margin-top:20px;font-size:13px;color:#a6adc8;'>You may close this browser window.</p>"
                f"</body></html>"
            )
        logger.error(f"[{display_name}] Failed to exchange code for token: {res.status_code} - {res.text}")
        return HTMLResponse(f"<h3 style='color:red;'>Token Exchange Failed ({res.status_code}): {res.text}</h3>", status_code=400)
    except Exception as e:
        logger.error(f"[{display_name}] Exception exchanging code: {e}")
        return HTMLResponse(f"<h3 style='color:red;'>Error during token exchange: {str(e)}</h3>", status_code=500)
    finally:
        if ephemeral:
            await c.aclose()


@app.get("/.well-known/oauth-authorization-server")
@app.get("/.well-known/oauth-protected-resource")
@app.get("/.well-known/oauth-protected-resource/{rest_of_path:path}")
@app.get("/.well-known/openid-configuration")
def oauth_metadata(request: Request, rest_of_path: str = None):
    proto = request.headers.get("x-forwarded-proto", "https")
    raw_host = request.headers.get("x-forwarded-host") or request.headers.get("host", "")
    if raw_host:
        base = f"{proto}://{raw_host}".rstrip("/")
    else:
        base = str(request.base_url).rstrip("/")
        if base.startswith("http://") and "localhost" not in base and "172." not in base:
            base = base.replace("http://", "https://")

    resource_uri = f"{base}/{rest_of_path.lstrip('/')}" if rest_of_path else base
    logger.info(f"Serving OAuth metadata for base: {base}, resource: {resource_uri}")
    return {
        "resource": resource_uri,
        "authorization_servers": [base],
        "issuer": base,
        "authorization_endpoint": f"{base}/authorize",
        "token_endpoint": f"{base}/token",
        "registration_endpoint": f"{base}/register",
        "revocation_endpoint": f"{base}/revoke",
        "introspection_endpoint": f"{base}/introspect",
        "userinfo_endpoint": f"{base}/userinfo",
        "jwks_uri": f"{base}/jwks.json",
        "scopes_supported": ["mcp", "read", "write", "offline_access"],
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token", "client_credentials"],
        "token_endpoint_auth_methods_supported": ["client_secret_post", "client_secret_basic", "none"],
        "code_challenge_methods_supported": ["S256", "plain"],
    }


@app.get("/.well-known/jwks.json")
@app.get("/jwks.json")
def jwks(request: Request):
    return JSONResponse(content={"keys": []}, headers=CORS_HEADERS)


@app.get("/authorize")
@app.get("/oauth/authorize")
async def authorize(
    request: Request,
    redirect_uri: str = None,
    state: str = "",
    client_id: str = None,
    response_type: str = "code",
    scope: str = "",
    code_challenge: str = None,
    code_challenge_method: str = None,
    prompt: str = None,
):
    params = dict(request.query_params)
    redirect_uri = redirect_uri or params.get("redirect_uri", "")
    state = state or params.get("state", "")
    client_id = client_id or params.get("client_id")

    logger.info(f"GET /authorize requested for client_id='{client_id}'")
    server, _ = get_server_for_request(request, client_id=client_id)
    if not server and client_id:
        server = get_server_by_client_id(client_id)

    if not server:
        servers = load_config().get("servers", [])
        if len(servers) == 1:
            server = servers[0]
        else:
            logger.warning(f"Rejecting authorize: Unknown client_id '{client_id}' and no matching host")
            raise HTTPException(status_code=400, detail=f"Invalid client_id: {client_id}")

    display_name = get_server_display_name(server)
    allowed_raw = server.get("allowed_redirect_uris", "")
    if isinstance(allowed_raw, str):
        allowed = [u.strip() for u in allowed_raw.split(",") if u.strip()]
    else:
        allowed = allowed_raw or []

    if allowed and redirect_uri and not any(redirect_uri.startswith(uri) for uri in allowed):
        logger.warning(f"[{display_name}] Forbidden redirect_uri '{redirect_uri}'. Allowed: {allowed}")
        if not ("googleusercontent.com" in redirect_uri or "localhost" in redirect_uri):
            raise HTTPException(status_code=403, detail=f"Forbidden redirect_uri: {redirect_uri}")

    resolved_client = server.get("client_id") or client_id or "default"
    redirect_target = f"{redirect_uri}{'&' if '?' in redirect_uri else '?'}code={resolved_client}&state={state}"
    logger.info(f"[{display_name}] Redirecting user to callback")
    return Response(status_code=status.HTTP_302_FOUND, headers={"Location": redirect_target})


@app.post("/token")
@app.post("/oauth/token")
async def token(request: Request):
    c_id = ""
    c_secret = ""

    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("basic "):
        try:
            decoded = base64.b64decode(auth_header[6:].strip()).decode("utf-8")
            if ":" in decoded:
                cid_part, csec_part = decoded.split(":", 1)
                c_id = unquote(cid_part)
                c_secret = unquote(csec_part)
        except Exception:
            pass

    params = dict(request.query_params)
    code = params.get("code", "")
    grant_type = params.get("grant_type", "")
    refresh_tok = params.get("refresh_token", "")
    c_id = params.get("client_id") or c_id
    c_secret = params.get("client_secret") or c_secret

    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        try:
            body = await request.json()
            code = body.get("code") or code
            grant_type = body.get("grant_type") or grant_type
            refresh_tok = body.get("refresh_token") or refresh_tok
            c_id = body.get("client_id") or c_id
            c_secret = body.get("client_secret") or c_secret
        except Exception:
            pass
    else:
        try:
            form = await request.form()
            code = form.get("code") or code
            grant_type = form.get("grant_type") or grant_type
            refresh_tok = form.get("refresh_token") or refresh_tok
            c_id = form.get("client_id") or c_id
            c_secret = form.get("client_secret") or c_secret
        except Exception:
            pass

    logger.info(f"POST /token grant_type='{grant_type}', client_id='{c_id}', has_secret={bool(c_secret)}")
    server, _ = get_server_for_request(request, client_id=c_id or code or refresh_tok)
    if server is None and refresh_tok:
        for s in load_config().get("servers", []):
            if (s.get("client_id") or "").strip() and hmac.compare_digest(refresh_tok, derive_downstream_token(s, "refresh")):
                server = s
                break

    if server:
        expected_secret = (server.get("client_secret") or "").strip()
        if expected_secret and not (c_secret and hmac.compare_digest(c_secret, expected_secret)):
            logger.warning(f"[{get_server_display_name(server)}] Rejecting POST /token: invalid client_secret")
            return JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content={"error": "invalid_client", "error_description": "Invalid client credentials"},
                headers=CORS_HEADERS,
            )

    client_id = (server.get("client_id") if server else None) or c_id or code or refresh_tok or "default"
    access_token = derive_downstream_token(server, "access") if server else client_id
    refresh_token = derive_downstream_token(server, "refresh") if server else client_id

    resp_data = {
        "access_token": access_token,
        "token_type": "Bearer",
        "expires_in": 86400,
        "refresh_token": refresh_token,
    }
    return JSONResponse(content=resp_data, headers=CORS_HEADERS)


@app.post("/revoke")
@app.post("/oauth/revoke")
async def revoke_token(request: Request):
    return JSONResponse(content={"status": "revoked"}, headers=CORS_HEADERS)


@app.post("/introspect")
@app.post("/oauth/introspect")
async def introspect_token(request: Request):
    token_val = ""
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        try:
            body = await request.json()
            token_val = body.get("token", "")
        except Exception:
            pass
    else:
        try:
            form = await request.form()
            token_val = form.get("token", "")
        except Exception:
            pass
    server, _ = get_server_for_request(request, client_id=token_val)
    client_id = (server.get("client_id") if server else None) or token_val or "default"
    active = is_valid_downstream_token(token_val, server) if server else bool(token_val)
    return JSONResponse(
        content={"active": active, "client_id": client_id, "scope": "mcp", "token_type": "Bearer"},
        headers=CORS_HEADERS,
    )


@app.get("/userinfo")
@app.get("/oauth/userinfo")
@app.post("/userinfo")
@app.post("/oauth/userinfo")
async def userinfo(request: Request):
    auth = request.headers.get("authorization", "")
    sub = auth[7:].strip() if auth.lower().startswith("bearer ") else "mcp_user"
    return JSONResponse(
        content={"sub": sub, "name": "MCP User", "preferred_username": "mcp_user"},
        headers=CORS_HEADERS,
    )


@app.post("/register", status_code=status.HTTP_201_CREATED)
@app.post("/oauth/register", status_code=status.HTTP_201_CREATED)
async def register_client(request: Request):
    data = await request.json()
    redirect_uris = data.get("redirect_uris", [])
    client_id = f"dyn_{uuid.uuid4().hex[:12]}"
    client_secret = f"secret_{uuid.uuid4().hex[:24]}"
    logger.info(f"POST /register generated client_id='{client_id}' for uris={redirect_uris}")
    return {
        "client_id": client_id,
        "client_secret": client_secret,
        "client_name": data.get("client_name", "MCP Client"),
        "redirect_uris": redirect_uris,
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
    }


@app.api_route("/{path:path}", methods=["GET", "POST", "HEAD", "OPTIONS", "PUT", "DELETE"])
async def proxy_mcp_catchall(path: str, request: Request):
    excluded_paths = [
        "health", "authorize", "token", "register", "login", "link", "callback",
        "revoke", "introspect", "userinfo", "jwks.json",
        "oauth/authorize", "oauth/token", "oauth/register", "oauth/revoke", "oauth/introspect", "oauth/userinfo",
    ]
    if path in excluded_paths or path.startswith(".well-known"):
        raise HTTPException(status_code=404, detail="OAuth endpoint match error")

    if request.method == "OPTIONS":
        return Response(
            status_code=204,
            headers={**CORS_HEADERS, "Access-Control-Max-Age": "86400"},
        )

    auth_header = request.headers.get("authorization", "")
    token_str = ""
    if auth_header.lower().startswith("bearer "):
        token_str = auth_header[7:].strip()
    elif auth_header:
        token_str = auth_header.strip()

    presented_token = token_str[6:].strip() if token_str.startswith("token_") else token_str

    server, matched_prefix = get_server_for_request(request, client_id=presented_token, path=path)
    if not server:
        logger.warning(f"Unauthorized proxy attempt: No matching server configuration for path='/{path}'")
        return build_unauthorized_response(request)

    display_name = get_server_display_name(server)
    effective_url = build_effective_server_url(server)

    clean_req_path = "/" + path.strip("/")
    if matched_prefix:
        subpath = clean_req_path[len(matched_prefix):].lstrip("/")
    else:
        parsed_eff = urlparse(effective_url)
        eff_path = parsed_eff.path.rstrip("/")
        if eff_path and (clean_req_path == eff_path or clean_req_path == "/sse"):
            subpath = ""
        else:
            subpath = clean_req_path.lstrip("/")

    if subpath:
        target_url = effective_url.rstrip("/") + "/" + subpath
    else:
        target_url = effective_url

    if request.url.query:
        target_url += ("&" if "?" in target_url else "?") + str(request.url.query)

    logger.info(f"[{display_name}] Proxying {request.method} /{path} -> {target_url}")

    if request.method == "HEAD":
        return Response(
            status_code=200,
            headers={
                **CORS_HEADERS,
                "Content-Type": "text/event-stream",
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
            },
        )

    if not is_valid_downstream_token(presented_token, server):
        return build_unauthorized_response(request, display_name)

    uses_upstream_oauth = has_upstream_oauth_config(server)
    upstream_token = await get_or_refresh_upstream_token(server)
    if uses_upstream_oauth and not upstream_token:
        return JSONResponse(
            status_code=502,
            content={"error": "upstream_auth_failed", "message": "Failed to acquire valid upstream OAuth token"},
            headers=CORS_HEADERS,
        )

    headers = dict(request.headers)
    if upstream_token:
        headers["authorization"] = upstream_token if upstream_token.startswith("Bearer ") else f"Bearer {upstream_token}"
    else:
        headers.pop("authorization", None)

    headers.pop("host", None)
    headers["x-forwarded-host"] = request.headers.get("host", "")
    headers["x-forwarded-proto"] = request.headers.get("x-forwarded-proto", "https")
    headers.pop("accept-encoding", None)
    headers.pop("content-encoding", None)
    headers.pop("connection", None)

    body = await request.body()
    session_key = f"{(server.get('client_id') or presented_token or 'default').strip()}:{target_url}"

    if request.method == "POST" and "/sse" in target_url and (session_key in UPSTREAM_SESSIONS or session_key in SSE_BRIDGE_KEYS):
        return await bridge_post_to_sse(session_key, target_url, headers, body, display_name)

    client, ephemeral = get_http_client()
    req_timeout = httpx.Timeout(
        connect=5.0,
        read=None if request.method == "GET" else 60.0,
        write=15.0,
        pool=5.0,
    )

    try:
        req = client.build_request(
            method=request.method,
            url=target_url,
            headers=headers,
            content=body,
            timeout=req_timeout,
        )
        resp = await client.send(req, stream=True)

        if request.method == "GET" and resp.status_code == 405:
            logger.info(f"[{display_name}] Upstream returned 405 on GET /{path}. Bridging persistent SSE stream for client.")
            await resp.aclose()
            if ephemeral:
                await client.aclose()

            async def sse_bridge_stream():
                yield f"event: endpoint\r\ndata: {clean_req_path}\r\n\r\n".encode("utf-8")
                try:
                    while True:
                        await asyncio.sleep(SSE_KEEPALIVE_SECONDS)
                        yield b": keepalive\r\n\r\n"
                except (asyncio.CancelledError, GeneratorExit):
                    pass

            return StreamingResponse(
                sse_bridge_stream(),
                status_code=200,
                headers={
                    **CORS_HEADERS,
                    "Content-Type": "text/event-stream",
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                    "X-Accel-Buffering": "no",
                },
            )

        if request.method == "POST" and resp.status_code == 405 and "/sse" in target_url:
            await resp.aclose()
            if ephemeral:
                await client.aclose()
            SSE_BRIDGE_KEYS.add(session_key)
            return await bridge_post_to_sse(session_key, target_url, headers, body, display_name)

        if resp.status_code == 401 and uses_upstream_oauth:
            logger.warning(f"[{display_name}] Received 401 from upstream {target_url}. Attempting auto-refresh...")
            await resp.aclose()
            new_token = await get_or_refresh_upstream_token(server, force_refresh=True)
            if not new_token:
                if ephemeral:
                    await client.aclose()
                return JSONResponse(
                    status_code=502,
                    content={"error": "upstream_auth_failed", "message": "Upstream rejected token and refresh failed"},
                    headers=CORS_HEADERS,
                )
            headers["authorization"] = new_token if new_token.startswith("Bearer ") else f"Bearer {new_token}"
            req = client.build_request(
                method=request.method,
                url=target_url,
                headers=headers,
                content=body,
                timeout=req_timeout,
            )
            resp = await client.send(req, stream=True)
            if resp.status_code == 401:
                await resp.aclose()
                if ephemeral:
                    await client.aclose()
                return JSONResponse(
                    status_code=502,
                    content={"error": "upstream_auth_rejected", "message": "Upstream rejected refreshed OAuth token"},
                    headers=CORS_HEADERS,
                )

    except httpx.ConnectError as e:
        logger.error(f"[{display_name}] Cannot connect to upstream {target_url}: {e}")
        if ephemeral:
            await client.aclose()
        return JSONResponse(
            status_code=502,
            content={"error": f"Bad Gateway: Cannot connect to upstream {target_url}"},
            headers=CORS_HEADERS,
        )
    except Exception as e:
        logger.error(f"[{display_name}] Upstream error forwarding to {target_url}: {e}")
        if ephemeral:
            await client.aclose()
        return JSONResponse(
            status_code=500,
            content={"error": f"Upstream error: {str(e)}"},
            headers=CORS_HEADERS,
        )

    resp_headers = dict(resp.headers)
    resp_headers.pop("content-encoding", None)
    resp_headers.pop("transfer-encoding", None)
    resp_headers.pop("content-length", None)

    resp_headers.update(
        {
            "access-control-allow-origin": "*",
            "access-control-allow-methods": "GET, POST, OPTIONS, HEAD, PUT, DELETE",
            "access-control-allow-headers": "*",
            "access-control-expose-headers": "*",
            "x-accel-buffering": "no",
        }
    )

    is_sse = "text/event-stream" in resp_headers.get("content-type", "").lower()

    if not is_sse:
        try:
            content = await resp.aread()
        finally:
            await resp.aclose()
            if ephemeral:
                await client.aclose()
        return Response(content=content, status_code=resp.status_code, headers=resp_headers)

    async def stream_wrapper():
        queue: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=64)

        async def _pump():
            try:
                async for chunk in resp.aiter_bytes():
                    await queue.put(chunk)
            except asyncio.CancelledError:
                pass
            except Exception as pump_err:
                logger.warning(f"[{display_name}] Upstream SSE read ended: {pump_err}")
            finally:
                with suppress(Exception):
                    await queue.put(None)

        pump_task = asyncio.create_task(_pump())
        try:
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=SSE_KEEPALIVE_SECONDS)
                except asyncio.TimeoutError:
                    yield b": keepalive\r\n\r\n"
                    continue
                if item is None:
                    break
                yield item
        finally:
            if not pump_task.done():
                pump_task.cancel()
                with suppress(asyncio.CancelledError):
                    await pump_task
            with suppress(Exception):
                await resp.aclose()
            if ephemeral:
                with suppress(Exception):
                    await client.aclose()

    return StreamingResponse(stream_wrapper(), status_code=resp.status_code, headers=resp_headers)
