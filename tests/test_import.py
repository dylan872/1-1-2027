"""Importing your own export. All chats here are invented; Claude is faked."""

import io
import os
import zipfile
from datetime import datetime, timedelta

import pytest
from test_reminders import SOON, add, google  # noqa: F401
from test_run import claude, web  # noqa: F401

from app import main
from app.privacy import load_rules

NOW = datetime.now()


def line(sender, text, days_ago=1):
    return f"{NOW - timedelta(days=days_ago):%d/%m/%Y, %H:%M} - {sender}: {text}\n"


GROUP = line("Dee", "please call") + line("Ana", "my locker code please") + line("Bo", "please vote")


@pytest.fixture(autouse=True)
def my_rules(monkeypatch, tmp_path):
    path = tmp_path / "my_rules.json"
    rules = load_rules().model_copy(update={
        "my_name": "Dee", "allowed_chats": ["Bo", "Book Club"], "blocked_terms": ["locker"],
    })
    path.write_text(rules.model_dump_json())
    monkeypatch.setattr(main, "MY_RULES_PATH", path)
    return path


def dates(days):
    return {"start": str((NOW - timedelta(days=days)).date()), "end": str(NOW.date())}


def send(filename, data, days=7, content_type="application/octet-stream", **query):
    return web.post("/api/import", params={"filename": filename, **dates(days), **query},
                    content=data if isinstance(data, bytes) else data.encode(),
                    headers={"Content-Type": content_type})


def zipped(**files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, text in files.items():
            archive.writestr(name + ".txt", text)
    return buffer.getvalue()


def test_group_chat_goes_through_the_privacy_layer(claude):  # noqa: F811
    result = send("WhatsApp Chat with Book Club.txt", GROUP).json()
    assert result["counts"] == {"total": 3, "blocked": 1, "skipped": 1, "matched": 1, "sent": 1}
    assert [r["text"] for r in claude.rows()] == ["please vote"]
    assert "locker" not in str(claude.requests)


def test_one_to_one_chat(claude):  # noqa: F811
    result = send("WhatsApp Chat with Bo.txt", line("Dee", "hi") + line("Bo", "can you help?")).json()
    assert result["chat"] == "Bo"
    assert [i["sender"] for i in result["items"]] == ["Bo"]


def test_iphone_zip(claude):  # noqa: F811
    result = send("WhatsApp Chat - Book Club.zip", zipped(_chat=GROUP)).json()
    assert (result["chat"], result["counts"]["sent"]) == ("Book Club", 1)


def test_chat_not_allowed_is_blocked(claude):  # noqa: F811
    result = send("WhatsApp Chat with Mum.txt", GROUP).json()  # allowed only in the sample rules
    assert result["chat_allowed"] is False
    assert claude.requests == []


def test_only_the_chosen_period_is_used(claude):  # noqa: F811
    chat = GROUP + line("Bo", "please, long ago", days_ago=20)
    assert send("Book Club.txt", chat, days=7).json()["counts"]["total"] == 3
    assert send("Book Club.txt", chat, days=30).json()["counts"]["total"] == 4


def test_asks_first_when_my_name_is_not_in_the_chat(claude):  # noqa: F811
    chat = line("Bo", "please vote")
    response = send("Book Club.txt", chat)
    assert response.status_code == 409
    assert response.json()["detail"]["senders"] == ["Bo"]
    assert claude.requests == []
    assert send("Book Club.txt", chat, confirmed=True).json()["counts"]["sent"] == 1


@pytest.mark.parametrize("filename, data", [
    ("_chat.txt", GROUP), ("a.txt", "not a chat"), ("a.zip", b"not a zip"),
    ("a.zip", zipped(one=GROUP, two=GROUP)), ("a.txt", b"\xff\xd8"),
])
def test_bad_files_give_a_clear_error(claude, filename, data):  # noqa: F811
    response = send(filename, data)
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)


def test_too_large(claude, monkeypatch):  # noqa: F811
    monkeypatch.setattr(main, "MAX_BYTES", 10)
    assert send("Book Club.txt", GROUP).status_code == 413


def test_other_websites_cannot_post_here(claude):  # noqa: F811
    assert send("Book Club.txt", GROUP, content_type="text/plain").status_code == 415


def test_missing_rules_block_imports(claude, my_rules):  # noqa: F811
    my_rules.unlink()
    response = send("Book Club.txt", GROUP)
    assert response.status_code == 500
    assert "my_rules.json" in response.json()["detail"]


def test_reminder_titles_use_blocked_terms_from_both_files(google):  # noqa: F811
    assert add("locker code", SOON).status_code == 400
    assert add("the password", SOON).status_code == 400
    assert google.calls == []


def test_example_rules_are_valid_and_allow_nothing():
    rules = load_rules(main.SAMPLES.parent.parent / "config" / "my_rules.example.json")
    assert rules.allowed_chats == []


@pytest.fixture
def folder(tmp_path, my_rules):
    path = tmp_path / "Downloads"
    path.mkdir()
    rules = load_rules(my_rules).model_copy(update={"export_folder": str(path)})
    my_rules.write_text(rules.model_dump_json())
    return path


def save(folder, filename, text, age=0):
    path = folder / filename
    path.write_text(text, encoding="utf-8")
    when = NOW.timestamp() - age
    os.utime(path, (when, when))


def run_export(chat, **changes):
    return web.post("/api/exports/run", json={"chat": chat, **dates(7), **changes})


def export_names():
    return [c["name"] for c in web.get("/api/exports").json()["chats"]]


def test_folder_lists_only_whatsapp_exports_newest_first(folder):
    save(folder, "WhatsApp Chat with Bo.txt", "x", age=50)
    save(folder, "WhatsApp Chat - Book Club.zip", "x", age=10)
    save(folder, "tax return.txt", "private")
    assert export_names() == ["Book Club", "Bo"]
    assert run_export("tax return").status_code == 404


def test_newest_download_of_the_same_chat_is_used(folder, claude):  # noqa: F811
    save(folder, "WhatsApp Chat with Bo.txt", line("Dee", "hi") + line("Bo", "old please"), age=50)
    save(folder, "WhatsApp Chat with Bo (1).txt", line("Dee", "hi") + line("Bo", "new please"))
    assert export_names() == ["Bo"]
    assert [i["text"] for i in run_export("Bo").json()["items"]] == ["new please"]


def test_number_in_a_real_name_is_not_treated_as_an_allowed_chat(folder, claude):  # noqa: F811
    save(folder, "WhatsApp Chat with Bo (1).txt", GROUP)
    assert run_export("Bo (1)").json()["chat_allowed"] is False


def test_first_and_last_day_are_included(folder, claude):  # noqa: F811
    text = line("Dee", "hi", 1) + "".join(line("Bo", f"please {d}", d) for d in (2, 3, 4, 5))
    save(folder, "WhatsApp Chat with Bo.txt", text)
    day = lambda n: str((NOW - timedelta(days=n)).date())  # noqa: E731
    result = run_export("Bo", start=day(4), end=day(3)).json()
    assert {i["text"] for i in result["items"]} == {"please 3", "please 4"}
    assert run_export("Bo", start=day(3), end=day(4)).status_code == 422


def test_missing_folder_is_an_empty_list(folder):
    folder.rmdir()
    assert export_names() == []


def test_too_many_messages_are_not_sent(claude, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.summarise.MAX_MESSAGES", 0)
    result = send("Book Club.txt", GROUP).json()
    assert result["counts"]["sent"] == 0
    assert "fewer days" in result["error"]
    assert claude.requests == []
