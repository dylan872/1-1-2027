"""Rules, the Claude request and the whole path from file to answer. Claude is faked."""

import json
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from fastapi.testclient import TestClient

from app import check_key, main, summarise
from app.filter import pick_candidates
from app.parser import parse_file
from app.privacy import apply_privacy, load_rules
from app.summarise import Pick, Picks

MUM = "WhatsApp Chat with Mum.txt"
RESIDENTS = "WhatsApp Chat with Riverside Residents.txt"
HACKATHON = "WhatsApp Chat - Hackathon Team.txt"
FOOTBALL = "WhatsApp Chat with Weekend Football.txt"

web = TestClient(main.app, base_url="http://localhost")


class FakeClaude:
    """Records what it was sent and returns whatever `answer` says."""

    def __init__(self):
        self.requests = []
        self.answer = lambda rows: [Pick(id=r["id"], reason="Do it.") for r in rows[:3]]
        self.stop_reason = "end_turn"
        self.messages = self

    def parse(self, **request):
        self.requests.append(request)
        picks = self.answer(self.rows())
        return SimpleNamespace(stop_reason=self.stop_reason, parsed_output=Picks(items=picks))

    def rows(self):
        return json.loads(self.requests[-1]["messages"][0]["content"])


@pytest.fixture
def claude(monkeypatch):
    fake = FakeClaude()
    monkeypatch.setattr(summarise, "make_client", lambda: fake)
    return fake


def run(chat):
    response = web.post("/api/run", json={"chat": chat})
    assert response.status_code == 200
    return response.json()


@pytest.mark.parametrize("chat", [MUM, RESIDENTS, HACKATHON, FOOTBALL])
def test_counts_add_up(claude, chat):
    c = run(chat)["counts"]
    assert c["total"] == c["blocked"] + c["skipped"] + c["sent"]


@pytest.mark.parametrize("chat", [MUM, RESIDENTS, HACKATHON])
def test_nothing_private_reaches_claude_or_the_page(claude, chat):
    result = run(chat)
    [request] = claude.requests  # exactly one call
    everything = (str(request) + json.dumps(result["items"])).casefold()
    for secret in ["0000", "blue-otter", "demo-only", "mega deals", "recruiter", "crypto", "cv urgently"]:
        assert secret not in everything
    sent = str(request)
    for sender in {m.sender for m in parse_file(main.SAMPLES / chat).messages}:
        assert f'"from": "{sender}"' not in sent
    assert "Sam" not in sent
    assert request["model"] == "claude-haiku-5-5"


def test_blocked_chat_never_calls_claude(claude):
    result = run(FOOTBALL)
    assert claude.requests == []
    assert result["chat_allowed"] is False
    assert result["counts"]["blocked"] == result["counts"]["total"] == 26


def test_rules_pick_keywords_and_priority_senders_but_not_me():
    rules = load_rules()
    clean = apply_privacy(parse_file(main.SAMPLES / HACKATHON), rules).messages
    picked = pick_candidates(clean, rules)
    texts = [m.text for m in picked]
    assert any("send me the slides" in t for t in texts)      # priority sender
    assert any("review my demo script" in t for t in texts)   # keyword
    assert "Always" not in texts
    assert "Sam" not in {m.sender for m in picked}


def test_made_up_and_repeated_ids_are_ignored_and_names_come_back(claude):
    claude.answer = lambda rows: [
        Pick(id=rows[0]["id"], reason="Tell Person 1 what [you] decided."),
        Pick(id=rows[0]["id"], reason="Again."),
        Pick(id=9999, reason="Invented."),
    ]
    [item] = run(MUM)["items"]
    assert item["reason"] == "Tell Mum what you decided."


def test_never_more_than_eight(claude):
    claude.answer = lambda rows: [Pick(id=r["id"], reason="x") for r in rows]
    assert len(run(HACKATHON)["items"]) == 8


def test_messages_that_skipped_the_gate_are_refused(claude):
    raw = parse_file(main.SAMPLES / MUM).messages
    with pytest.raises(PermissionError):
        summarise.summarise(raw, "Sam")
    assert claude.requests == []


