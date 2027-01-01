"""Read recent inbox emails from Gmail. Read-only.

Gmail is asked for ids first. Only emails from allowed senders are then opened, so the
content of every other email never reaches aret.
"""

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from app.emails import Email, parse_gmail
from app.filter import CONGRATULATIONS
from app.google_auth import GMAIL, google_call, open_session
from app.privacy import Rules

URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
MAX_COUNTED = 500
MAX_OPENED = 100
MAX_LEADS = 20


@dataclass(frozen=True)
class Inbox:
    total: int
    emails: list[Email]
    note: str | None = None


def read_inbox(days: int, rules: Rules, session=None) -> Inbox:
    session = session or open_session(GMAIL)[0]
    search = f"in:inbox newer_than:{days}d"
    total = len(_find(session, search))
    if not rules.trusted_email_senders():
        return Inbox(total, [], "No email senders are allowed yet. Add some in Settings.")

    # { } means "any of these" in a Gmail search.
    allowed = " ".join(f"from:{entry}" for entry in rules.trusted_email_senders())
    ids = _find(session, f"{search} {{{allowed}}}")
    with ThreadPoolExecutor(5) as pool:  # five at a time
        emails = list(pool.map(lambda i: _open(session, i), ids[:MAX_OPENED]))
    note = None
    if len(ids) > MAX_OPENED:
        note = f"Only the newest {MAX_OPENED} of {len(ids)} allowed emails were checked. Choose fewer days."
    return Inbox(max(total, len(ids)), emails, note)


def read_leads(days: int, rules: Rules, session=None) -> list[Email]:
    """Emails from other senders whose subject mentions an opportunity.

    Asks Gmail for the sender and subject only, so the text of these emails is never read.
    """
    session = session or open_session(GMAIL)[0]
    words = CONGRATULATIONS + rules.internship_words + rules.award_words
    # Keep letters and digits only, so a word cannot change the meaning of the search.
    plain = [" ".join(re.sub(r"[^\w]", " ", word).split()) for word in words]
    subjects = " ".join(f'subject:"{word}"' for word in plain if word)
    others = " ".join(f"-from:{entry}" for entry in rules.trusted_email_senders())
    ids = _find(session, f"in:inbox newer_than:{days}d {{{subjects}}} {others}".strip())[:MAX_LEADS]
    params = {"format": "metadata", "metadataHeaders": ["From", "Subject"]}
    with ThreadPoolExecutor(5) as pool:
        return list(pool.map(lambda i: parse_gmail(google_call(session, "GET", f"{URL}/{i}", params=params)), ids))


def _find(session, search: str) -> list[str]:
    params = {"q": search, "maxResults": MAX_COUNTED}
    return [m["id"] for m in google_call(session, "GET", URL, params=params).get("messages", [])]


def _open(session, email_id: str) -> Email:
    # "full" gives the text but only a reference to each attachment.
    return parse_gmail(google_call(session, "GET", f"{URL}/{email_id}", params={"format": "full"}))
