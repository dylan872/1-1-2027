"""Reminders against a fake Google. No network and no sign-in."""

from datetime import datetime, timedelta

import pytest
import requests
from fastapi.testclient import TestClient
from google.auth.exceptions import RefreshError

from app import events, google_auth, main, reminders
from app.reminders import Calendar, NotConnectedError

web = TestClient(main.app, base_url="http://localhost")
SOON = (datetime.now() + timedelta(days=1)).replace(microsecond=0)
LATER = SOON + timedelta(hours=3)


class FakeResponse:
    def __init__(self, data, status_code=200):
        self._data, self.status_code, self.ok = data, status_code, status_code < 400

    def json(self):
        return self._data


class FakeGoogle:
    def __init__(self):
        self.events, self.calls, self.fail = {}, [], None

    def request(self, method, url, json=None, params=None, timeout=None):
        self.calls.append((method, url, json))
        if isinstance(self.fail, Exception):
            raise self.fail
        if self.fail:
            return FakeResponse({}, self.fail)
        if method == "GET":
            return FakeResponse({"items": list(self.events.values())})
        if method == "POST":
            event = {"id": f"e{len(self.events) + 1}", **json}
        else:
            event = {**self.events[url.rsplit("/", 1)[1]], **json}
        self.events[event["id"]] = event
        return FakeResponse(event)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(google_auth, "RETRY_WAITS", (0, 0))


@pytest.fixture
def google(monkeypatch):
    fake = FakeGoogle()
    monkeypatch.setattr(main, "open_calendar", lambda: Calendar(fake, "cal@group"))
    return fake


def add(title="Call Gran", time=SOON, details=""):
    return web.post("/api/reminders", json={"title": title, "time": time.isoformat(), "details": details})


def test_add_then_move_keeps_the_same_event(google):
    created = add()
    assert created.status_code == 201
    moved = web.patch(f"/api/reminders/{created.json()['id']}", json={"time": LATER.isoformat()})
    assert moved.json()["id"] == created.json()["id"]
    assert datetime.fromisoformat(moved.json()["time"]) == LATER.astimezone()
    [listed] = web.get("/api/events").json()["events"]
    assert (listed["title"], listed["time"]) == ("Call Gran", moved.json()["time"])


def test_event_has_a_time_zone_and_a_popup(google):
    add()
    _, url, body = next(call for call in google.calls if call[0] == "POST")
    assert "/calendars/cal%40group/events" in url
    assert datetime.fromisoformat(body["start"]["dateTime"]).tzinfo is not None
    assert body["end"]["dateTime"] > body["start"]["dateTime"]
    assert body["reminders"]["overrides"] == [{"method": "popup", "minutes": 0}]


@pytest.mark.parametrize("title, time", [
    ("Send the password", SOON),
    ("   ", SOON),
    ("Too late", datetime(2020, 1, 1)),
])
def test_bad_reminders_never_reach_google(google, title, time):
    assert add(title, time).status_code == 400
    assert google.calls == []


@pytest.mark.parametrize("failure, connected", [(401, False), (404, True), (500, True), (RefreshError("x"), False)])
def test_google_errors_are_reported(google, failure, connected):
    google.fail = failure
    response = add()
    assert response.status_code == 400
    assert response.json()["connected"] is connected


def test_not_signed_in(monkeypatch, tmp_path):
    monkeypatch.setattr(google_auth, "TOKEN_FILE", tmp_path / "none.json")
    board = web.get("/api/events").json()  # emails can still be shown without the calendar
    assert (board["connected"], board["events"]) == (False, [])
    assert "not connected" in board["error"]


def test_damaged_sign_in_file(monkeypatch, tmp_path):
    path = tmp_path / "token.json"
    path.write_text("{}")
    monkeypatch.setattr(google_auth, "TOKEN_FILE", path)
    with pytest.raises(NotConnectedError):
        reminders.open_calendar()


def test_details_are_saved_and_checked_for_blocked_terms(google):
    assert add(details="Bring your ID card").json()["details"] == "Bring your ID card"
    assert add(details="the password is x").status_code == 400
    assert len(google.events) == 1


# ---------- a shaky connection ----------

