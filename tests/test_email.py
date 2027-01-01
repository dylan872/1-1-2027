"""Email parsing, the email privacy gate and flagging. All emails are invented; Claude is faked."""

import json
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import main, store, summarise
from app.emails import Email, parse_eml
from app.filter import email_tags, find_leads
from app.gmail import Inbox
from app.google_auth import GoogleError
from app.privacy import CleanEmail, Rules, apply_email_privacy, load_rules
from app.triage import Label, Labels, final_label, judge

web = TestClient(main.app, base_url="http://localhost")
NOW = datetime(2027, 1, 11, 9, 0)
RULES = Rules(
    my_name="Sam", allowed_chats=[], blocked_senders=["promo@school.example", "Bad Bob"],
    blocked_terms=["PIN", "bank account"], priority_senders=[], keywords=[],
    allowed_email_senders=["school.example", "awards@trust.example"],
)


def email(sender="a@school.example", subject="Hello", body="Hi", name="Ana"):
    return Email("1", name, sender, subject, body, NOW)


def survives(**kwargs):
    return len(apply_email_privacy([email(**kwargs)], RULES).emails) == 1


# ---------- parsing ----------

def eml(body, extra="", sender="Ana <a@school.example>"):
    return (f"From: {sender}\r\nSubject: =?utf-8?q?Caf=C3=A9?=\r\n"
            f"Date: Mon, 11 Jan 2027 09:00:00 +0000\r\n{extra}\r\n{body}").encode()


def test_parse_basic():
    e = parse_eml(eml("Line one\r\nLine two"), "x")
    assert (e.sender_name, e.sender_address, e.subject) == ("Ana", "a@school.example", "Café")
    assert e.body == "Line one\nLine two"


def test_html_becomes_text_without_code():
    e = parse_eml(eml("<style>x{}</style><p>Hello</p><script>bad()</script><p>there</p>",
                      "Content-Type: text/html\r\n"), "x")
    assert e.body.split() == ["Hello", "there"]


def test_attachments_are_ignored():
    path = next(main.SAMPLE_EMAILS.glob("*photo-day*"))
    assert "ATTACHMENT-ONLY" not in parse_eml(path.read_bytes(), "x").body


def test_broken_date_does_not_crash():
    assert parse_eml(b"From: a@school.example\r\nDate: nonsense\r\n\r\nhi", "x").received is None


# ---------- privacy ----------

@pytest.mark.parametrize("sender, ok", [
    ("a@school.example", True), ("A@School.Example", True), ("awards@trust.example", True),
    ("other@trust.example", False), ("a@evil.example", False), ("a@school.example.evil.example", False),
    ("a@notschool.example", False), ("a@sub.school.example", False), ("", False),
    ("promo@school.example", False),
])
def test_only_allowed_senders(sender, ok):
    assert survives(sender=sender) is ok


def test_display_name_cannot_fake_an_allowed_sender():
    e = parse_eml(eml("hi", sender='"a@school.example" <x@evil.example>'), "x")
    assert apply_email_privacy([e], RULES).emails == []


def test_two_from_addresses_are_blocked():
    e = parse_eml(eml("hi", sender="a@school.example, x@evil.example"), "x")
    assert apply_email_privacy([e], RULES).emails == []


def test_blocked_name_and_terms():
    assert not survives(name="bad bob")
    assert not survives(subject="Your pin")
    assert not survives(body="my bank\naccount")
    assert survives(body="shopping")


def test_addresses_and_phone_numbers_are_redacted_but_dates_are_not():
    body = ("Mail bo.x+1@mail.example or +44 7700 900456, (01632) 960123, 555-0123. "
            "Due 2027-01-12 14:00, 12/01/2027, 12.01.2027, year 2026-2027, room 12.")
    [clean] = apply_email_privacy([email(subject="Call 07700 900456", body=body)], RULES).emails
    assert clean.subject == "Call [phone]"
    for secret in ["bo.x", "7700", "960123", "0123"]:
        assert secret not in clean.body
    for kept in ["2027-01-12 14:00", "12/01/2027", "12.01.2027", "2026-2027", "room 12"]:
        assert kept in clean.body


def test_clean_email_needs_the_gate():
    with pytest.raises(PermissionError):
        CleanEmail("1", NOW, "Ana", "s", "b", None, None, "guess")


def test_old_rules_files_without_email_settings_block_all_email():
    rules = RULES.model_copy(update={"allowed_email_senders": []})
    assert apply_email_privacy([email()], rules).emails == []


# ---------- flagging ----------

class FakeClaude:
    def __init__(self):
        self.requests, self.messages = [], self
        self.answer = lambda rows: [Label(id=r["id"], label="ignore", reason="x") for r in rows]

    def parse(self, **request):
        self.requests.append(request)
        rows = json.loads(request["messages"][0]["content"])["emails"]
        return SimpleNamespace(stop_reason="end_turn", parsed_output=Labels(items=self.answer(rows)))


