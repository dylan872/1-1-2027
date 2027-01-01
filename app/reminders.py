"""Reminders, stored as events in a Google Calendar that aret creates."""

from datetime import datetime, timedelta
from urllib.parse import quote
from uuid import uuid4

from app.emails import html_to_text
from app.google_auth import (
    CALENDAR, CALENDARS_URL, FREEBUSY, FREEBUSY_URL, AlreadyThereError, GoogleError, NotConnectedError,
    connection_status, google_call, open_session,
)
from app.privacy import Rules, has_blocked_term
from app.schedule import LENGTH, Busy, is_free, local, next_free

CHUNK = timedelta(days=30)  # Google limits how much it answers at once


class ReminderError(GoogleError):
    """The reminder itself is not usable."""


class ClashError(ReminderError):
    """Something is already at that time. `suggestion` is a free time, if there is one."""

    def __init__(self, suggestion: datetime | None):
        super().__init__("You already have something at that time.")
        self.suggestion = suggestion


class Calendar:
    """The aret calendar. `session` is a signed-in requests session.

    `main_calendar` says if aret may also ask when you are busy in your main calendar.
    """

    def __init__(self, session, calendar_id: str, main_calendar: bool = False):
        self.main_calendar = main_calendar
        self._session = session
        self._events_url = f"{CALENDARS_URL}/{quote(calendar_id, safe='')}/events"

    def add(self, title: str, when: datetime, rules: Rules, details: str = "", allow_clash: bool = False) -> dict:
        title = title.strip()
        if not title:
            raise ReminderError("Give the reminder a title.")
        if has_blocked_term(f"{title}\n{details}", rules):
            raise ReminderError("That reminder contains a blocked term, so it was not sent to Google.")
        body = {
            "id": uuid4().hex,  # our own id, so trying again can never add it twice
            "summary": title,
            "description": details.strip(),
            **_times(when),
            "reminders": {"useDefault": False, "overrides": [{"method": "popup", "minutes": 0}]},
        }
        if not allow_clash:
            self._check_free(when)
        try:
            return _reminder(self._call("POST", self._events_url, json=body))
        except AlreadyThereError:  # the first try worked, but its reply was lost
            return _reminder(self._call("GET", f"{self._events_url}/{body['id']}"))

    def move(self, reminder_id: str, when: datetime, allow_clash: bool = False) -> dict:
        times = _times(when)
        if not allow_clash:
            self._check_free(when, moving=reminder_id)
        url = f"{self._events_url}/{quote(reminder_id, safe='')}"
        return _reminder(self._call("PATCH", url, json=times))

    def busy(self, start: datetime, end: datetime, moving: str | None = None) -> Busy:
        """Taken times between two local times. A reminder being moved does not block itself."""
        window = {"timeMin": start.astimezone().isoformat(), "timeMax": end.astimezone().isoformat()}
        params = {**window, "singleEvents": "true", "maxResults": 2500}
        own = self._call("GET", self._events_url, params=params).get("items", [])
        taken = [
            (local(e["start"]["dateTime"]), local(e["end"]["dateTime"]))
            for e in own if "dateTime" in e["start"] and e["id"] != moving
        ]
        while self.main_calendar and start < end:
            until = min(start + CHUNK, end)
            body = {"timeMin": start.astimezone().isoformat(), "timeMax": until.astimezone().isoformat(), "items": [{"id": "primary"}]}
            answer = self._call("POST", FREEBUSY_URL, json=body)["calendars"]["primary"]
            taken += [(local(b["start"]), local(b["end"])) for b in answer.get("busy", [])]
            start = until
        return taken

    def _check_free(self, when: datetime, moving: str | None = None) -> None:
        start = when.astimezone().replace(tzinfo=None)
        taken = self.busy(start, start + timedelta(days=8), moving)
        if not is_free(start, taken):
            raise ClashError(next_free(start, taken))

    def upcoming(self, days_back: int = 0) -> list[dict]:
        params = {
            "timeMin": (datetime.now().astimezone() - timedelta(days=days_back)).isoformat(),
            "singleEvents": "true",
            "orderBy": "startTime",
            "maxResults": 250,
        }
        events = self._call("GET", self._events_url, params=params).get("items", [])
        # All-day events, added by hand in Google Calendar, have no dateTime.
        return [_reminder(e) for e in events if "dateTime" in e["start"]]

    def _call(self, method: str, url: str, **kwargs) -> dict:
        return google_call(self._session, method, url, **kwargs)


def _times(when: datetime) -> dict:
    # A time typed in the browser has no time zone; astimezone() adds this computer's.
    start = when.astimezone()
    if start <= datetime.now().astimezone():
        raise ReminderError("Choose a time in the future.")
    return {
        "start": {"dateTime": start.isoformat()},
        "end": {"dateTime": (start + LENGTH).isoformat()},
    }


def _reminder(event: dict) -> dict:
    return {
        "id": event["id"],
        "title": event.get("summary", "(no title)"),
        "time": event["start"]["dateTime"],
        "link": event.get("htmlLink"),
        "details": _plain_text(event.get("description", "")),
    }


def _plain_text(details: str) -> str:
    # Google Calendar adds HTML when you edit an event there.
    return html_to_text(details) if "<br" in details or "</" in details else details


def open_calendar() -> Calendar:
    session, saved = open_session(CALENDAR)
    if not saved.get("calendar_id"):
        raise NotConnectedError("Google Calendar is not connected yet.")
    return Calendar(session, saved["calendar_id"], main_calendar=connection_status()["busy"])
