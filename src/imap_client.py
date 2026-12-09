import imaplib as IM
import email.policy
import re
import datetime as dt
import base64, quopri, html
from email.header import decode_header, make_header

fetch_chunk = 200
text_limit = 2000
BULK_text_limit = 300

def find_folders(connection):

    typ, labels = connection.list()

    junk_label = None
    sent_label = None

    for label in labels:
        decoded_label = label.decode()
        if "\\Junk" in decoded_label:
            junk_split = decoded_label.split(' "/" ')
            junk_label = junk_split[-1]
        if "\\Sent" in decoded_label:
            sent_split = decoded_label.split(' "/" ')
            sent_label = sent_split[-1]

    return junk_label, sent_label

def make_since_date(days_back):
    checking_period: str = (dt.datetime.now() - dt.timedelta(days_back)).strftime("%d-%b-%Y")

    return checking_period

def _group_fetch(fetched_emails_bytes):
    groups = {}
    current = None
    for item in fetched_emails_bytes:
        if item is None:
            continue

        head = item[0] if isinstance(item, tuple) else item
        first_desc_word = head.split(b" ", 1)[0]
        starts_message = first_desc_word.isdigit() and not head.startswith((b")", b" "))

        if starts_message:
            current = first_desc_word
            groups.setdefault(current, []).append(item)
        elif current is not None:
            groups[current].append(item)
    
    return groups

def _fetch_grouped(connection, nums, query):
    groups = {}
    for start in range(0, len(nums), fetch_chunk):
        part = nums[start:start + fetch_chunk]
        typ, data = connection.fetch(b",".join(part), query)
        for num, pieces in _group_fetch(data).items():
            groups.setdefault(num, []).extend(pieces)
    return groups

def _literal(group):
    for item in group or []:
        if isinstance(item, tuple):
            return item[1]
    return None

def _heads(group):
    return b"".join(item[0] if isinstance(item, tuple) else item for item in group or [])

def get_replied_ids(connection, sent_folder, since_date):
    replied_ids = set()

    connection.select(mailbox=sent_folder, readonly=True)
    typ, search_data = connection.search(None, f'SENTSINCE {since_date}')
    nums = search_data[0].split()

    groups = _fetch_grouped(connection, nums, "(BODY.PEEK[HEADER.FIELDS (IN-REPLY-TO REFERENCES)])")

    for group in groups.values():
        literal = _literal(group)
        if literal is None:
            continue

        parsed_data = email.message_from_bytes(literal, policy=email.policy.default)

        for sent_email_sections in ["In-Reply-To", "References"]:
            header_transfer = parsed_data.get(sent_email_sections, "")
            all_message_ids = re.findall(r'<[^>]+>', header_transfer)
            replied_ids.update(all_message_ids)

    return replied_ids

