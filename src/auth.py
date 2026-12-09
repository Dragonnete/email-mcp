
import base64
import hmac
from workers import Response
 
secret_lenght = 24
realm = "email-mcp"
mcp_prefix = "/mcp/"

def _get_secret(env, name:str):
    value :str|None = getattr(env, name, None)
    if not isinstance(value, str) or len(value) < secret_lenght:

        return None
    return value

def _same(a, b):
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))

def _header(request, name: str):
    value = request.headers.get(name)
    return value if isinstance(value, str) else ""

def _basic_password(request):
    header = _header(request, "Authorization")
    if not header.startswith("Basic "):
        return None
    try:
        decoded: str = base64.b64decode(header[6:]).decode("utf-8")
    except Exception:
        return None
    if ":" not in decoded:
        return None
    return decoded.split(":", 1)[1]

def check_settings_auth(request, env):

    secret = _get_secret(env, "SETTINGS_PASSWORD")
    if secret is None:
        return Response("SETTINGS_PASSWORD is not set or is too short/long.", status=500)
 
    password = _basic_password(request)
    if password is not None and _same(password, secret):
        return None
 
    return Response(
        "Authentication required.",
        status=401,
        headers={
            "WWW-Authenticate": f'Basic realm="{realm}", charset="UTF-8"',
            "Cache-Control": "no-store"
        }
    )

def is_mcp_path(path):
    return path.startswith(mcp_prefix)

def check_mcp_auth(request, env, path):
    secret = _get_secret(env, "MCP_TOKEN")
    if secret is None:
        return Response("MCP_TOKEN is not set or too short/long.", status=500)
 
    if is_mcp_path(path):
        token = path[len(mcp_prefix):].split("/", 1)[0]
        if token and _same(token, secret):
            return None
 
    header = _header(request, "Authorization")
    if header.startswith("Bearer ") and _same(header[7:].strip(), secret):
        return None
 
    return Response("Unauthorized.", status=401, headers={"Cache-Control": "no-store"})