@pytest.fixture
def claude(monkeypatch):
    fake = FakeClaude()
    monkeypatch.setattr(summarise, "make_client", lambda: fake)
    return fake


@pytest.fixture
def demo():
    store.save_settings({"demo": True})


def label_one(claude, body, **label):
    claude.answer = lambda rows: [Label(id=rows[0]["id"], reason="r", **label)]
    clean = apply_email_privacy([email(body=body)], RULES).emails
    [result] = judge(clean, "Sam", NOW)
    return result


def test_deadline_must_be_quoted_from_the_email(claude):
    good = label_one(claude, "Hand in by Friday\n15 January", label="important",
                     deadline="2027-01-15", deadline_quote="by Friday 15 January")
    assert good.deadline == datetime(2027, 1, 15, 23, 59)
    invented = label_one(claude, "Hand in soon", label="urgent",
                         deadline="2027-01-12T10:00", deadline_quote="by Tuesday")
    assert invented.deadline is None and invented.quote is None
    unquoted = label_one(claude, "Hand in soon", label="urgent", deadline="2027-01-12", deadline_quote=None)
    assert unquoted.deadline is None


@pytest.mark.parametrize("label, deadline, expected", [
    ("important", datetime(2027, 1, 12, 9), "urgent"),
    ("urgent", datetime(2027, 1, 13, 9), "urgent"),        # exactly 48 hours
    ("urgent", datetime(2027, 1, 13, 9, 1), "important"),
    ("urgent", None, "important"),
    ("urgent", datetime(2027, 1, 10), "important"),         # already passed
    ("ignore", datetime(2027, 1, 12), "ignore"),
])
def test_48_hour_rule_is_checked_by_aret(label, deadline, expected):
    assert final_label(label, deadline, NOW) == expected


def test_email_claude_forgot_is_flagged_not_lost(claude):
    claude.answer = lambda rows: []
    [result] = judge(apply_email_privacy([email()], RULES).emails, "Sam", NOW)
    assert result.label == "important"


def test_unclean_email_is_refused(claude):
    with pytest.raises(PermissionError):
        judge([email()], "Sam", NOW)
    assert claude.requests == []


# ---------- the whole path ----------

def run():
    response = web.post("/api/email/run", json={"days": 7})
    assert response.status_code == 200, response.text
    return response.json()


def test_sample_counts_and_one_call(claude, demo):
    c = run()["counts"]
    assert (c["total"], c["blocked"], c["sent"]) == (35, 12, 23)
    assert len(claude.requests) == 1
    assert claude.requests[0]["model"] == "claude-haiku-5-5"


def test_blocked_text_never_reaches_the_request(claude, demo):
    run()
    sent = str(claude.requests).casefold()
    for secret in ["maple-demo", "0000", "studyboost", "hoodie", "essaymill", "schoo1", "prize", "gig",
                   "brightforge", "luckydraw", "noor.h@", "7700", "960123", "@", "attachment-only", "adeyemi <", "sam"]:
        assert secret not in sent, secret


def test_urgent_first_and_ignored_not_returned_or_saved(claude, demo):
    def answer(rows):
        out = []
        for r in rows:
            if r["subject"] == "History essay":
                out.append(Label(id=r["id"], label="important", reason="Essay.", deadline="2027-01-22T16:00",
                                 deadline_quote="Friday 22 January at 16:00"))
            elif r["subject"] == "Trip consent form":
                out.append(Label(id=r["id"], label="urgent", reason="Form.", deadline="2027-01-12T12:00",
                                 deadline_quote="Tuesday 12 January at 12:00"))
            else:
                out.append(Label(id=r["id"], label="ignore", reason="Noise."))
        return out
    claude.answer = answer
    result = run()
    found = [(i["subject"], i["label"]) for i in result["items"]]
    assert found[:2] == [("Trip consent form", "urgent"), ("History essay", "important")]
    # Claude said "ignore" to these, but your rules say they always matter.
    assert {s for s, _ in found[2:]} == {
        "Young Researcher Award is open", "Free online talk", "Summer internship at the city archive", "Your poetry entry",
        "County Maths Award entries"}
    assert b"noticeboard" not in store.DB_PATH.read_bytes()
    assert b"maple-demo" not in store.DB_PATH.read_bytes()


def test_second_run_uses_the_saved_result(claude, demo):
    run()
    assert run()["cached"] is True
    assert len(claude.requests) == 1


def test_sample_rules_allow_the_school():
    assert "northfield-school.example" in load_rules().allowed_email_senders


# ---------- emails that always matter ----------

BOOST = RULES.model_copy(update={"important_email_senders": ["prmtalent@corp.example", "uni.example"]})