def parse_structure(text):
    parsed_text = re.findall(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+', text)

    root = []
    stack = [root]

    for text_part in parsed_text:
        if text_part == "(":
            new_list = []
            stack[-1].append(new_list)
            stack.append(new_list)
        elif text_part == ")":
            stack.pop()
        else:
            if text_part.startswith('"'):
                value = text_part[1:-1]
            elif text_part == "NIL":
                value = None
            else:
                value = text_part
            stack[-1].append(value)

    return root

def get_param(params, key):
    if params is None:
        return None
    else:
        for index in range(0, len(params), 2):
            if params[index].upper() == key:
                return params[index + 1]

    return None

def decode_name(name):
    if name is None:
        return None
    else:
        decoded_name = decode_header(name)
        header_instance = str(make_header(decoded_name))

        return header_instance

def walk_parts(part, number, found):
    if isinstance(part[0], list):
        for counter, inner_part in enumerate(part, start=1):
            if not isinstance(inner_part, list):
                break

            inner_number = None
            if number == "":
                inner_number = str(counter)
            else:
                inner_number = f"{number}.{counter}"

            walk_parts(inner_part, inner_number, found)

    else:
        if number == "":
            number = "1"

        part_type = part[0].upper()
        part_subtype = part[1].upper()

        if part_type == "MESSAGE" and part_subtype == "RFC822":
            found["attachments"].append("(Persiųstas laiškas)")
            return

        if part_type == "TEXT":
            disp_index = 9
        else:
            disp_index = 8

        disposition = None
        if len(part) > disp_index:
            disposition = part[disp_index]

        disp_type = ""
        name = None

        if disposition is not None:
            disp_type = disposition[0].upper()
            name = get_param(disposition[1], "FILENAME")

        if name is None:
            name = get_param(part[2], "NAME")

        if part_type == "TEXT" and part_subtype in ["PLAIN", "HTML"] and disp_type != "ATTACHMENT":
            key = part_subtype.lower()

            if found[key] is None:
                found[key] = {"number": number, "encoding": part[5].upper(), "charset": get_param(part[2], "CHARSET")}
        else:
            if name is None:
                found["attachments"].append("(be pavadinimo)")
            else:
                found["attachments"].append(decode_name(name))

def decode_part(raw, encoding, charset):
    raw_decoded = None

    if encoding == "BASE64":
        raw_decoded = base64.b64decode(raw)
    elif encoding == "QUOTED-PRINTABLE":
        raw_decoded = quopri.decodestring(raw)
    else:
        raw_decoded = raw

    if charset is None:
        charset = "utf-8"

    try:
        return raw_decoded.decode(charset, errors="replace")
    except LookupError:
        return raw_decoded.decode("utf-8", errors="replace")

def html_to_text(html_text):
    cleaned = re.sub(r'<!--.*?-->', " ", html_text, flags=re.DOTALL)

    cleaned = re.sub(r'<(head|style|script)[^>]*>.*?</\1>', " ", cleaned, flags=re.DOTALL | re.IGNORECASE)
    cleaned = re.sub(r'<[^>]+>', " ", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = re.sub(r'[\u034f\u00ad\u200b-\u200f\u2060\ufeff]', "", cleaned)
    cleaned = re.sub(r'\s+', " ", cleaned)
    cleaned = cleaned.strip()

    return cleaned

def _read_structure(group):
    if not group or any(isinstance(item, tuple) for item in group):
        return None
    try:
        decoded_raw = b"".join(group).decode("utf-8", errors="replace")
        parsed = parse_structure(decoded_raw)
        found = {"plain": None, "html": None, "attachments": []}
        walk_parts(parsed[1][1], "", found)
    except Exception:
        return None

    if found["html"] is not None:
        return found["html"], True, found["attachments"]
    return found["plain"], False, found["attachments"]

def get_candidates(connection, folder, since_date, replied_ids):
    candidates = []

    connection.select(mailbox=folder, readonly=True)

    typ, search_data = connection.search(None, f'SINCE {since_date}')
    nums = search_data[0].split()

    headers = _fetch_grouped(
        connection, nums,
        "(FLAGS BODY.PEEK[HEADER.FIELDS (MESSAGE-ID FROM SUBJECT DATE LIST-UNSUBSCRIBE)])",
    )

    for num in nums:
        group = headers.get(num)
        if not group:
            continue

        flags = IM.ParseFlags(_heads(group))
        parsed_data = email.message_from_bytes(_literal(group) or b"", policy=email.policy.default)

        message_id = parsed_data.get("Message-ID")
        if message_id is not None:
            message_id = message_id.strip()

        bulk = parsed_data.get("List-Unsubscribe") is not None

        if b"\\Seen" not in flags:
            status = "Unread"
        elif b"\\Answered" not in flags and message_id not in replied_ids:
            status = "Opened, not answered"
        else:
            continue

        candidates.append({"folder": folder, "number": num, "status": status, "message_id": message_id,
                           "from": parsed_data.get("From"), "subject": parsed_data.get("Subject"),
                           "date": parsed_data.get("Date"), "text": "", "attachments": [], "bulk": bulk})

    if not candidates:
        return candidates

    structures = _fetch_grouped(connection, [c["number"] for c in candidates], "(BODYSTRUCTURE)")

    by_section = {}
    for candidate in candidates:
        result = _read_structure(structures.get(candidate["number"]))
        if result is None:
            candidate["text"] = "Couldn't read email structure."
            continue
        chosen, is_html, attachments = result
        candidate["attachments"] = attachments
        if chosen is not None:
            candidate["_chosen"] = chosen
            candidate["_is_html"] = is_html
            by_section.setdefault(chosen["number"], []).append(candidate)

    for section, items in by_section.items():
        bodies = _fetch_grouped(connection, [c["number"] for c in items], f"(BODY.PEEK[{section}])")
        for candidate in items:
            chosen = candidate.pop("_chosen")
            is_html = candidate.pop("_is_html")
            raw = _literal(bodies.get(candidate["number"])) or b""
            text = decode_part(raw, chosen["encoding"], chosen["charset"])
            if is_html:
                text = html_to_text(text)
            limit = BULK_text_limit if candidate["bulk"] else text_limit
            candidate["text"] = text[:limit]

    for candidate in candidates:
        candidate["number"] = candidate["number"].decode()

    return candidates

async def connect_mailbox(env, box):
    connection = IM.IMAP4_SSL(box["host"], box["port"])
    if box["provider"] == "gmail":
        connection.login(box["email"], box["password"])
    else:
        from ms_oauth import get_access_token
        token = await get_access_token(env, box["name"])
        auth_string = f"user={box['email']}\x01auth=Bearer {token}\x01\x01"
        connection.authenticate("XOAUTH2", lambda _: auth_string.encode())
    return connection