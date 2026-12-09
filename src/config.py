
import copy
import json
import re
from crypto import decrypt, encrypt
 
imap_hosts = {
    "gmail": "imap.gmail.com",
    "outlook": "outlook.office365.com",
}
imap_port = 993
 
providers = ("gmail", "outlook")
 
default_settings = {
    "days_back": 3,
    "summary_to": "",
    "summary_from": "",
    "vip_senders": [],
    "ignore_senders": [],
    "mailboxes": [],
}

email_pattern = re.compile(r"^[^@\s:]+@[^@\s:]+\.[^@\s:]+$")
 
async def _kv_get(env, key):
    value = await env.KV.get(key)

    if not isinstance(value, str):
        return None
    return value

async def _kv_put(env, key, value):
    await env.KV.put(key, value)

async def _kv_delete(env, key):
    await env.KV.delete(key)

def _cred_key(name):
    return f"cred:{name}"

def _token_key(name):
    return f"ms_token:{name}"

def check_name(name):
    if not name or len(name) > 254 or not email_pattern.match(name):
        raise ValueError(f"Invalid email address: {name!r}")

def _clean_list(values):
    result = []
    for item in values or []:
        item = str(item).strip().lower()
        if item and item not in result:
            result.append(item)
    return result

def _clean_mailbox(box):
    address = str(box.get("email", "")).strip().lower()
    check_name(address)
    provider = str(box.get("provider", "")).strip().lower()
    if provider not in providers:
        raise ValueError(f"Invalid provider for {address}: {provider!r}")
    return {
        "name": address,
        "email": address,
        "provider": provider,
        "enabled": bool(box.get("enabled", True)),
    }

def normalize_settings(raw):
    settings = copy.deepcopy(default_settings)
    settings.update(raw or {})
 
    settings["days_back"] = max(1, int(settings["days_back"]))
    settings["summary_to"] = str(settings["summary_to"]).strip().lower()
    settings["summary_from"] = str(settings["summary_from"]).strip().lower()
    settings["vip_senders"] = _clean_list(settings["vip_senders"])
    settings["ignore_senders"] = _clean_list(settings["ignore_senders"])
 
    boxes = [_clean_mailbox(box) for box in settings["mailboxes"]]
    names = [box["name"] for box in boxes]
    if len(names) != len(set(names)):
        raise ValueError("Each mailbox address can be added only once")
    settings["mailboxes"] = boxes
 
    if settings["summary_from"] and settings["summary_from"] not in names:
        raise ValueError("summary_from must be one of the mailboxes")
 
    return settings

async def load_settings(env):
    text = await _kv_get(env, "settings")
    raw = json.loads(text) if text else {}
    return normalize_settings(raw)

async def save_settings(env, raw):
    settings = normalize_settings(raw)
    await _kv_put(env, "settings", json.dumps(settings, ensure_ascii=False))
    return settings

async def save_password(env, name, password):
    check_name(name)
    await _kv_put(env, _cred_key(name), await encrypt(env, password))

async def load_password(env, name):
    stored = await _kv_get(env, _cred_key(name))
    
    if not stored:
        return None
    
    return await decrypt(env, stored)

async def save_ms_token(env, name, refresh_token):
    check_name(name)
    await _kv_put(env, _token_key(name), await encrypt(env, refresh_token))

async def load_ms_token(env, name):
    stored = await _kv_get(env, _token_key(name))

    if not stored:
        return None
    
    return await decrypt(env, stored)

async def has_credential(env, box):
    key = _cred_key(box["name"]) if box["provider"] == "gmail" else _token_key(box["name"])
    return await _kv_get(env, key) is not None

async def delete_credentials(env, name):
    await _kv_delete(env, _cred_key(name))
    await _kv_delete(env, _token_key(name))

async def get_mailboxes(env, settings=None, only_enabled=True):
    if settings is None:
        settings = await load_settings(env)
 
    result = []
    for box in settings["mailboxes"]:
        if only_enabled and not box["enabled"]:
            continue
        item = dict(box)
        item["host"] = imap_hosts[box["provider"]]
        item["port"] = imap_port
        item["error"] = None
        try:
            if box["provider"] == "gmail":
                item["password"] = await load_password(env, box["name"])
                if not item["password"]:
                    item["error"] = "App password not saved"
            else:
                item["refresh_token"] = await load_ms_token(env, box["name"])
                if not item["refresh_token"]:
                    item["error"] = "Not signed in with Microsoft"
        except Exception as e:
            item["error"] = f"Could not decrypt credentials: {type(e).__name__}. When encryption key is changed - delete and add mailboxes again."
        result.append(item)
    return result
 