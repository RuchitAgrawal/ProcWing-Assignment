import imaplib
import os
import re
import smtplib
import ssl
from datetime import datetime, timezone
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import formatdate, parseaddr
from html.parser import HTMLParser

from .replies import clean


class Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.value = ""
        self.ignore = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script", "blockquote"):
            self.ignore += 1
        if tag in ("br", "p", "div"):
            self.value += "\n"

    def handle_endtag(self, tag):
        if tag in ("style", "script", "blockquote"):
            self.ignore = max(0, self.ignore - 1)

    def handle_data(self, data):
        if not self.ignore:
            self.value += data


def parse(raw, uid, when):
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    part = msg.get_body(preferencelist=("plain", "html"))
    try:
        body = part.get_content() if part else ""
    except (LookupError, UnicodeError):
        body = ""
    if part and part.get_content_type() == "text/html":
        parser = Text()
        parser.feed(body)
        body = parser.value
    return {
        "mid": str(msg["Message-ID"] or uid),
        "sender": parseaddr(str(msg["From"] or ""))[1].lower(),
        "subject": str(msg["Subject"] or "")[:500],
        "body": clean(body[:16000])[:6000],
        "refs": re.findall(
            r"<[^>]+>", str(msg["References"] or "") + " " + str(msg["In-Reply-To"] or "")
        ),
        "received": when,
    }


def send(item):
    msg = EmailMessage()
    user = os.environ["MAIL_USER"]
    msg["From"] = user
    msg["To"] = item["recipient"]
    msg["Message-ID"] = item["message_id"]
    msg["Subject"] = item["subject"]
    msg["Date"] = formatdate(localtime=True)
    msg.set_content(item["body"])
    port = int(os.getenv("SMTP_PORT", "465"))
    ctx = ssl.create_default_context()
    host = os.environ["SMTP_HOST"]
    implicit = os.getenv("SMTP_SECURITY", "ssl" if port == 465 else "starttls") == "ssl"
    server = (
        smtplib.SMTP_SSL(host, port, context=ctx, timeout=12)
        if implicit
        else smtplib.SMTP(host, port, timeout=12)
    )
    try:
        if not implicit:
            server.starttls(context=ctx)
        server.login(os.getenv("MAIL_LOGIN") or user, os.environ["MAIL_PASSWORD"])
        server.send_message(msg)
    finally:
        server.close()


def literal(imap, uid, query):
    status, parts = imap.uid("fetch", uid, query)
    if status == "OK":
        for part in parts:
            if isinstance(part, tuple):
                return part
    raise OSError("Missing IMAP message section")


def read_message(imap, uid, key, when, size, headers):
    if size <= 12_000_000:
        return parse(literal(imap, uid, "(BODY.PEEK[])")[1], key, when)

    # Request the text part directly so attachment size and order do not matter.
    def find_text(section, depth):
        if depth > 5:
            return None
        for index in range(1, 17):
            name = section + str(index)
            try:
                _, mime = literal(imap, uid, f"(BODY.PEEK[{name}.MIME])")
            except (OSError, imaplib.IMAP4.error):
                return None
            part = BytesParser(policy=policy.default).parsebytes(mime)
            if part.get_content_disposition() == "attachment":
                continue
            if part.get_content_maintype() == "multipart":
                result = find_text(name + ".", depth + 1)
                if result:
                    return result
            if part.get_content_type() in ("text/plain", "text/html"):
                _, body = literal(imap, uid, f"(BODY.PEEK[{name}]<0.65536>)")
                return mime.rstrip() + b"\r\n\r\n" + body
        return None

    text = find_text("", 0)
    if text:
        return parse(headers.rstrip() + b"\r\n" + text, key, when)
    return parse(literal(imap, uid, "(BODY.PEEK[]<0.262144>)")[1], key, when)


def fetch(since, senders, threads, cursor):
    with imaplib.IMAP4_SSL(
        os.environ["IMAP_HOST"], int(os.getenv("IMAP_PORT", "993")), timeout=12
    ) as imap:
        imap.login(os.getenv("MAIL_LOGIN") or os.environ["MAIL_USER"], os.environ["MAIL_PASSWORD"])
        if imap.select("INBOX", readonly=True)[0] != "OK":
            raise OSError("Cannot select inbox")
        validity = imap.response("UIDVALIDITY")[1][0].decode()
        last = cursor["last_uid"] if cursor and cursor["validity"] == validity else 0
        day = datetime.fromtimestamp(since - 86400, timezone.utc).strftime("%d-%b-%Y")
        query = ("UID", f"{last + 1}:*") if last else ("SINCE", day)
        status, ids = imap.uid("search", None, *query)
        if status != "OK":
            raise OSError("Inbox search failed")
        for uid in sorted(ids[0].split(), key=int):
            if int(uid) <= last:
                continue
            header, raw = literal(
                imap,
                uid,
                "(INTERNALDATE RFC822.SIZE BODY.PEEK[HEADER.FIELDS (MESSAGE-ID FROM SUBJECT IN-REPLY-TO REFERENCES)])",
            )
            stamp = re.search(rb'INTERNALDATE "([^"]+)"', header)
            when = (
                datetime.strptime(stamp[1].decode(), "%d-%b-%Y %H:%M:%S %z").timestamp()
                if stamp
                else datetime.now().timestamp()
            )
            key = f"uid:{validity}:{uid.decode()}"
            info = parse(raw, key, when)
            size = re.search(rb"RFC822.SIZE (\d+)", header)
            message = None
            if when >= int(since) and (
                info["sender"] in senders or threads.intersection(info["refs"])
            ):
                if info["sender"] != os.environ["MAIL_USER"].lower():
                    message = read_message(imap, uid, key, when, int(size[1]) if size else 0, raw)
            yield validity, int(uid), message
