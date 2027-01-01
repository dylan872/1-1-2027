"""Suggested reminder times and taken slots. Google is faked; nothing is sent."""

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from test_reminders import FakeGoogle, FakeResponse

from app import events, google_auth, main, store
from app.reminders import Calendar
from app.schedule import next_free, suggest

web = TestClient(main.app, base_url="http://localhost")
NOW = datetime(2027, 1, 11, 9, 5)
DAY = timedelta(days=1)


def at(day, hour, minute=0):
    return datetime(2027, 1, day, hour, minute)


# ---------- choosing a time ----------

@pytest.mark.parametrize("deadline, busy, expected", [
    (at(15, 16), [], at(14, 16)),                             # a day before
    (at(15, 16), [(at(14, 15), at(14, 17))], at(14, 17)),     # taken, so the next free slot
    (at(15, 23, 59), [], at(15, 8)),                          # never in the middle of the night
    (at(11, 12), [], at(11, 9, 30)),                          # closing today: soon
    (at(11, 12), [(at(11, 9), at(11, 13))], None),            # nothing free before it closes
    (at(15, 16), [(at(14, 15), at(15, 16))], at(14, 14, 45)), # nothing free after, so a bit earlier
    (at(11, 9, 10), [], None),                                # too late to remind
    (None, [], at(12, 9)),                                    # no deadline: tomorrow morning
])
def test_suggested_time(deadline, busy, expected):
    assert suggest(NOW, busy, deadline) == expected


def test_late_evening_deadline_still_gets_a_time():
    assert suggest(at(11, 22), [], at(11, 23, 59)) == at(11, 22, 15)


def test_next_free_goes_forward_only():
    assert next_free(at(12, 10), [(at(12, 9), at(12, 10, 20))]) == at(12, 10, 30)
    assert next_free(at(12, 10), [(at(11, 0), at(30, 0))]) is None


# ---------- a fake calendar with a main calendar ----------

class BusyGoogle(FakeGoogle):
    """`busy` is what the main calendar reports: times only, no titles."""

    def __init__(self):
        super().__init__()
        self.busy, self.asked = [], []

    def request(self, method, url, json=None, params=None, timeout=None):
        if url.endswith("/freeBusy"):
            self.asked.append(json)
            times = [{"start": a.astimezone().isoformat(), "end": b.astimezone().isoformat()} for a, b in self.busy]
            return FakeResponse({"calendars": {"primary": {"busy": times}}})
        return super().request(method, url, json, params, timeout)


@pytest.fixture
def google(monkeypatch):
    monkeypatch.setattr(google_auth, "RETRY_WAITS", (0, 0))
    fake = BusyGoogle()
    fake.main_calendar = True
    monkeypatch.setattr(main, "open_calendar", lambda: Calendar(fake, "c", fake.main_calendar))
    return fake


TEN = (datetime.now() + 2 * DAY).replace(hour=10, minute=0, second=0, microsecond=0)


def add(title="Call Gran", time=TEN, **more):
    return web.post("/api/reminders", json={"title": title, "time": time.isoformat(), **more})


def test_taken_time_is_refused_with_a_free_one(google):
    google.busy = [(TEN - timedelta(hours=1), TEN + timedelta(hours=1))]
    refused = add()
    assert refused.status_code == 409
    assert datetime.fromisoformat(refused.json()["detail"]["suggestion"]) == TEN + timedelta(hours=1)
    assert google.events == {}
    assert add(time=TEN + timedelta(hours=1)).status_code == 201
    assert add(allow_clash=True).status_code == 201


def test_two_reminders_cannot_share_a_slot(google):
    google.main_calendar = False  # without the extra permission, aret still checks its own reminders
    assert add().status_code == 201
    assert add("Other", TEN + timedelta(minutes=10)).status_code == 409
    assert add("After", TEN + timedelta(minutes=15)).status_code == 201
    assert google.asked == []


def test_moving_checks_others_but_not_itself(google):
    first = add().json()["id"]
    add("Other", TEN + timedelta(hours=1))
    move = lambda time: web.patch(f"/api/reminders/{first}", json={"time": time.isoformat()}).status_code  # noqa: E731
    assert move(TEN + timedelta(minutes=5)) == 200
    assert move(TEN + timedelta(hours=1)) == 409


def test_free_time_says_if_the_main_calendar_was_checked(google):
    deadline = TEN + DAY
    google.busy = [(TEN, TEN + timedelta(minutes=30))]
    answer = web.get("/api/free-time", params={"deadline": deadline.isoformat()}).json()
    assert datetime.fromisoformat(answer["time"]) == TEN + timedelta(minutes=30)
    assert answer["main_calendar"] is True


def test_very_far_deadline_does_not_ask_google_forever(google):
    assert web.get("/api/free-time", params={"deadline": "9999-12-31T10:00"}).status_code == 200
    assert len(google.asked) < 15


# ---------- suggestions from messages and emails ----------

def mail(subject, deadline=None, passed=False):
    return {"id": subject, "subject": subject, "sender": "Ana", "reason": "Apply.", "deadline": deadline,
            "passed": passed, "requirements": ["signed form"], "summary": ""}


def test_important_things_without_a_reminder_are_collected():
    chats = [{"chat": "Mum", "items": [
        {"id": 1, "sender": "Mum", "text": "Please call\nsoon", "reason": "Call Mum.", "deadline": "2027-01-12T10:00:00"},
        {"id": 2, "sender": "Mum", "text": "Old one", "reason": "x", "deadline": "2027-01-02T10:00:00"},
        {"id": 3, "sender": "Mum", "text": "Saved before deadlines existed", "reason": "x"}]}]
    emails = [mail("Trip", "2027-01-15T12:00:00"), mail("Closed", "2027-01-20T12:00:00", passed=True), mail("Has one")]
    found = events.to_remind(chats, emails, [{"title": "Has one"}], set(), NOW)
    assert [f["title"] for f in found] == ["Please call", "Trip", "Saved before deadlines existed"]
    assert "signed form" in found[1]["details"]
    assert events.to_remind(chats, emails, [], {f["key"] for f in found}, NOW)[0]["title"] == "Has one"


def test_suggestions_never_overlap_and_can_be_dismissed(google, monkeypatch):
    monkeypatch.setattr(main, "latest", lambda: ([], {"items": [mail("One"), mail("Two")]}))
    found = web.get("/api/suggestions").json()["suggestions"]
    assert len({f["time"] for f in found}) == 2
    for f in found:
        assert add(f["title"], datetime.fromisoformat(f["time"])).status_code == 201
    assert web.get("/api/suggestions").json()["suggestions"] == []  # both now have reminders
    google.events.clear()
    store.mark_seen([found[0]["key"]])
    assert [f["title"] for f in web.get("/api/suggestions").json()["suggestions"]] == ["Two"]
