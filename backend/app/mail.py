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


def fetch(known, since, senders):
    with imaplib.IMAP4_SSL(
        os.environ["IMAP_HOST"], int(os.getenv("IMAP_PORT", "993")), timeout=12
    ) as imap:
        imap.login(os.getenv("MAIL_LOGIN") or os.environ["MAIL_USER"], os.environ["MAIL_PASSWORD"])
        if imap.select("INBOX", readonly=True)[0] != "OK":
            raise OSError("Cannot select inbox")
        day = datetime.fromtimestamp(since - 86400, timezone.utc).strftime("%d-%b-%Y")
        status, ids = imap.uid("search", None, "SINCE", day)
        if status != "OK":
            raise OSError("Inbox search failed")
        for uid in ids[0].split():
            status, data = imap.uid(
                "fetch",
                uid,
                "(INTERNALDATE BODY.PEEK[HEADER.FIELDS (MESSAGE-ID FROM)] RFC822.SIZE)",
            )
            if status != "OK" or not data or not isinstance(data[0], tuple):
                continue
            header, raw = data[0]
            msg = BytesParser(policy=policy.default).parsebytes(raw)
            sender = parseaddr(str(msg["From"] or ""))[1].lower()
            if sender not in senders:
                continue
            key = "uid:" + uid.decode()
            if str(msg["Message-ID"] or key) in known:
                continue
            stamp = re.search(rb'INTERNALDATE "([^"]+)"', header)
            when = (
                datetime.strptime(stamp[1].decode(), "%d-%b-%Y %H:%M:%S %z").timestamp()
                if stamp
                else datetime.now().timestamp()
            )
            size = re.search(rb"RFC822.SIZE (\d+)", header)
            if when < int(since):
                continue
            if size and int(size[1]) > 12_000_000:
                yield parse(raw, key, when)
                continue
            status, data = imap.uid("fetch", uid, "(BODY.PEEK[])")
            if status == "OK" and data and isinstance(data[0], tuple):
                yield parse(data[0][1], key, when)
