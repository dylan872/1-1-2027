"""Finds a free time for a reminder. Nothing here contacts Google or Claude.

All times are this computer's local time. `busy` is a list of (start, end) pairs.
"""

from datetime import datetime, time, timedelta

LENGTH = timedelta(minutes=15)  # how long a reminder takes up in the calendar
DAY_START, DAY_END = time(8), time(21)
SEARCH = timedelta(days=7)
FURTHEST = timedelta(days=365)

Busy = list[tuple[datetime, datetime]]


def suggest(now: datetime, busy: Busy, deadline: datetime | None = None) -> datetime | None:
    """A free time about a day before the deadline, or tomorrow morning if there is none."""
    earliest = _round_up(now + LENGTH)
    if deadline:
        latest = min(deadline, now + FURTHEST) - LENGTH
        wanted = max(_round_up(latest + LENGTH - timedelta(days=1)), earliest)
    else:
        wanted = datetime.combine(now.date() + timedelta(days=1), time(9))
        latest = wanted + SEARCH
    if latest < earliest:
        return None
    for daytime_only in (True, False):  # use the night only when nothing else is left
        found = _find(wanted, latest, LENGTH, busy, daytime_only) or _find(wanted, earliest, -LENGTH, busy, daytime_only)
        if found:
            return found
    return None


def next_free(wanted: datetime, busy: Busy) -> datetime | None:
    """The first free daytime slot after a time that is taken."""
    return _find(_round_up(wanted), wanted + SEARCH, LENGTH, busy, daytime_only=True)


def is_free(start: datetime, busy: Busy) -> bool:
    return all(start + LENGTH <= begins or start >= ends for begins, ends in busy)


def local(moment: str) -> datetime:
    """Turn a time from Google, which has a time zone, into local time."""
    return datetime.fromisoformat(moment).astimezone().replace(tzinfo=None)


def _find(start: datetime, stop: datetime, step: timedelta, busy: Busy, daytime_only: bool) -> datetime | None:
    slot = start
    while slot <= stop if step > timedelta(0) else slot >= stop:
        if is_free(slot, busy) and (not daytime_only or DAY_START <= slot.time() < DAY_END):
            return slot
        slot += step
    return None


def _round_up(moment: datetime) -> datetime:
    """To the next quarter of an hour."""
    exact = moment.replace(second=0, microsecond=0)
    if exact < moment:
        exact += timedelta(minutes=1)
    return exact + timedelta(minutes=-exact.minute % 15)
