
import html
from urllib.parse import parse_qs, quote, urlparse
from workers import Response
from auth import check_settings_auth
from imap_client import connect_mailbox, find_folders
from config import (
    providers,
    delete_credentials,
    get_mailboxes,
    has_credential,
    load_settings,
    save_password,
    save_settings,
)
from guide import GUIDE
 
page_path = "/settings"
provider_labels = {"gmail": "Gmail", "outlook": "Outlook"}

css = """
body { font-family: system-ui, sans-serif; max-width: 760px; margin: 0 auto; padding: 16px;
       background: #f6f7f9; color: #1d1f23; }
h1 { font-size: 1.5rem; }
fieldset { background: #fff; border: 1px solid #d5d8dd; border-radius: 8px; margin: 0 0 16px; padding: 12px 16px; }
legend { font-weight: 600; padding: 0 6px; }
label { display: block; margin: 10px 0; }
input[type=text], input[type=email], input[type=number], input[type=password], select, textarea {
  display: block; width: 100%; box-sizing: border-box; padding: 8px; margin-top: 4px;
  border: 1px solid #b9bec6; border-radius: 6px; font: inherit; }
textarea { min-height: 80px; }
label.inline { display: flex; gap: 8px; align-items: center; }
small { color: #5b6170; }
button, a.button { display: inline-block; padding: 8px 14px; margin: 6px 6px 0 0; border: 0; border-radius: 6px;
  background: #2457c5; color: #fff; font: inherit; cursor: pointer; text-decoration: none; }
button.secondary { background: #5b6170; }
button.danger { background: #b3261e; }
.msg { padding: 10px 14px; border-radius: 6px; margin-bottom: 16px; white-space: pre-wrap; }
.msg.ok { background: #e3f4e6; color: #1b5e20; }
.msg.error { background: #fde7e5; color: #8c1d18; }
.ok { color: #1b5e20; }
.bad { color: #8c1d18; }
"""

def esc(value):
    return html.escape(str(value), quote=True)

def _headers(content_type="text/html; charset=utf-8"):
    return {
        "Content-Type": content_type,
        "Cache-Control": "no-store",
        "Content-Security-Policy": (
            "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
            "frame-ancestors 'none'; base-uri 'none'"
        ),
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "same-origin",
    }

def _redirect(message, ok):
    kind = "ok" if ok else "error"
    location = f"{page_path}?kind={kind}&msg={quote(message)}"
    headers = _headers()
    headers["Location"] = location
    return Response("", status=303, headers=headers)

def _field(form, key, default=""):
    values = form.get(key)
    return values[0].strip() if values else default

def _lines(text):
    return [part.strip() for part in text.replace(",", "\n").splitlines() if part.strip()]

def _same_origin(request):
    origin = request.headers.get("Origin")
    if not isinstance(origin, str) or origin == "null":
        return False
    url = urlparse(request.url)
    return origin == f"{url.scheme}://{url.netloc}"

async def handle_settings(request, env):
    denied = check_settings_auth(request, env)
    if denied is not None:
        return denied
 
    if request.method == "POST":
        if not _same_origin(request):
            return Response("Forbidden.", status=403)
        return await _handle_post(request, env)
 
    if request.method == "GET":
        return await _render(request, env)
 
    return Response("Method not allowed.", status=405)

async def handle_guide(request, env):
    denied = check_settings_auth(request, env)
    if denied is not None:
        return denied
    
    url = urlparse(request.url)
    text = GUIDE.replace("{BASE_URL}", f"{url.scheme}://{url.netloc}")
    text = "\ufeff" + text.replace("\r\n", "\n").replace("\n", "\r\n")
    return Response(text, headers={
        "Content-Type": "text/plain; charset=utf-8",
        "Content-Disposition": 'attachment; filename="instrukcija.txt"',
        "Cache-Control": "no-store",
    })

def _read_form(form, settings):
    raw = {
        "days_back": _field(form, "days_back", settings["days_back"]),
        "summary_to": _field(form, "summary_to", settings["summary_to"]),
        "summary_from": _field(form, "summary_from", settings["summary_from"]),
        "vip_senders": _lines(_field(form, "vip_senders")),
        "ignore_senders": _lines(_field(form, "ignore_senders")),
        "mailboxes": [],
    }

    for box in settings["mailboxes"]:
        raw["mailboxes"].append({
            "email": box["email"],
            "provider": box["provider"],
            "enabled": f"enabled:{box['name']}" in form,
        })
    return raw