def tags(topic="other", **kwargs):
    [clean] = apply_email_privacy([email(**kwargs)], BOOST).emails
    return email_tags(clean, BOOST, topic)


@pytest.mark.parametrize("sender, matched", [
    ("prmtalent@corp.example", "prmtalent@corp.example"), ("anyone@uni.example", "uni.example"), ("a@school.example", None),
])
def test_important_senders_are_allowed_and_marked(sender, matched):
    [clean] = apply_email_privacy([email(sender=sender)], BOOST).emails
    assert clean.important_sender == matched


def test_only_that_address_is_important_not_its_whole_company():
    assert apply_email_privacy([email(sender="x@corp.example")], BOOST).emails == []


def test_blocking_still_beats_important():
    rules = BOOST.model_copy(update={"blocked_senders": ["bad@uni.example"]})
    assert apply_email_privacy([email(sender="bad@uni.example")], rules).emails == []
    assert apply_email_privacy([email(sender="a@uni.example", body="your PIN")], rules).emails == []


@pytest.mark.parametrize("kwargs, expected", [
    ({"subject": "Congratulations Dee"}, ["congratulations"]),
    ({"body": "Dear Dee,\n\nCongratulations! You did it."}, ["congratulations"]),
    ({"body": "News. " * 60 + "Congratulations to the team."}, []),
    ({"subject": "Scholarship results"}, ["award"]),
    ({"body": "The awards evening is in May"}, ["award"]),
    ({"body": "Industrial attachment places"}, ["internship"]),
    ({"body": "The internal internet"}, []),
    ({"topic": "internship"}, ["internship"]),  # Claude noticed it without the word
])
def test_tags(kwargs, expected):
    assert tags(**kwargs) == expected


def test_leads_come_from_unknown_senders_only_and_skip_blocked_words():
    def mail(sender, subject):
        return email(sender=sender, subject=subject)
    leads = find_leads([
        mail("hr@new.example", "Internship openings"), mail("a@uni.example", "Internship"),
        mail("x@new.example", "Lunch"), mail("y@new.example", "Award PIN inside"),
        mail("promo@school.example", "Award"),
    ], BOOST)
    assert [(e.sender_address, t) for e, t in leads] == [("hr@new.example", ["internship"])]


def test_leads_are_shown_but_never_sent_or_saved(claude, demo):
    for result in (run(), run()):  # fresh, then from the saved result
        assert {lead["address"] for lead in result["leads"]} == {"talent@brightforge.example", "claim@luckydraw.example"}
    assert "brightforge" not in str(claude.requests).casefold()
    assert b"brightforge" not in store.DB_PATH.read_bytes().lower()


def test_items_carry_what_the_filters_need(claude, demo):
    items = {i["subject"]: i for i in run()["items"]}
    assert items["Summer internship at the city archive"]["tags"] == ["internship"]
    assert items["Summer internship at the city archive"]["important_sender"] == "careers@northfield-school.example"
    assert items["Your poetry entry"]["tags"] == ["congratulations"]


def test_requirements_must_be_in_the_email(claude):
    found = label_one(claude, "Apply with a one-page\nletter.", label="important",
                      requirements=["A one-page letter", "Pay 50 dollars", " "])
    assert found.requirements == ["A one-page letter"]


def test_leads_failing_does_not_lose_the_result(claude, monkeypatch):
    def broken(*_):
        raise GoogleError("Could not reach Google.")
    monkeypatch.setattr(main, "load_rules", lambda *_: RULES)
    monkeypatch.setattr(main, "open_session", lambda _: (None, {}))
    monkeypatch.setattr(main, "read_inbox", lambda *_: Inbox(1, [email()]))
    monkeypatch.setattr(main, "read_leads", broken)
    result = run()
    assert result["counts"]["sent"] == 1
    assert result["leads"] == [] and "Could not reach Google" in result["note"]


def test_summary_is_asked_for_shown_and_saved(claude, demo):
    claude.answer = lambda rows: [
        Label(id=r["id"], label="ignore", reason="x", summary=f"About {r['subject']}." if r.get("always_shown") else "")
        for r in rows]
    for result in (run(), run()):  # fresh, then saved
        assert {i["summary"] for i in result["items"]} == {f"About {i['subject']}." for i in result["items"]}
    event = next(e for e in web.get("/api/events").json()["events"] if e["title"] == "County Maths Award entries")
    assert event["summary"] == "About County Maths Award entries."


def test_results_saved_before_summaries_still_load(claude, demo):
    run()
    rules = main.rules_code(load_rules())
    [old] = store.latest_results("demo:", rules)
    for item in old["items"]:
        del item["summary"]
    store.clear_saved()
    store.save_result("old", "demo:email", rules, old)
    assert web.get("/api/events").status_code == 200
