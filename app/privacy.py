"""The privacy gate. Everything passes through here before any API call.

The gate works in two halves:
1. apply_privacy() is the only code that can create a CleanMessage.
2. summarise.py refuses to send anything that is not a CleanMessage.

If the rules file is missing or wrong we raise an error, so a mistake
blocks everything instead of letting everything through.
"""

import re
import unicodedata
from dataclasses import InitVar, dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints, ValidationError

from app.emails import Email
from app.parser import Chat

CONFIG = Path(__file__).parent.parent / "config"
RULES_PATH = CONFIG / "rules.json"  # for the invented samples
MY_RULES_PATH = CONFIG / "my_rules.json"  # for your own chats; ignored by git

NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
# "school.org", "@school.org" or "office@school.org". Nothing else, so an entry can be
# used safely in a Gmail search.
AddressOrDomain = Annotated[
    str,
    StringConstraints(strip_whitespace=True, to_lower=True, pattern=r"^([\w.+%-]+@|@)?[\w-]+(\.[\w-]+)+$"),
]


class RulesError(Exception):
    """A rules file is missing or wrong."""


class Rules(BaseModel):
    # "forbid" turns a misspelt setting into an error instead of ignoring it.
    model_config = ConfigDict(extra="forbid")

    my_name: NonBlank
    allowed_chats: list[NonBlank]
    blocked_senders: list[NonBlank]
    blocked_terms: list[NonBlank]
    priority_senders: list[NonBlank]
    keywords: list[NonBlank]
    export_folder: NonBlank = "~/Downloads"  # where aret looks for your exported chats
    allowed_email_senders: list[AddressOrDomain] = []  # empty means no email gets through
    important_email_senders: list[AddressOrDomain] = []  # allowed too, and always flagged
    internship_words: list[NonBlank] = [
        "internship", "internships", "intern", "interns", "industrial attachment", "graduate trainee", "traineeship",
    ]
    award_words: list[NonBlank] = ["award", "awards", "awarded", "scholarship", "scholarships", "bursary"]

    def trusted_email_senders(self) -> list[str]:
        return self.allowed_email_senders + self.important_email_senders


def load_rules(path: Path = RULES_PATH) -> Rules:
    try:
        return Rules.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValidationError):
        raise RulesError(
            f"config/{path.name} is missing or has a mistake, so nothing was processed."
        ) from None


_GATE_KEY = object()


@dataclass(frozen=True)
class CleanMessage:
    """A message that passed the gate. Only apply_privacy() holds the key."""

    id: int
    timestamp: datetime
    sender: str
    text: str
    gate_key: InitVar[object]

    def __post_init__(self, gate_key):
        if gate_key is not _GATE_KEY:
            raise PermissionError("Only the privacy layer can create a CleanMessage.")


@dataclass(frozen=True)
class PrivacyResult:
    messages: list[CleanMessage]
    blocked: int
    chat_allowed: bool


def apply_privacy(chat: Chat, rules: Rules) -> PrivacyResult:
    if not name_in(chat.name, rules.allowed_chats):
        return PrivacyResult([], blocked=len(chat.messages), chat_allowed=False)

    clean = [
        CleanMessage(m.id, m.timestamp, m.sender, m.text, _GATE_KEY)
        for m in chat.messages
        if not name_in(m.sender, rules.blocked_senders)
        and not has_blocked_term(m.text, rules)
    ]
    return PrivacyResult(clean, blocked=len(chat.messages) - len(clean), chat_allowed=True)


@dataclass(frozen=True)
class CleanEmail:
    """An email that passed the gate, with addresses and phone numbers removed."""

    id: str
    received: datetime | None
    sender: str
    subject: str
    body: str
    link: str | None
    important_sender: str | None  # the rule that matched, not the address
    gate_key: InitVar[object]

    def __post_init__(self, gate_key):
        if gate_key is not _GATE_KEY:
            raise PermissionError("Only the privacy layer can create a CleanEmail.")


@dataclass(frozen=True)
class EmailPrivacyResult:
    emails: list[CleanEmail]
    blocked: int


def apply_email_privacy(emails: list[Email], rules: Rules) -> EmailPrivacyResult:
    clean = [
        CleanEmail(
            e.id, e.received, redact(e.sender_name), redact(e.subject), redact(e.body), e.link,
            next((s for s in rules.important_email_senders if address_in(e.sender_address, [s])), None),
            _GATE_KEY,
        )
        for e in emails
        if address_in(e.sender_address, rules.trusted_email_senders()) and not is_blocked_email(e, rules)
    ]
    return EmailPrivacyResult(clean, blocked=len(emails) - len(clean))


def is_blocked_email(e: Email, rules: Rules) -> bool:
    return (
        address_in(e.sender_address, rules.blocked_senders)
        or name_in(e.sender_name, rules.blocked_senders)
        or has_blocked_term(f"{e.sender_name}\n{e.subject}\n{e.body}", rules)
    )


def address_in(address: str, entries: list[str]) -> bool:
    """Match a full address, or the exact domain after the @. Subdomains do not count."""
    address = _simplify(address)
    domain = address.rpartition("@")[2]
    wanted = {_simplify(e).removeprefix("@") for e in entries}
    return bool(domain) and (address in wanted or domain in wanted)


EMAIL_ADDRESS = re.compile(r"[\w.+%-]+@[\w-]+(?:\.[\w-]+)+")
# A run of digits with phone punctuation between them. Dates look similar, so check after.
NUMBER_RUN = re.compile(r"(?<![\w/])\+?\(?\d(?:[\d .()\-\u00a0]{5,}\d)(?![\w/])")
DATE_LIKE = re.compile(
    r"(?:19|20)\d\d-\d\d-\d\d(?: \d\d?)?|\d\d?[.-]\d\d?[.-](?:19|20)\d\d(?: \d\d?)?|(?:19|20)\d\d ?- ?(?:19|20)\d\d"
)


def redact(text: str) -> str:
    """Replace email addresses and phone numbers."""

    def number(match):
        run = match[0]
        enough_digits = sum(c.isdigit() for c in run) >= 7
        return "[phone]" if enough_digits and not DATE_LIKE.fullmatch(run) else run

    return NUMBER_RUN.sub(number, EMAIL_ADDRESS.sub("[email]", text))


def has_blocked_term(text: str, rules: Rules) -> bool:
    return contains_any(text, rules.blocked_terms)


def name_in(name: str, names: list[str]) -> bool:
    return _simplify_name(name) in {_simplify_name(n) for n in names}


def contains_any(text: str, terms: list[str]) -> bool:
    """True if any term appears as whole words, ignoring case."""
    text = _simplify(text)
    # (?<!\w) and (?!\w) mean "no letter or digit touching", so PIN skips "shopping".
    return any(re.search(rf"(?<!\w){re.escape(_simplify(t))}(?!\w)", text) for t in terms)


def _simplify(text: str) -> str:
    """Make look-alike text equal: case, spacing, wide letters, invisible characters."""
    text = unicodedata.normalize("NFKC", text)
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    return " ".join(text.casefold().split())


def _simplify_name(name: str) -> str:
    # WhatsApp puts "~" before names that are not in your contacts.
    return _simplify(name).lstrip("~ ")
