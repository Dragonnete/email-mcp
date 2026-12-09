import base64
import os
from js import Object, crypto # type: ignore
from pyodide.ffi import to_js

iv_lenght = 12

async def _get_key(env):
    raw = base64.b64decode(env.ENCRYPTION_KEY)
    if len(raw) != 32:
        raise ValueError("ENCRYPTION_KEY must be 32 bytes encoded in base64")
    return await crypto.subtle.importKey(
        "raw", to_js(raw), "AES-GCM", False, to_js(["encrypt", "decrypt"])
    )

def _algorithm(iv):
    return to_js({"name": "AES-GCM", "iv": to_js(iv)}, dict_converter=Object.fromEntries)
 
async def encrypt(env, plain_text):
    key = await _get_key(env)
    iv = os.urandom(iv_lenght)
    result = await crypto.subtle.encrypt(
        _algorithm(iv), key, to_js(plain_text.encode("utf-8"))
    )
    cipher = result.to_bytes()
    return base64.b64encode(iv + cipher).decode("ascii")
 
async def decrypt(env, stored_text):
    key = await _get_key(env)
    data = base64.b64decode(stored_text)
    iv = data[:iv_lenght]
    cipher = data[iv_lenght:]

    result = await crypto.subtle.decrypt(_algorithm(iv), key, to_js(cipher))
    return result.to_bytes().decode("utf-8")