async def _handle_post(request, env):
    form = parse_qs(await request.text(), keep_blank_values=True)
    action = _field(form, "action", "save")
    target = action.split(":", 1)[1] if ":" in action else ""
 
    try:
        settings = await load_settings(env)
        raw = _read_form(form, settings)
 
        new_email = _field(form, "new_email").lower()
 
        if action == "add":
            raw["mailboxes"].append({
                "email": new_email,
                "provider": _field(form, "new_provider"),
                "enabled": True,
            })
 
        if action.startswith("delete:"):
            raw["mailboxes"] = [box for box in raw["mailboxes"] if box["email"] != target]
            if raw["summary_from"] == target:
                raw["summary_from"] = ""
 
        saved = await save_settings(env, raw)

        for box in saved["mailboxes"]:
            if box["provider"] != "gmail":
                continue
            if action == "add" and box["name"] == new_email:
                password = _field(form, "new_password")
            else:
                password = _field(form, f"password:{box['name']}")
            password = password.replace(" ", "")
            if password:
                await save_password(env, box["name"], password)
 
        if action.startswith("delete:"):
            await delete_credentials(env, target)
            return _redirect(f"Dėžutė {target} ištrinta.", True)
 
        if action == "add":
            note = ""
            if _field(form, "new_provider") == "outlook":
                note = " Dabar paspausk „Prisijungti su Microsoft“."
            return _redirect(f"Dėžutė {new_email} pridėta.{note}", True)
 
        if action.startswith("test:"):
            ok, text = await _test_connection(env, saved, target)
            return _redirect(text, ok)
 
        return _redirect("Nustatymai išsaugoti.", True)
 
    except Exception as e:
        return _redirect(f"Klaida: {e}", False)

async def _test_connection(env, settings, name):
    boxes = await get_mailboxes(env, settings, only_enabled=False)
    box = next((item for item in boxes if item["name"] == name), None)
    if box is None:
        return False, f"Dėžutė {name} nerasta."
    if box["error"]:
        return False, f"{name}: {box['error']}"
 
    connection = None
    try:
        connection = await connect_mailbox(env, box)
        status, data = connection.select("INBOX", readonly=True)
        count = data[0].decode() if status == "OK" else "?"
        junk, sent = find_folders(connection)
        return True, (
            f"{name}: prisijungta. INBOX: {count} laiškų. "
            f"Spam: {'rastas' if junk else 'NERASTAS'}. "
            f"Išsiųsti: {'rastas' if sent else 'NERASTAS'}."
        )
    except Exception as e:
        return False, f"{name}: nepavyko prisijungti ({type(e).__name__}: {e})"
    finally:
        if connection is not None:
            try:
                connection.logout()
            except Exception:
                pass

def _box_block(box, saved):
    name = esc(box["name"])
    checked = " checked" if box["enabled"] else ""
    status = ('<span class="ok">Išsaugotas</span>' if saved
              else '<span class="bad">Neišsaugotas</span>')
 
    if box["provider"] == "gmail":
        placeholder = "Laukelis paliekamas tuščias, jei slaptažodis nekeičiamas" if saved else "xxxx xxxx xxxx xxxx"
        login = f"""
      <label>Programos slaptažodis {status}
        <input type="password" name="password:{name}" autocomplete="new-password" placeholder="{placeholder}">
      </label>
      <small>Susikurti: <a href="https://myaccount.google.com/apppasswords" target="_blank" rel="noopener">myaccount.google.com/apppasswords</a> (reikia įjungto 2 žingsnių patvirtinimo)</small>"""
    else:
        login = f"""
      <p>Microsoft prisijungimas: {status}</p>
      <a class="button" href="/oauth/start?name={quote(box['name'])}">Prisijungti su Microsoft</a>"""
 
    return f"""
    <fieldset>
      <legend>{name} · {provider_labels[box['provider']]}</legend>
      <label class="inline"><input type="checkbox" name="enabled:{name}"{checked}> Tikrinti šią dėžutę</label>
      {login}
      <div>
        <button type="submit" name="action" value="test:{name}" class="secondary">Patikrinti ryšį</button>
        <button type="submit" name="action" value="delete:{name}" class="danger" formnovalidate>Ištrinti</button>
      </div>
    </fieldset>"""

