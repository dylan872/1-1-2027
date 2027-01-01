from datetime import datetime
from pathlib import Path

import pytest

from app.parser import ChatFormatError, parse_chat, parse_file

SAMPLES = Path(__file__).parent.parent / "data" / "sample"


def test_android_line():
    [m] = parse_chat("31/12/2026, 14:05 - Ana: hi", "Test").messages
    assert (m.sender, m.text) == ("Ana", "hi")
    assert m.timestamp == datetime(2026, 12, 31, 14, 5)


def test_iphone_line():
    [m] = parse_chat("[31/12/2026, 14:05:33] Ana: hi", "Test").messages
    assert (m.sender, m.text) == ("Ana", "hi")
    assert m.timestamp == datetime(2026, 12, 31, 14, 5, 33)


def test_dates_are_day_first():
    [m] = parse_chat("03/04/2026, 09:00 - Ana: hi", "Test").messages
    assert (m.timestamp.day, m.timestamp.month) == (3, 4)


@pytest.mark.parametrize("line, hour", [
    ("31/12/26, 2:05 pm - Ana: hi", 14),
    ("31/12/26, 2:05\u202fPM - Ana: hi", 14),   # phones use a special narrow space
    ("[31/12/26, 12:05:00 AM] Ana: hi", 0),
])
def test_two_digit_year_and_12_hour_clock(line, hour):
    [m] = parse_chat(line, "Test").messages
    assert (m.timestamp.year, m.timestamp.hour) == (2026, hour)


def test_multi_line_message_keeps_blank_lines():
    text = "31/12/2026, 14:05 - Ana: list:\n- milk\n\nthanks\n31/12/2026, 14:06 - Bo: ok\n"
    first, second = parse_chat(text, "Test").messages
    assert first.text == "list:\n- milk\n\nthanks"
    assert second.text == "ok"


def test_colons_and_times_inside_text_do_not_start_a_new_message():
    text = "31/12/2026, 14:05 - Ana: note: meet at\n10:30: the gate"
    [m] = parse_chat(text, "Test").messages
    assert m.text == "note: meet at\n10:30: the gate"


def test_system_notices_are_skipped_and_not_glued_to_a_message():
    text = (
        "31/12/2026, 14:00 - Messages and calls are end-to-end encrypted.\n"
        "31/12/2026, 14:05 - Ana: hi\n"
        "31/12/2026, 14:06 - Bo left\n"
        "[31/12/2026, 14:07:00] Group: \u200eMessages and calls are end-to-end encrypted.\n"
    )
    [m] = parse_chat(text, "Test").messages
    assert m.text == "hi"


def test_windows_line_endings_and_invisible_marks():
    text = "\u200e[31/12/2026, 14:05:33] Ana: \u200eimage omitted\r\n[31/12/2026, 14:06:00] Bo: ok\r\n"
    assert [m.text for m in parse_chat(text, "Test").messages] == ["image omitted", "ok"]


def test_ids_are_unique_and_in_order():
    text = "31/12/2026, 14:05 - Ana: a\n31/12/2026, 14:05 - Ana: a"
    assert [m.id for m in parse_chat(text, "Test").messages] == [1, 2]


@pytest.mark.parametrize("text", ["", "   \n", "just some notes\nnot a chat"])
def test_not_a_chat_gives_a_clear_error(text):
    with pytest.raises(ChatFormatError, match="No WhatsApp messages"):
        parse_chat(text, "Test")


def days(*dates):
    text = "\n".join(f"{d}, 14:05 - Ana: hi" for d in dates)
    return [(m.timestamp.month, m.timestamp.day) for m in parse_chat(text, "Test").messages]


def test_month_first_export():
    assert days("12/21/2026") == [(12, 21)]


def test_one_clear_date_settles_the_order_for_the_whole_file():
    assert days("12/9/26", "12/11/26", "12/21/26") == [(12, 9), (12, 11), (12, 21)]
    assert days("9/12/26", "11/12/26", "21/12/26") == [(12, 9), (12, 11), (12, 21)]


def test_unclear_dates_use_the_order_that_runs_forward_in_time():
    assert days("3/11/2026", "4/2/2026") == [(3, 11), (4, 2)]     # month first
    assert days("11/3/2026", "2/4/2026") == [(3, 11), (4, 2)]     # day first


def test_unclear_dates_are_not_read_as_the_future(monkeypatch):
    monkeypatch.setattr("app.parser._today", lambda: datetime(2027, 1, 5))
    assert days("1/3/2027") == [(1, 3)]  # 1 March has not happened yet


def test_date_that_is_wrong_both_ways_gives_a_clear_error():
    with pytest.raises(ChatFormatError, match="Cannot read the date 31/31/2026"):
        parse_chat("31/31/2026, 14:05 - Ana: hi", "Test")


@pytest.mark.parametrize("filename, name", [
    ("WhatsApp Chat with Mum.txt", "Mum"),
    ("WhatsApp Chat - Hackathon Team.txt", "Hackathon Team"),
])
def test_chat_name_comes_from_filename(tmp_path, filename, name):
    path = tmp_path / filename
    path.write_text("31/12/2026, 14:05 - Ana: hi", encoding="utf-8")
    assert parse_file(path).name == name


def test_file_that_is_not_text_gives_a_clear_error(tmp_path):
    path = tmp_path / "photo.txt"
    path.write_bytes(b"\xff\xd8\xff\xe0")
    with pytest.raises(ChatFormatError, match="UTF-8"):
        parse_file(path)


@pytest.mark.parametrize("filename, count", [
    ("WhatsApp Chat with Mum.txt", 20),
    ("WhatsApp Chat with Riverside Residents.txt", 33),
    ("WhatsApp Chat - Hackathon Team.txt", 34),
    ("WhatsApp Chat with Weekend Football.txt", 26),
])
def test_samples_parse_completely(filename, count):
    assert len(parse_file(SAMPLES / filename).messages) == count