def test_missing_key_still_shows_counts_and_says_nothing_was_sent(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    result = run(MUM)
    assert "ANTHROPIC_API_KEY" in result["error"]
    assert result["counts"]["sent"] == 0
    assert result["counts"]["matched"] > 0


def status_error(kind, code):
    request = httpx2.Request("POST", "https://example.test")
    return kind("secret detail", response=httpx2.Response(code, request=request), body=None)


@pytest.mark.parametrize("error, words", [
    (status_error(anthropic.AuthenticationError, 401), "API key"),
    (anthropic.BadRequestError("Your credit balance is too low", response=httpx2.Response(400, request=httpx2.Request("POST", "http://x")), body=None), "credit"),
    (status_error(anthropic.RateLimitError, 429), "too many"),
    (status_error(anthropic.InternalServerError, 500), "500"),
    (anthropic.APIConnectionError(request=httpx2.Request("POST", "https://example.test")), "internet"),
])
def test_claude_errors_are_readable(claude, error, words):
    def fail(rows):
        raise error
    claude.answer = fail
    result = run(MUM)
    assert words in result["error"]
    assert "secret detail" not in result["error"]


def test_refusal_or_cut_off_answer_is_an_error(claude):
    claude.stop_reason = "refusal"
    assert run(MUM)["error"]


def test_broken_rules_stop_the_run(claude, monkeypatch, tmp_path):
    monkeypatch.setattr(main, "load_rules", lambda: load_rules(tmp_path / "rules.json"))
    response = web.post("/api/run", json={"chat": MUM})
    assert response.status_code == 500
    assert "rules.json" in response.json()["detail"]
    assert claude.requests == []


@pytest.mark.parametrize("path", ["nope.txt", "../../config/rules.json"])
def test_only_listed_chats_can_be_opened(claude, path):
    assert web.post("/api/run", json={"chat": path}).status_code == 404


def test_other_hosts_are_refused():
    assert TestClient(main.app, base_url="http://evil.test").get("/api/chats").status_code == 400


@pytest.mark.parametrize("status, kind, expected", [
    (401, anthropic.AuthenticationError, "refused: no such key"),
    (403, anthropic.PermissionDeniedError, "refused: no such key"),
    (529, anthropic.InternalServerError, "unknown: no such key"),
])
def test_key_check_repeats_claudes_reason(monkeypatch, status, kind, expected):
    def count_tokens(**_):
        response = httpx2.Response(status, request=httpx2.Request("POST", "http://x"))
        raise kind("x", response=response, body={"error": {"message": "no such key"}})
    fake = SimpleNamespace(messages=SimpleNamespace(count_tokens=count_tokens))
    monkeypatch.setattr(check_key, "make_client", lambda: fake)
    assert check_key.check() == expected


def test_key_check_works(monkeypatch):
    fake = SimpleNamespace(messages=SimpleNamespace(count_tokens=lambda **_: None))
    monkeypatch.setattr(check_key, "make_client", lambda: fake)
    assert check_key.check() == "works"


def test_messages_only_ever_go_to_anthropic(monkeypatch):
    """Settings made for another tool must not send your messages to another company."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "right-key")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://elsewhere.example/api")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "wrong-token")
    client = summarise.make_client()
    assert str(client.base_url).rstrip("/") == "https://api.anthropic.com"
    assert "right-key" in str(client.auth_headers)
    assert "wrong-token" not in str(client.auth_headers)


def test_chat_deadline_must_be_quoted_from_the_message(claude):
    claude.answer = lambda rows: [
        Pick(id=rows[0]["id"], reason="x", deadline="2027-01-12T10:00", deadline_quote=rows[0]["text"][:12]),
        Pick(id=rows[1]["id"], reason="x", deadline="2027-01-12T10:00", deadline_quote="words nobody wrote"),
    ]
    assert [i["deadline"] for i in run(MUM)["items"]] == ["2027-01-12T10:00:00", None]