async def _render(request, env):
    settings = await load_settings(env)
 
    query = parse_qs(urlparse(request.url).query)
    message = (query.get("msg") or [""])[0]
    kind = "error" if (query.get("kind") or ["ok"])[0] == "error" else "ok"
    message_html = f'<div class="msg {kind}">{esc(message)}</div>' if message else ""
 
    from_options = ['<option value="">— nepasirinkta —</option>']
    for box in settings["mailboxes"]:
        selected = " selected" if box["name"] == settings["summary_from"] else ""
        from_options.append(
            f'<option value="{esc(box["name"])}"{selected}>{esc(box["email"])}</option>'
        )
 
    blocks = []
    for box in settings["mailboxes"]:
        blocks.append(_box_block(box, await has_credential(env, box)))
    boxes_html = "".join(blocks) or "<p><small>Dėžučių dar nėra.</small></p>"
 
    provider_options = "".join(
        f'<option value="{p}">{provider_labels[p]}</option>' for p in providers
    )
 
    page = f"""<!doctype html>
<html lang="lt">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Pašto dėžučių nustatymai dėl suvestinių siuntimo</title>
<style>{css}</style>
</head>
<body>
<h1>Pašto dėžučių nustatymai</h1>
<p><a href="/settings/guide" download>Atsisiųsti instrukciją</a></p>
{message_html}
<form method="post" action="{page_path}">
 
  <fieldset>
    <legend>Bendri nustatymai</legend>
    <label>Už kokį dienų periodą ieškoti laiškų
      <input type="number" name="days_back" min="1" max="60" value="{esc(settings['days_back'])}" required>
    </label>
    <label>Kuri pašto dėžutė gaus suvestinę?
      <input type="email" name="summary_to" value="{esc(settings['summary_to'])}" required>
    </label>
    <label>Iš kurios pašto dėžutės siųsti suvestinę?
      <select name="summary_from">{''.join(from_options)}</select>
    </label>
    <label>Kurie pašto adresai svarbūs (VIP)?
      <textarea name="vip_senders" placeholder="Po vieną pašto adresą eilutėje">{esc(chr(10).join(settings['vip_senders']))}</textarea>
      <small>Jų laiškai visada laikomi svarbiais, net jei atrodo kaip reklama.</small>
    </label>
    <label>Ignoruojami pašto adresai
      <textarea name="ignore_senders" placeholder="Po vieną pašto adresą eilutėje">{esc(chr(10).join(settings['ignore_senders']))}</textarea>
      <small>Jų laiškai į suvestinę nepatenka.</small>
    </label>
    <button type="submit" name="action" value="save">Išsaugoti</button>
  </fieldset>
 
  <h2>Pašto dėžutės</h2>
  {boxes_html}
 
  <fieldset>
    <legend>Pridėti dėžutę</legend>
    <label>El. paštas
      <input type="email" name="new_email">
    </label>
    <label>Pašto dėžutės tiekėjas
      <select name="new_provider">{provider_options}</select>
      <small>Nuo tiekėjo priklauso prisijungimo būdas: Gmail – programos slaptažodis, Outlook – mygtukas „Prisijungti su Microsoft“.</small>
    </label>
    <label>Gmail programos slaptažodis (Skirtas tik Gmail tiekėjui. Tai ne prisijungimo prie Gmail slaptažodis.)
      <input type="password" name="new_password" autocomplete="new-password">
      <small>16 raidžių slaptažodis be tarpų. Sugeneruojama per čia: <a href="https://myaccount.google.com/apppasswords" target="_blank" rel="noopener">myaccount.google.com/apppasswords</a>.</small>
    </label>
    <button type="submit" name="action" value="add" class="secondary">Pridėti dėžutę</button>
  </fieldset>
 
  <button type="submit" name="action" value="save">Išsaugoti</button>
</form>
</body>
</html>"""
 
    return Response(page, headers=_headers())