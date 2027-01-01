"""Turn a WhatsApp "Export chat" .txt file into a list of messages.

Only reads text. It makes no decisions about privacy or importance.
"""

import io
import re
import sys
import zipfile
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path


class ChatFormatError(ValueError):
    """The file is not a WhatsApp export we can read."""


@dataclass(frozen=True)
class Message:
    id: int
    timestamp: datetime
    sender: str
    text: str


@dataclass(frozen=True)
class Chat:
    name: str
    messages: list[Message]


DATE = r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2}|\d{4})"
TIME = r"(\d{1,2}):(\d{2})(?::(\d{2}))?(?:\s?([AaPp])\.?[Mm]\.?)?"

# The start of a message. Any line that matches neither continues the one above.
ANDROID = re.compile(rf"{DATE},? {TIME} - (.*)")
IPHONE = re.compile(rf"\[{DATE},? {TIME}\] (.*)")

# Invisible text-direction marks that WhatsApp adds around some text.
INVISIBLE = re.compile("[\u200e\u200f\ufeff]")

MAX_BYTES = 20 * 1024 * 1024

ENCRYPTION_NOTICE = "Messages and calls are end-to-end encrypted"


def parse_chat(text: str, name: str) -> Chat:
    lines = [INVISIBLE.sub("", line.removesuffix("\r")) for line in text.split("\n")]
    starts = [ANDROID.fullmatch(line) or IPHONE.fullmatch(line) for line in lines]
    month_first = _is_month_first([start.groups()[:-1] for start in starts if start])

    messages: list[Message] = []
    current = None  # (timestamp, sender, lines) of the message being read

    def finish_current():
        if current:
            timestamp, sender, body_lines = current
            body = "\n".join(body_lines).strip()
            messages.append(Message(len(messages) + 1, timestamp, sender, body))

    for line, start in zip(lines, starts):
        if not start:
            if current:
                current[2].append(line)
            continue

        finish_current()
        *when, rest = start.groups()
        timestamp = _to_datetime(*when, month_first)
        if timestamp is None:
            raise ChatFormatError(f"Cannot read the date {'/'.join(when[:3])}.")
        sender, colon, body = rest.partition(": ")
        # Notices such as "Bo left" have no "sender: " part.
        if colon and not body.startswith(ENCRYPTION_NOTICE):
            current = (timestamp, sender, [body])
        else:
            current = None

    finish_current()
    if not messages:
        raise ChatFormatError("No WhatsApp messages found in this file.")
    return Chat(name, messages)


def parse_file(path: Path) -> Chat:
    return parse_export(path.name, path.read_bytes())


def parse_export(filename: str, source: bytes | Path) -> Chat:
    """Read an exported .txt or .zip, from memory or from a file. Never writes anything."""
    if filename.lower().endswith(".zip"):
        data = _text_from_zip(io.BytesIO(source) if isinstance(source, bytes) else source)
    elif filename.lower() == "_chat.txt":
        # iPhones use this name for every chat, so it cannot be checked against the rules.
        raise ChatFormatError("Import the .zip itself. Its name says which chat this is.")
    else:
        data = source if isinstance(source, bytes) else source.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ChatFormatError("This file is not UTF-8 text.") from None
    return parse_chat(text, chat_name(filename))


def _text_from_zip(source) -> bytes:
    """Unpack only the chat text, so photos and videos in the .zip are never opened."""
    try:
        with zipfile.ZipFile(source) as archive:
            texts = [f for f in archive.infolist() if f.filename.lower().endswith(".txt")]
            if len(texts) != 1:
                raise ChatFormatError("This .zip should contain exactly one .txt chat.")
            # A tiny .zip can unpack to something enormous, so check first.
            if texts[0].file_size > MAX_BYTES:
                raise ChatFormatError("The chat inside this .zip is too large.")
            return archive.read(texts[0])
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError):
        raise ChatFormatError("This .zip could not be opened.") from None


def chat_name(filename: str) -> str:
    """'WhatsApp Chat with Mum.txt' (Android) or 'WhatsApp Chat - Mum.zip' (iPhone)."""
    name = re.sub(r"\.(txt|zip)$", "", filename, flags=re.IGNORECASE)
    return re.sub(r"^WhatsApp Chat (with|-) ", "", name)


def _is_month_first(dates: list[tuple]) -> bool:
    """Phones write 21 December as 21/12 or 12/21. Decide once for the whole file.

    Read every date both ways and keep the way with fewer problems. If both are equally
    good, choose day first.
    """

    def problems(month_first: bool) -> tuple[int, int]:
        times = [_to_datetime(*d, month_first) for d in dates]
        real = [t for t in times if t]
        impossible = len(times) - len(real)  # such as month 21
        tomorrow = _today() + timedelta(days=1)
        future = sum(t > tomorrow for t in real)
        backwards = sum(later < earlier for earlier, later in zip(real, real[1:]))
        return impossible, future + backwards

    return problems(month_first=True) < problems(month_first=False)


def _today() -> datetime:
    return datetime.now()


def _to_datetime(first, second, year, hour, minute, seconds, am_pm, month_first) -> datetime | None:
    """None means there is no such date."""
    day, month = (second, first) if month_first else (first, second)
    year, hour = int(year), int(hour)
    if year < 100:
        year += 2000
    if am_pm:
        hour = hour % 12 + (12 if am_pm.lower() == "p" else 0)
    try:
        return datetime(year, int(month), int(day), hour, int(minute), int(seconds or 0))
    except ValueError:
        return None


if __name__ == "__main__":  # python -m app.parser "path to a chat"
    sys.stdout.reconfigure(encoding="utf-8")
    chat = parse_file(Path(sys.argv[1]))
    print(f"{chat.name}: {len(chat.messages)} messages\n")
    for m in chat.messages:
        print(f"#{m.id} {m.timestamp:%d %b %H:%M} {m.sender}: {m.text}")
