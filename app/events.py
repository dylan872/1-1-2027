"""The board on the Reminders page: emails with something to apply for or hand in, plus your reminders.

Nothing here contacts Claude. It only arranges results that are already saved.
"""

from datetime import datetime, timedelta

from app.store import fingerprint

WEEK = timedelta(days=7)
OPPORTUNITIES = {"internship", "award"}


def build(emails: list[dict], reminders: list[dict], now: datetime, email_now: datetime) -> list[dict]:
    """`email_now` differs from `now` only in demo mode, where the emails have their own date."""
    board, unused = [], list(reminders)
    for e in emails:
        if not e["deadline"] and not OPPORTUNITIES & set(e["tags"]):
            continue  # an email to answer, not an event
        # A reminder made from an email has the same title, so show the two as one card.
        reminder = next((r for r in reversed(unused) if r["title"] == e["subject"][:200].strip()), None)
        if reminder:
            unused.remove(reminder)
        board.append({
            "id": e["id"], "kind": "email", "title": e["subject"], "from": e["sender"], "tags": e["tags"],
            "important_sender": e["important_sender"], "time": e["deadline"], "link": e["link"],
            "reason": e["reason"], "summary": e.get("summary", ""), "requirements": e["requirements"], "details": e["body"],
            "reminder": reminder, "group": _group(e["deadline"], email_now),
        })
    for r in unused:
        board.append({
            "id": r["id"], "kind": "reminder", "title": r["title"], "from": "", "tags": [],
            "important_sender": None, "time": r["time"], "link": r["link"],
            "reason": "", "summary": "", "requirements": [], "details": r["details"],
            "reminder": r, "group": _group(r["time"], now),
        })
    return sorted(board, key=_order)


def to_remind(chats: list[dict], emails: list[dict], reminders: list[dict], skipped: set[str], now: datetime) -> list[dict]:
    """Important messages and emails that have no reminder yet, soonest deadline first."""
    found = []
    for chat in chats:
        for item in chat["items"]:
            # .get() because results saved by an older version have no deadline.
            found.append(_suggestion(chat["chat"], item["text"].split("\n")[0], item.get("deadline"), item["reason"]))
    for e in emails:
        if not e["passed"]:
            needed = [f"- {r}" for r in e.get("requirements", [])]
            found.append(_suggestion(e["sender"], e["subject"] or "(no subject)", e["deadline"], "\n".join([e["reason"], *needed])))

    have = {r["title"] for r in reminders}
    open_ones = [
        f for f in found
        if f["title"] not in have and f["key"] not in skipped
        and not (f["deadline"] and datetime.fromisoformat(f["deadline"]) <= now)
    ]
    return sorted(open_ones, key=lambda f: f["deadline"] or "9999")


def _suggestion(source: str, title: str, deadline: str | None, details: str) -> dict:
    title = title[:200].strip()
    key = "skip:" + fingerprint(source, title, deadline)
    return {"key": key, "title": title, "from": source, "deadline": deadline, "details": details[:2000]}


def _group(time: str | None, now: datetime) -> str:
    if not time:
        return "No closing date"
    left = _moment(time) - now.astimezone()
    if left < timedelta(0):
        return "Closed"
    return "This week" if left <= WEEK else "Later"


def _order(event: dict) -> tuple:
    """Open first with the soonest at the top, then closed with the newest at the top."""
    closed = event["group"] == "Closed"
    seconds = _moment(event["time"]).timestamp() if event["time"] else float("inf")
    return closed, -seconds if closed else seconds


def _moment(time: str) -> datetime:
    return datetime.fromisoformat(time).astimezone()
