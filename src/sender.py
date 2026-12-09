
import base64
import smtplib
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from config import get_mailboxes, load_settings
 
from_name = "Pašto suvestinė"
local_host_name = "localhost"
personal_ms_domains = ("outlook.com", "hotmail.com", "live.com", "msn.com")
 
def _smtp_host(box):
    if box["provider"] == "gmail":
        return "smtp.gmail.com", 465
    domain = box["email"].rsplit("@", 1)[-1]
    if domain in personal_ms_domains:
        return "smtp-mail.outlook.com", 587
    return "smtp.office365.com", 587
 
def _build_message(box, to_address, subject, body, html):
    message = EmailMessage()
    message["From"] = formataddr((from_name, box["email"]))
    message["To"] = to_address
    message["Subject"] = subject
    message["Date"] = formatdate(localtime=False)
    message["Message-ID"] = make_msgid(domain=box["email"].rsplit("@", 1)[-1])
    message["X-Email-MCP"] = "summary"
    message.set_content(body)
    if html:
        message.add_alternative(html, subtype="html")
    return message
 
def _xoauth2(server, email_address, access_token):
    auth_string = f"user={email_address}\x01auth=Bearer {access_token}\x01\x01"
    encoded = base64.b64encode(auth_string.encode("utf-8")).decode("ascii")
    code, response = server.docmd("AUTH", f"XOAUTH2 {encoded}")
    if code == 334:
        code, response = server.docmd("")
    if code != 235:
        raise RuntimeError(f"SMTP XOAUTH2 failed: {code} {response.decode(errors='replace')}")
 
async def send_summary(env, subject, body, html=None):
    settings = await load_settings(env)
 
    to_address = settings["summary_to"]
    if not to_address:
        raise RuntimeError("summary_to is not set in /settings")
    if not settings["summary_from"]:
        raise RuntimeError("summary_from is not set in /settings")
 
    boxes = await get_mailboxes(env, settings, only_enabled=False)
    box = next((b for b in boxes if b["name"] == settings["summary_from"]), None)
    if box is None:
        raise RuntimeError(f"Mailbox {settings['summary_from']} not found")
    if box["error"]:
        raise RuntimeError(f"{box['name']}: {box['error']}")
 
    message = _build_message(box, to_address, subject, body, html)
    host, port = _smtp_host(box)
 
    if box["provider"] == "gmail":
        server = smtplib.SMTP_SSL(host, port, local_hostname=local_host_name)
        try:
            server.login(box["email"], box["password"])
            server.send_message(message)
        finally:
            _quit(server)
    else:
        from ms_oauth import get_access_token
        token = await get_access_token(env, box["name"])
        server = smtplib.SMTP(host, port, local_hostname=local_host_name)
        try:
            server.ehlo()
            server.starttls()
            server.ehlo()
            _xoauth2(server, box["email"], token)
            server.send_message(message)
        finally:
            _quit(server)
 
    return f"Summary sent to {to_address} from {box['email']}."
 
def _quit(server):
    try:
        server.quit()
    except Exception:
        pass
