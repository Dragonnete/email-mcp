import base64
import hashlib
import json
import secrets
import time
from urllib.parse import parse_qs, quote, urlencode, urlparse
from js import Object, fetch # type: ignore
from pyodide.ffi import to_js
from workers import Response
from auth import check_settings_auth
from config import check_name, load_ms_token, load_settings, save_ms_token
 
authority = "https://login.microsoftonline.com/common/oauth2/v2.0"
authorize_url = f"{authority}/authorize"
token_url = f"{authority}/token"
scopes = (
    "https://outlook.office.com/IMAP.AccessAsUser.All "
    "https://outlook.office.com/SMTP.Send "
    "offline_access"
)
callback_path = "/oauth/callback"
state_ttl = 600
 
_token_cache = {}
 
def _js(obj):
    return to_js(obj, dict_converter=Object.fromEntries)
 
def _redirect(location):
    return Response("", status=303, headers={"Location": location, "Cache-Control": "no-store"})
 
def _back_to_settings(message, ok):
    kind = "ok" if ok else "error"
    return _redirect(f"/settings?kind={kind}&msg={quote(message)}")
 
def _redirect_uri(request):
    url = urlparse(request.url)
    return f"{url.scheme}://{url.netloc}{callback_path}"
 
def _query(request):
    query = parse_qs(urlparse(request.url).query)
    return lambda key: (query.get(key) or [""])[0]
 
def _client(env):
    client_id = getattr(env, "MS_CLIENT_ID", None)
    client_secret = getattr(env, "MS_CLIENT_SECRET", None)
    if not isinstance(client_id, str) or not client_id:
        raise RuntimeError("MS_CLIENT_ID is not set")
    if not isinstance(client_secret, str) or not client_secret:
        raise RuntimeError("MS_CLIENT_SECRET is not set")
    return client_id, client_secret
 
def _pkce():
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge
 
async def _post_token(env, fields):
    client_id, client_secret = _client(env)
    body = urlencode({"client_id": client_id, "client_secret": client_secret, **fields})
    response = await fetch(token_url, _js({
        "method": "POST",
        "headers": {"Content-Type": "application/x-www-form-urlencoded"},
        "body": body,
    }))
    text = await response.text()
    try:
        data = json.loads(text)
    except ValueError:
        data = {}
    if not response.ok or "error" in data:
        error = data.get("error", f"HTTP {response.status}")
        description = data.get("error_description", "").splitlines()[0] if data.get("error_description") else ""
        description = description.split(" Trace ID:")[0].split(", for a secret added to app")[0]
        raise RuntimeError(f"Microsoft: {error} {description}".strip())
    return data
 
def _cache_token(name, data):
    token = data["access_token"]
    expires_at = time.time() + int(data.get("expires_in", 3600))
    _token_cache[name] = (token, expires_at)
    return token

async def handle_oauth_start(request, env):
    denied = check_settings_auth(request, env)
    if denied is not None:
        return denied
 
    try:
        name = _query(request)("name")
        check_name(name)
 
        settings = await load_settings(env)
        box = next((b for b in settings["mailboxes"] if b["name"] == name), None)
        if box is None or box["provider"] != "outlook":
            return _back_to_settings(f"Outlook dėžutė {name} nerasta.", False)
 
        client_id, _ = _client(env)
        state = secrets.token_urlsafe(32)
        verifier, challenge = _pkce()
 
        record = json.dumps({"name": name, "verifier": verifier})
        await env.KV.put(f"oauth_state:{state}", record, _js({"expirationTtl": state_ttl}))
 
        params = {
            "client_id": client_id,
            "response_type": "code",
            "redirect_uri": _redirect_uri(request),
            "response_mode": "query",
            "scope": scopes,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
        if box["email"]:
            params["login_hint"] = box["email"]
 
        return _redirect(f"{authorize_url}?{urlencode(params)}")
 
    except Exception as e:
        return _back_to_settings(f"Klaida: {e}", False)

async def handle_oauth_callback(request, env):
    q = _query(request)
 
    state = q("state")
    if not state:
        return Response("Missing state.", status=400)
 
    key = f"oauth_state:{state}"
    record_text = await env.KV.get(key)
    if not isinstance(record_text, str):
        return Response("Invalid or expired state. Start again from /settings.", status=400)
    await env.KV.delete(key)
 
    record = json.loads(record_text)
    name = record["name"]
 
    if q("error"):
        description = q("error_description")[:200]
        return _back_to_settings(f"{name}: Microsoft prisijungimas nepavyko ({q('error')}: {description})", False)
 
    try:
        data = await _post_token(env, {
            "grant_type": "authorization_code",
            "code": q("code"),
            "redirect_uri": _redirect_uri(request),
            "scope": scopes,
            "code_verifier": record["verifier"],
        })
        refresh_token = data.get("refresh_token")
        if not refresh_token:
            raise RuntimeError("No refresh token received (is offline_access allowed?)")
 
        await save_ms_token(env, name, refresh_token)
        _cache_token(name, data)
        return _back_to_settings(f"{name}: prisijungta su Microsoft. Paspausk „Patikrinti ryšį“.", True)
 
    except Exception as e:
        return _back_to_settings(f"{name}: {e}", False)

async def get_access_token(env, name):
    cached = _token_cache.get(name)
    if cached and cached[1] > time.time() + 60:
        return cached[0]
 
    refresh_token = await load_ms_token(env, name)
    if not refresh_token:
        raise RuntimeError(f"{name}: not signed in with Microsoft")
 
    try:
        data = await _post_token(env, {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "scope": scopes,
        })
    except RuntimeError as e:
        if "invalid_grant" in str(e):
            raise RuntimeError(f"{name}: Microsoft sign-in expired, sign in again in /settings") from e
        raise
 
    new_refresh = data.get("refresh_token")
    if new_refresh and new_refresh != refresh_token:
        await save_ms_token(env, name, new_refresh)
 
    return _cache_token(name, data)