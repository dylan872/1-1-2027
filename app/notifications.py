"""Build the list behind the bell. Nothing here contacts Claude."""

import os
from datetime import datetime, timedelta

SOON = timedelta(hours=1)


def note(note_id: str, kind: str, title: str, detail: str, page: str) -> dict:
    return {"id": note_id, "kind": kind, "title": title, "detail": detail, "page": page}


def build(chats: list[dict], email: dict | None, exports: list, reminders: list[dict],
          problems: list[dict], now: datetime) -> list[dict]:
    notes = list(problems)
    for item in (email or {}).get("items", []):
        if item["label"] == "urgent":
            notes.append(note(f"email:{item['id']}:{item['deadline']}", "urgent", item["subject"], item["reason"], "email"))
        elif "internship" in item.get("tags", []):
            notes.append(note(f"internship:{item['id']}", "internship", item["subject"], "Possible internship", "email"))
    for reminder in reminders:
        start = datetime.fromisoformat(reminder["time"])
        if start <= now.astimezone() + SOON:
            notes.append(note(f"reminder:{reminder['id']}:{reminder['time']}", "reminder", reminder["title"], "Reminder due", "reminders"))
    for chat in chats:
        if chat["items"]:
            count = len(chat["items"])
            ids = ",".join(str(i["id"]) for i in chat["items"])
            words = "message needs" if count == 1 else "messages need"
            notes.append(note(f"chat:{chat['chat']}:{ids}", "chat", chat["chat"], f"{count} {words} you", "chats"))
    for export in exports:
        if export.saved >= now - timedelta(days=1):
            notes.append(note(f"export:{export.name}:{export.saved.isoformat()}", "export", export.name, "New chat export ready", "chats"))
    return notes


def setup_problems(settings: dict, rules_ready: bool) -> list[dict]:
    problems = []
    if settings["paused"]:
        problems.append(note("paused", "problem", "aret is paused", "Nothing is sent to Claude until you resume.", "settings"))
    if not os.environ.get("ANTHROPIC_API_KEY"):
        problems.append(note("key", "problem", "Claude is not connected", "Start aret with start.ps1 to add your API key.", "settings"))
    if not settings["demo"] and not rules_ready:
        problems.append(note("rules", "problem", "Set up your rules", "Add your name and the chats or senders you allow.", "settings"))
    return problems
