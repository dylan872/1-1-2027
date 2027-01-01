import json
from datetime import datetime

import pytest

from app.parser import Chat, Message
from app.privacy import CleanMessage, Rules, RulesError, apply_privacy, has_blocked_term, load_rules

RULES = Rules(
    my_name="Sam",
    allowed_chats=["Family"],
    blocked_senders=["Mega Deals", "+44 7700 900123"],
    blocked_terms=["PIN", "bank account"],
    priority_senders=[],
    keywords=[],
)


def chat(*messages, name="Family"):
    now = datetime(2026, 12, 31, 14, 5)
    return Chat(name, [Message(i, now, s, t) for i, (s, t) in enumerate(messages, 1)])


def kept(*messages, **kwargs):
    return [m.text for m in apply_privacy(chat(*messages, **kwargs), RULES).messages]


def test_ordinary_message_passes_unchanged():
    result = apply_privacy(chat(("Ana", "hi")), RULES)
    [m] = result.messages
    assert (m.id, m.sender, m.text) == (1, "Ana", "hi")
    assert result.blocked == 0


def test_chat_not_on_allowlist_is_blocked_entirely():
    result = apply_privacy(chat(("Ana", "hi"), ("Bo", "yo"), name="Football"), RULES)
    assert result.messages == []
    assert result.blocked == 2
    assert result.chat_allowed is False


def test_partial_chat_name_is_not_enough():
    assert kept(("Ana", "hi"), name="Family Friends") == []


@pytest.mark.parametrize("sender", [
    "Mega Deals", "mega deals", "  Mega   Deals ", "~ Mega Deals", "~Mega\u00a0Deals", "+44 7700 900123",
])
def test_blocked_sender_is_dropped(sender):
    assert kept((sender, "hello"), ("Ana", "hi")) == ["hi"]


@pytest.mark.parametrize("text", [
    "my PIN is 0000",
    "my pin is 0000",
    "PIN: 0000",
    "line one\nthen the pin",
    "P\u200bIN is 0000",              # invisible character hidden in the word
    "\uff30\uff29\uff2e is 0000",     # full-width letters
    "the bank\naccount number",       # term split across lines
])
def test_blocked_term_drops_the_whole_message(text):
    assert kept(("Ana", text), ("Ana", "hi")) == ["hi"]


def test_blocked_term_matches_whole_words_only():
    assert kept(("Ana", "shopping and pineapple")) == ["shopping and pineapple"]


def test_blocked_count():
    result = apply_privacy(chat(("Mega Deals", "a"), ("Ana", "my pin"), ("Ana", "ok")), RULES)
    assert (result.blocked, len(result.messages)) == (2, 1)


def test_has_blocked_term_for_typed_text():
    assert has_blocked_term("Tell Bo the PIN", RULES)
    assert not has_blocked_term("Call Bo", RULES)


def test_clean_message_cannot_be_made_outside_the_privacy_layer():
    with pytest.raises(TypeError):
        CleanMessage(1, datetime(2026, 1, 1), "Ana", "hi")
    with pytest.raises(PermissionError):
        CleanMessage(1, datetime(2026, 1, 1), "Ana", "hi", "guess")


def rules_file(tmp_path, content):
    path = tmp_path / "rules.json"
    path.write_text(content, encoding="utf-8")
    return path


def test_rules_load(tmp_path):
    assert load_rules(rules_file(tmp_path, RULES.model_dump_json())) == RULES


def test_missing_rules_file_stops_everything(tmp_path):
    with pytest.raises(RulesError):
        load_rules(tmp_path / "nope.json")


@pytest.mark.parametrize("change", [
    lambda r: r.pop("blocked_terms"),
    lambda r: r.update(blocked_sender=["typo in the key"]),
    lambda r: r.update(blocked_terms="PIN"),
    lambda r: r.update(blocked_terms=["  "]),
])
def test_incomplete_or_mistyped_rules_stop_everything(tmp_path, change):
    rules = RULES.model_dump()
    change(rules)
    with pytest.raises(RulesError):
        load_rules(rules_file(tmp_path, json.dumps(rules)))


def test_broken_json_stops_everything(tmp_path):
    with pytest.raises(RulesError):
        load_rules(rules_file(tmp_path, "{oops"))
