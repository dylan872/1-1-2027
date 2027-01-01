"""Turn an email into plain sender, subject, body and date. Attachments are ignored.

Emails arrive as .eml files (samples) or from Gmail. Both become the same Email.
"""

import re
from base64 import urlsafe_b64decode
from dataclasses import dataclass
from datetime import datetime
from email import message_from_bytes, policy
from email.utils import getaddresses, parsedate_to_datetime
from html.parser import HTMLParser


@dataclass(frozen=True)
class Email:
    id: str
    sender_name: str
    sender_address: str
    subject: str
    body: str
    received: datetime | None  # this computer's time
    link: str | None = None


def parse_eml(data: bytes, email_id: str) -> Email:
    message = message_from_bytes(data, policy=policy.default)
    name, address = _sender([str(h) for h in message.get_all("From", [])])
    part = message.get_body(preferencelist=("plain", "html"))  # skips attachments
    body = ""
    if part:
        try:
            body = part.get_content()
        except (LookupError, ValueError):  # unknown or broken text encoding
            body = part.get_payload(decode=True).decode("utf-8", "replace")
        if part.get_content_type() == "text/html":
            body = html_to_text(body)
    try:
        received = _local(parsedate_to_datetime(str(message["Date"])))
    except (TypeError, ValueError):
        received = None
    return Email(email_id, name, address, _one_line(str(message["Subject"] or "")), _tidy(body), received)


def parse_gmail(message: dict) -> Email:
    payload = message["payload"]
    headers = payload.get("headers", [])
    values = lambda wanted: [h["value"] for h in headers if h["name"].lower() == wanted]  # noqa: E731
    name, address = _sender(values("from"))
    body = _gmail_text(payload, "text/plain") or html_to_text(_gmail_text(payload, "text/html"))
    return Email(
        message["id"], name, address, _one_line("".join(values("subject")[:1])), _tidy(body),
        datetime.fromtimestamp(int(message["internalDate"]) / 1000),
        f"https://mail.google.com/mail/#all/{message['id']}",
    )


def _gmail_text(part: dict, wanted: str) -> str:
    """Join every text part of one type. Parts with a file name are attachments."""
    if part.get("filename"):
        return ""
    if part.get("mimeType") == wanted:
        data = part.get("body", {}).get("data", "")
        return urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
    return "\n".join(filter(None, (_gmail_text(p, wanted) for p in part.get("parts", []))))


def _sender(from_headers: list[str]) -> tuple[str, str]:
    """An email should have exactly one sender. Anything else gets no address, so it is blocked."""
    senders = getaddresses(from_headers)
    if len(senders) != 1 or "@" not in senders[0][1]:
        return "", ""
    name, address = senders[0]
    return _one_line(name) or address, address


def _local(when: datetime) -> datetime:
    return when.astimezone().replace(tzinfo=None)


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _tidy(text: str) -> str:
    lines = [line.strip() for line in text.replace("\r\n", "\n").split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


class _TextOnly(HTMLParser):
    HIDDEN = {"script", "style", "head", "title"}
    NEW_LINE = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "blockquote"}

    def __init__(self):
        super().__init__()
        self.text, self.hidden = [], 0

    def handle_starttag(self, tag, attrs):
        self.hidden += tag in self.HIDDEN
        if tag in self.NEW_LINE:
            self.text.append("\n")

    def handle_endtag(self, tag):
        if tag in self.HIDDEN and self.hidden:
            self.hidden -= 1
        if tag in self.NEW_LINE:
            self.text.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.text.append(data)


def html_to_text(html: str) -> str:
    parser = _TextOnly()
    parser.feed(html)
    parser.close()
    return "".join(parser.text)