class Shaky(FakeGoogle):
    """Fails a set number of times. `after_saving` loses the reply but keeps the event."""

    def __init__(self, failures, failure=503, after_saving=False):
        super().__init__()
        self.left, self.failure, self.after_saving = failures, failure, after_saving

    def request(self, method, url, json=None, params=None, timeout=None):
        if method == "POST" and json["id"] in self.events:
            return FakeResponse({}, 409)
        if method == "GET" and url.rsplit("/", 1)[1] in self.events:
            return FakeResponse(self.events[url.rsplit("/", 1)[1]])
        if self.left and (method == "POST" or not self.after_saving):
            self.left -= 1
            if self.after_saving:
                super().request(method, url, json, params, timeout)
            if isinstance(self.failure, Exception):
                raise self.failure
            return FakeResponse({}, self.failure)
        return super().request(method, url, json, params, timeout)


@pytest.mark.parametrize("failure", [503, 429, requests.ConnectionError(), RefreshError("busy", retryable=True)])
def test_short_failures_are_retried(monkeypatch, failure):
    monkeypatch.setattr(main, "open_calendar", lambda: Calendar(Shaky(2, failure), "c"))
    assert add().status_code == 201


def test_a_lost_reply_does_not_add_the_reminder_twice(monkeypatch):
    google = Shaky(1, requests.ConnectionError(), after_saving=True)
    monkeypatch.setattr(main, "open_calendar", lambda: Calendar(google, "c"))
    assert add().status_code == 201
    assert len(google.events) == 1


def test_reconnecting_during_an_outage_keeps_the_same_calendar(monkeypatch, tmp_path):
    path = tmp_path / "token.json"
    path.write_text('{"calendar_id": "old"}')
    monkeypatch.setattr(google_auth, "TOKEN_FILE", path)
    google = FakeGoogle()
    google.fail = 503
    with pytest.raises(google_auth.GoogleError):
        google_auth._calendar_id(google)
    assert {method for method, *_ in google.calls} == {"GET"}  # never made a second calendar


# ---------- the board of open and closed events ----------

NOW = datetime(2027, 1, 11, 9, 0)


def mail(subject, deadline=None, passed=False, tags=()):
    return {"id": subject, "subject": subject, "sender": "Ana", "body": "Full text", "reason": "Apply.",
            "label": "important", "deadline": deadline, "passed": passed, "tags": list(tags), "link": None,
            "requirements": ["one-page letter"], "important_sender": None}


def reminder(title, time):
    return {"id": title, "title": title, "time": time.astimezone().isoformat(), "link": None, "details": "Bring ID"}


def test_board_groups_open_and_closed():
    board = events.build(
        [mail("Closed prize", "2027-01-08T12:00:00", passed=True), mail("Internship", tags=["internship"]),
         mail("Later", "2027-02-20T12:00:00"), mail("Friday", "2027-01-15T12:00:00"), mail("Just a question")],
        [reminder("Dentist", datetime(2027, 1, 12, 9)), reminder("Old", datetime(2027, 1, 9, 9))], NOW, NOW)
    assert [(e["title"], e["group"]) for e in board] == [
        ("Dentist", "This week"), ("Friday", "This week"), ("Later", "Later"), ("Internship", "No closing date"),
        ("Old", "Closed"), ("Closed prize", "Closed")]
    assert board[1]["requirements"] == ["one-page letter"]
    assert board[0]["details"] == "Bring ID"


def test_a_reminder_made_from_an_email_is_shown_once():
    [event] = events.build([mail("Trip", "2027-01-15T12:00:00")], [reminder("Trip", datetime(2027, 1, 14, 9))], NOW, NOW)
    assert event["kind"] == "email"
    assert event["reminder"]["title"] == "Trip"


def test_board_asks_google_for_finished_reminders_too(google):
    add()
    google.events["e"] = {"id": "e", "summary": "Done", "description": "a<br>b",
                          "start": {"dateTime": (datetime.now() - timedelta(days=2)).astimezone().isoformat()},
                          "end": {"dateTime": (datetime.now() - timedelta(days=2)).astimezone().isoformat()}}
    board = web.get("/api/events").json()["events"]
    assert [(e["title"], e["group"]) for e in board] == [("Call Gran", "This week"), ("Done", "Closed")]
    assert "<" not in board[1]["details"]
