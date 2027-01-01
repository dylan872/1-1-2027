"""Pause, saved results, settings, Gmail, notifications and page protection."""

import io
import json
import zipfile
from base64 import urlsafe_b64encode
from datetime import datetime, timedelta

import pytest
from test_email import claude as email_claude  # noqa: F401
from test_reminders import FakeResponse
from test_run import MUM, claude, web  # noqa: F401

from app import google_auth, main, store
from app.emails import parse_gmail
from app.gmail import read_inbox, read_leads
from app.google_auth import NotConnectedError
from app.privacy import apply_email_privacy, load_rules


@pytest.fixture(autouse=True)
def my_rules(monkeypatch, tmp_path):
    path = tmp_path / "my_rules.json"
    monkeypatch.setattr(main, "MY_RULES_PATH", path)
    monkeypatch.setattr(google_auth, "TOKEN_FILE", tmp_path / "token.json")
    monkeypatch.setattr(google_auth, "RETRY_WAITS", (0, 0))
    return path


def run_mum():
    return web.post("/api/run", json={"chat": MUM}).json()


# ---------- pause ----------

def test_pause_stops_chats_and_email(claude, email_claude):  # noqa: F811
    web.patch("/api/settings", json={"paused": True, "demo": True})
    chat, email = run_mum(), web.post("/api/email/run", json={"days": 7}).json()
    for result in (chat, email):
        assert "paused" in result["error"]
        assert result["counts"]["sent"] == 0
    assert claude.requests == [] and email_claude.requests == []


# ---------- saved results ----------

def test_same_chat_twice_makes_one_call(claude):  # noqa: F811
    first, second = run_mum(), run_mum()
    assert second["cached"] is True
    assert second["items"] == first["items"]
    assert len(claude.requests) == 1


def test_blocked_text_is_never_saved(claude):  # noqa: F811
    run_mum()
    assert b"0000" not in store.DB_PATH.read_bytes()


def test_changed_rules_delete_old_results(claude, my_rules):  # noqa: F811
    store.save_result("k", "mine:chat:Bo", "old rules", {"chat": "Bo", "items": [], "counts": {}})
    my_rules.write_text(load_rules().model_dump_json())
    web.get("/api/overview")
    assert store.load_result("k") is None


def test_results_expire_after_30_days(monkeypatch):
    monkeypatch.setattr(store, "_now", lambda: (datetime.now() - timedelta(days=31)).isoformat())
    store.save_result("k", "mine:email", "r", {})
    assert store.load_result("k") is None


