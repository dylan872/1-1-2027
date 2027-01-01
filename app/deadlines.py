"""Checks a deadline Claude found, for both chats and email."""

from datetime import datetime


def checked_deadline(quote: str | None, deadline: str | None, text: str) -> datetime | None:
    """Accept a deadline only if its quote is really in the text."""
    words = plain(quote or "")
    if not words or not deadline or words not in plain(text):
        return None
    try:
        when = datetime.fromisoformat(deadline).replace(tzinfo=None)
    except ValueError:
        return None
    if len(deadline) == 10:  # a date without a time means the end of that day
        when = when.replace(hour=23, minute=59)
    return when


def plain(text: str) -> str:
    return " ".join(text.casefold().split())