def test_failed_run_is_not_saved(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert run_mum()["error"]
    assert "cached" not in run_mum()


def test_clear_saved_data(claude):  # noqa: F811
    run_mum()
    web.delete("/api/saved")
    assert "cached" not in run_mum()


# ---------- rules from the settings page ----------

def test_rules_can_be_saved_and_bad_ones_are_refused(my_rules):
    rules = web.get("/api/rules").json()
    assert rules["allowed_chats"] == []  # starts from the example file
    rules |= {"my_name": "Dee", "allowed_email_senders": ["@School.org", "a@b.org"]}
    assert web.put("/api/rules", json=rules).status_code == 200
    assert load_rules(my_rules).allowed_email_senders == ["@school.org", "a@b.org"]
    for bad in ["school.org} in:trash {", "not a domain", "a@b"]:
        assert web.put("/api/rules", json=rules | {"allowed_email_senders": [bad]}).status_code == 422
    assert load_rules(my_rules).my_name == "Dee"


# ---------- Gmail, faked ----------

def gmail_message(email_id, sender, body, **part):
    data = urlsafe_b64encode(body.encode()).decode().rstrip("=")
    return {"id": email_id, "internalDate": "1799658000000", "payload": {
        "mimeType": "multipart/mixed",
        "headers": [{"name": "From", "value": sender}, {"name": "Subject", "value": "Hi"}],
        "parts": [
            {"mimeType": "text/plain", "body": {"data": data}, **part},
            {"mimeType": "text/plain", "filename": "notes.txt", "body": {"attachmentId": "x"}},
        ]}}


class FakeGmail:
    def __init__(self, status=200, error=None):
        self.searches, self.opened, self.status, self.error = [], [], status, error or {}

    def request(self, method, url, params=None, timeout=None):
        assert method == "GET"
        if self.status != 200:
            return FakeResponse(self.error, self.status)
        if "q" in params:
            self.searches.append(params["q"])
            ids = ["1"] if "from:" in params["q"] else ["1", "2", "3"]
            return FakeResponse({"messages": [{"id": i} for i in ids]})
        self.opened.append(url.rsplit("/", 1)[1])
        return FakeResponse(gmail_message("1", "Ana <a@school.org>", "Hello"))


def test_gmail_opens_only_allowed_senders():
    rules = load_rules().model_copy(update={
        "allowed_email_senders": ["school.org", "x@y.org"], "important_email_senders": []})
    gmail = FakeGmail()
    inbox = read_inbox(7, rules, gmail)
    assert gmail.searches == ["in:inbox newer_than:7d", "in:inbox newer_than:7d {from:school.org from:x@y.org}"]
    assert gmail.opened == ["1"]
    assert inbox.total == 3
    assert len(apply_email_privacy(inbox.emails, rules).emails) == 1


def test_gmail_leads_ask_only_for_subject_and_sender():
    rules = load_rules().model_copy(update={
        "allowed_email_senders": ["school.org"], "important_email_senders": ["uni.org"],
        "award_words": ['award" in:trash'], "internship_words": ["industrial attachment"]})

    class Leads(FakeGmail):
        def request(self, method, url, params=None, timeout=None):
            if "q" not in params:
                assert params["format"] == "metadata"
                self.opened.append(url.rsplit("/", 1)[1])
                payload = {"headers": [{"name": "From", "value": "HR <hr@new.org>"}, {"name": "Subject", "value": "Congratulations"}]}
                return FakeResponse({"id": "1", "internalDate": "1799658000000", "payload": payload})
            return super().request(method, url, params, timeout)

    gmail = Leads()
    [lead] = read_leads(7, rules, gmail)
    assert (lead.sender_address, lead.subject, lead.body) == ("hr@new.org", "Congratulations", "")
    [search] = gmail.searches
    assert search.startswith("in:inbox newer_than:7d {subject:")
    assert search.endswith("} -from:school.org -from:uni.org")
    assert 'subject:"industrial attachment"' in search and 'subject:"award in trash"' in search


def test_gmail_opens_nothing_without_allowed_senders():
    gmail = FakeGmail()
    nobody = {"allowed_email_senders": [], "important_email_senders": []}
    inbox = read_inbox(7, load_rules().model_copy(update=nobody), gmail)
    assert (inbox.total, inbox.emails, gmail.opened) == (3, [], [])


def test_gmail_message_is_parsed_without_attachments():
    email = parse_gmail(gmail_message("9", "Ana <a@school.org>", "Café\r\nline"))
    assert (email.sender_address, email.body) == ("a@school.org", "Café\nline")
    assert email.link.endswith("/9")
    assert parse_gmail(gmail_message("9", "a@b.org", "secret", filename="a.txt")).body == ""


def test_gmail_switched_off_in_google_cloud():
    gmail = FakeGmail(403, {"error": {"errors": [{"reason": "accessNotConfigured"}]}})
    with pytest.raises(google_auth.GoogleError, match="Enable it"):
        read_inbox(7, load_rules(), gmail)


def test_old_calendar_sign_in_still_works_but_has_no_gmail():
    google = {"client_id": "c", "client_secret": "s", "refresh_token": "r", "scopes": [google_auth.CALENDAR]}
    google_auth.TOKEN_FILE.write_text(json.dumps({"calendar_id": "x", "google": google}))
    assert google_auth.open_session(google_auth.CALENDAR)[1]["calendar_id"] == "x"
    with pytest.raises(NotConnectedError, match="Gmail"):
        google_auth.open_session(google_auth.GMAIL)
    assert google_auth.connection_status()["gmail"] is False


# ---------- notifications ----------

def notes():
    return {n["id"]: n for n in web.get("/api/notifications").json()}


def test_notifications_can_be_read_and_switched_off(claude, monkeypatch):  # noqa: F811
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    web.patch("/api/settings", json={"demo": True})
    run_mum()
    found = notes()
    assert {"key", "google"} <= set(found)
    chat = next(i for i in found if i.startswith("chat:Mum"))
    assert found[chat]["unread"] is True
    web.post("/api/notifications/seen", json={"ids": [chat]})
    assert notes()[chat]["unread"] is False
    web.patch("/api/settings", json={"notifications": False})
    assert notes() == {}


# ---------- page protection ----------

@pytest.mark.parametrize("site, status", [("cross-site", 403), ("same-site", 403), ("same-origin", 200), ("none", 200)])
def test_other_websites_cannot_change_anything(site, status):
    response = web.post("/api/notifications/seen", json={"ids": []}, headers={"Sec-Fetch-Site": site})
    assert response.status_code == status


def test_page_only_runs_our_own_scripts():
    assert "default-src 'self'" in web.get("/").headers["content-security-policy"]


# ---------- large .zip with photos ----------

def test_zip_with_photos_reads_only_the_text(claude, my_rules, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(main, "MAX_BYTES", 1000)
    folder = tmp_path / "Downloads"
    folder.mkdir()
    rules = load_rules().model_copy(update={"my_name": "Dee", "allowed_chats": ["Bo"], "export_folder": str(folder)})
    my_rules.write_text(rules.model_dump_json())
    today = f"{datetime.now():%d/%m/%Y, %H:%M}"
    with zipfile.ZipFile(folder / "WhatsApp Chat with Bo.zip", "w") as archive:
        archive.writestr("photo.jpg", io.BytesIO(bytes(5000)).read())
        archive.writestr("WhatsApp Chat with Bo.txt", f"{today} - Dee: hi\n{today} - Bo: please call")
    day = str(datetime.now().date())
    result = web.post("/api/exports/run", json={"chat": "Bo", "start": day, "end": day}).json()
    assert result["counts"]["sent"] == 1
