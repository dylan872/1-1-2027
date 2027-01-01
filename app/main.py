"""The web server: connects the page to the steps in the other files."""

import json
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app import events, google_auth, notifications, store
from app.emails import Email, parse_eml
from app.exports import find_exports
from app.filter import email_tags, find_leads, pick_candidates
from app.gmail import Inbox, read_inbox, read_leads
from app.google_auth import GMAIL, GoogleError, NotConnectedError, open_session
from app.parser import MAX_BYTES, Chat, ChatFormatError, parse_export, parse_file
from app.privacy import (
    MY_RULES_PATH, Rules, RulesError, apply_email_privacy, apply_privacy, load_rules, name_in,
)
from app.reminders import ClashError, open_calendar
from app.schedule import FURTHEST, LENGTH, SEARCH, suggest
from app.summarise import MODEL, SummaryError, summarise
from app.triage import final_label, judge

STATIC = Path(__file__).parent / "static"
SAMPLES = Path(__file__).parent.parent / "data" / "sample"
SAMPLE_EMAILS = SAMPLES / "email"
EXAMPLE_RULES = Path(__file__).parent.parent / "config" / "my_rules.example.json"
# The sample emails are written for this moment, so "urgent" makes sense on any day.
DEMO_NOW = datetime(2027, 1, 11, 9, 0)
TOO_LARGE = "That file is over 20 MB. Export the chat without media."

app = FastAPI(title="aret")
# Only answer when addressed as this computer, so other websites cannot reach aret.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


@app.middleware("http")
async def only_our_page(request: Request, call_next):
    """Stop other websites open in your browser from pressing aret's buttons."""
    from_elsewhere = request.headers.get("sec-fetch-site", "none") not in ("same-origin", "none")
    if request.method not in ("GET", "HEAD") and from_elsewhere:
        return JSONResponse({"detail": "Use the aret page."}, status_code=403)
    response = await call_next(request)
    # Only aret's own files may run on the page, whatever a message contains.
    response.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'"
    return response


app.mount("/static", StaticFiles(directory=STATIC), name="static")


class RunRequest(BaseModel):
    chat: str


class ExportRequest(BaseModel):
    chat: str
    start: date
    end: date
    confirmed: bool = False


class EmailRequest(BaseModel):
    days: int = Field(ge=1, le=30)


class SettingsChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paused: bool | None = None
    demo: bool | None = None
    notifications: bool | None = None


class SeenRequest(BaseModel):
    ids: list[str]


class NewReminder(BaseModel):
    title: str = Field(max_length=200)
    time: datetime
    details: str = Field("", max_length=2000)
    allow_clash: bool = False


class NewTime(BaseModel):
    time: datetime
    allow_clash: bool = False


@app.exception_handler(RulesError)
def rules_error(_: Request, error: RulesError):
    return JSONResponse({"detail": str(error)}, status_code=500)


@app.exception_handler(GoogleError)
def google_error(_: Request, error: GoogleError):
    connected = not isinstance(error, NotConnectedError)
    return JSONResponse({"detail": str(error), "connected": connected}, status_code=400)


@app.exception_handler(ClashError)
def clash_error(_: Request, error: ClashError):
    suggestion = error.suggestion and error.suggestion.isoformat()
    return JSONResponse({"detail": {"message": str(error), "suggestion": suggestion}}, status_code=409)


@app.get("/")
def page():
    return FileResponse(STATIC / "index.html")


@app.get("/api/chats")
def list_chats() -> list[str]:
    return sorted(path.name for path in SAMPLES.glob("*.txt"))


@app.post("/api/run")
def run(request: RunRequest):
    # Comparing with the real list means a made-up path can never be opened.
    if request.chat not in list_chats():
        raise HTTPException(404, "That chat was not found.")
    rules = load_rules()
    try:
        chat = parse_file(SAMPLES / request.chat)
    except ChatFormatError as error:
        raise HTTPException(422, str(error))

    return process(chat, rules, demo=True)


@app.get("/api/exports")
def list_exports():
    folder = Path(load_rules(MY_RULES_PATH).export_folder).expanduser()
    return {
        "folder": str(folder),
        "chats": [{"name": e.name, "saved": e.saved.isoformat()} for e in find_exports(folder)],
    }


@app.post("/api/exports/run")
def run_export(request: ExportRequest):
    folder = Path(load_rules(MY_RULES_PATH).export_folder).expanduser()
    # Looking the name up in the folder means no other file can be opened.
    export = next((e for e in find_exports(folder) if e.name == request.chat), None)
    if export is None:
        raise HTTPException(404, "That export is no longer in the folder.")
    try:
        # A .zip may be large because of photos, but only its text is unpacked.
        if export.path.suffix.lower() == ".txt" and export.path.stat().st_size > MAX_BYTES:
            raise HTTPException(413, TOO_LARGE)
        return run_import(export.filename, export.path, request.start, request.end, request.confirmed)
    except OSError:
        raise HTTPException(422, "That file could not be opened. Try again in a moment.")


@app.post("/api/import")
async def import_chat(request: Request, filename: str, start: date, end: date, confirmed: bool = False):
    """Run your own export. It is held in memory and never written to disk."""
    # Browsers do not let other websites send this type here, so only our page can.
    if request.headers.get("content-type") != "application/octet-stream":
        raise HTTPException(415, "Use the Import button on the page.")
    data = b""
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_BYTES:
            raise HTTPException(413, TOO_LARGE)
    # The rest is slow, so run it in a thread and keep the server responsive.
    return await run_in_threadpool(run_import, filename, data, start, end, confirmed)


def run_import(filename: str, source: bytes | Path, start: date, end: date, confirmed: bool):
    if start > end:
        raise HTTPException(422, "The From date must be before the To date.")
    rules = load_rules(MY_RULES_PATH)
    try:
        chat = parse_export(filename, source)
    except ChatFormatError as error:
        raise HTTPException(422, str(error))

    allowed = name_in(chat.name, rules.allowed_chats)
    wrote_something = any(name_in(m.sender, [rules.my_name]) for m in chat.messages)
    if allowed and not wrote_something and not confirmed:
        # The page asks which sender is you, so your own messages are never sent by mistake.
        senders = sorted({m.sender for m in chat.messages}, key=str.casefold)
        raise HTTPException(409, {"message": "aret does not know which sender is you.", "senders": senders})

    # Both days are included in full.
    chosen = [m for m in chat.messages if start <= m.timestamp.date() <= end]
    return process(Chat(chat.name, chosen), rules)


def process(chat: Chat, rules: Rules, demo: bool = False) -> dict:
    """The one path every chat takes: privacy, then rules, then Claude (or a saved result)."""
    privacy = apply_privacy(chat, rules)
    candidates = pick_candidates(privacy.messages, rules)
    result = {
        "chat": chat.name,
        "chat_allowed": privacy.chat_allowed,
        "counts": {
            "total": len(chat.messages),
            "blocked": privacy.blocked,
            "skipped": len(privacy.messages) - len(candidates),
            "matched": len(candidates),
            "sent": len(candidates),
        },
        "items": [],
        "error": None,
    }

    # The privacy layer has already run, so a saved result can never bring back blocked text.
    messages = [(m.id, m.timestamp, m.sender, m.text) for m in candidates]
    key = store.fingerprint("chat with deadline", MODEL, demo, rules_code(rules), result, messages)
    if saved := store.load_result(key):
        return saved | {"cached": True}

    try:
        items = summarise(candidates, rules.my_name)
    except SummaryError as problem:
        result["error"] = str(problem)
        if not problem.sent:
            result["counts"]["sent"] = 0
        return result

    result["items"] = [
        {
            "id": item.message.id,
            "sender": item.message.sender,
            "time": item.message.timestamp.isoformat(),
            "text": item.message.text,
            "reason": item.reason,
            "deadline": item.deadline and item.deadline.isoformat(),
        }
        for item in items
    ]
    if privacy.chat_allowed:
        store.save_result(key, f"{source_prefix(demo)}chat:{chat.name}", rules_code(rules), result)
    return result


def source_prefix(demo: bool) -> str:
    return "demo:" if demo else "mine:"


def rules_code(rules: Rules) -> str:
    return store.fingerprint(rules.model_dump())


# ---------- email ----------

@app.post("/api/email/run")
def run_email(request: EmailRequest):
    if store.get_settings()["demo"]:
        emails = [parse_eml(p.read_bytes(), p.stem) for p in sorted(SAMPLE_EMAILS.glob("*.eml"))]
        rules = load_rules()
        result = process_email(Inbox(len(emails), emails), rules, demo=True)
        return result | {"leads": show_leads(emails, rules)}
    rules = load_rules(MY_RULES_PATH)
    session = open_session(GMAIL)[0]
    result = process_email(read_inbox(request.days, rules, session), rules, demo=False)
    # Added after saving, so leads are only ever shown.
    try:
        return result | {"leads": show_leads(read_leads(request.days, rules, session), rules)}
    except GoogleError as error:  # keep the main result
        note = f"Other senders were not checked. {error}"
        return result | {"leads": [], "note": " ".join(filter(None, [result["note"], note]))}


def show_leads(emails: list[Email], rules: Rules) -> list[dict]:
    return [
        {
            "sender": e.sender_name,
            "address": e.sender_address,
            "subject": e.subject,
            "received": e.received and e.received.isoformat(),
            "link": e.link,
            "tags": tags,
        }
        for e, tags in find_leads(emails, rules)
    ]


def process_email(inbox: Inbox, rules: Rules, demo: bool) -> dict:
    """The one path every email takes: privacy, then Claude (or a saved result)."""
    now = DEMO_NOW if demo else datetime.now()
    clean = apply_email_privacy(inbox.emails, rules).emails
    result = {
        "counts": {"total": inbox.total, "blocked": inbox.total - len(clean), "sent": len(clean), "ignored": 0},
        "items": [],
        "note": inbox.note,
        "error": None,
    }

    contents = [(e.id, e.sender, e.subject, e.body) for e in clean]
    key = store.fingerprint("email with summary", MODEL, demo, rules_code(rules), contents)
    source = f"{source_prefix(demo)}email"
    if saved := store.load_result(key):
        # The allowed emails are the same, but the number of blocked ones may have changed.
        saved["counts"] |= {"total": result["counts"]["total"], "blocked": result["counts"]["blocked"]}
        saved["note"] = inbox.note
        store.save_result(key, source, rules_code(rules), saved)
        return finish_email(saved, now) | {"cached": True}

    try:
        always = {e.id for e in clean if e.important_sender or email_tags(e, rules)}
        judgements = judge(clean, rules.my_name, now, always)
    except SummaryError as problem:
        result["error"] = str(problem)
        if not problem.sent:
            result["counts"]["sent"] = 0
        return result

    tags = {j.email.id: email_tags(j.email, rules, j.topic) for j in judgements}
    # Your rules win: Claude cannot ignore an important sender or an opportunity.
    flagged = [j for j in judgements if j.label != "ignore" or j.email.important_sender or tags[j.email.id]]
    result["counts"]["ignored"] = len(judgements) - len(flagged)
    result["items"] = [
        {
            "id": j.email.id,
            "sender": j.email.sender,
            "subject": j.email.subject,
            "body": j.email.body,
            "received": j.email.received and j.email.received.isoformat(),
            "link": j.email.link,
            "label": "important" if j.label == "ignore" else j.label,
            "tags": tags[j.email.id],
            "important_sender": j.email.important_sender,
            "reason": j.reason,
            "summary": j.summary,
            "requirements": j.requirements,
            "deadline": j.deadline and j.deadline.isoformat(),
            "quote": j.quote,
        }
        for j in flagged
    ]
    store.save_result(key, source, rules_code(rules), result)
    return finish_email(result, now)


def finish_email(result: dict, now: datetime) -> dict:
    """Work out "urgent" each time, because time passes after a result is saved."""
    items = []
    for item in result["items"]:
        deadline = item["deadline"] and datetime.fromisoformat(item["deadline"])
        items.append(item | {
            "label": final_label(item["label"], deadline, now),
            "passed": bool(deadline and deadline < now),
        })
    # Urgent first, then the soonest deadline, then those without one.
    items.sort(key=lambda i: (i["label"] != "urgent", i["passed"], i["deadline"] or "9999"))
    return result | {"items": items}


# ---------- overview and notifications ----------

def latest() -> tuple[list[dict], dict | None]:
    """The most recent saved results, for the current mode and rules."""
    demo = store.get_settings()["demo"]
    try:
        rules = load_rules() if demo else load_rules(MY_RULES_PATH)
    except RulesError:
        return [], None
    results = store.latest_results(source_prefix(demo), rules_code(rules))
    emails = [r for r in results if "chat" not in r]
    now = DEMO_NOW if demo else datetime.now()
    return [r for r in results if "chat" in r], finish_email(emails[0], now) if emails else None


@app.get("/api/important-senders")
def important_senders() -> list[str]:
    """The sender filters on the Email page."""
    demo = store.get_settings()["demo"]
    return (load_rules() if demo else load_rules(MY_RULES_PATH)).important_email_senders


@app.get("/api/overview")
def overview():
    chats, email = latest()
    return {"chats": chats, "email": email}


@app.get("/api/notifications")
def list_notifications():
    settings = store.get_settings()
    if not settings["notifications"]:
        return []
    exports, reminders, ready = [], [], False
    try:
        rules = load_rules(MY_RULES_PATH)
        ready = bool(rules.allowed_chats or rules.trusted_email_senders())
        if not settings["demo"]:
            exports = find_exports(Path(rules.export_folder).expanduser())
    except RulesError:
        pass
    problems = notifications.setup_problems(settings, ready)
    try:
        reminders = open_calendar().upcoming()
    except GoogleError as error:
        problems.append(notifications.note("google", "problem", "Google Calendar", str(error), "settings"))

    chats, email = latest()
    seen = store.seen_ids()
    notes = notifications.build(chats, email, exports, reminders, problems, datetime.now())
    return [n | {"unread": n["id"] not in seen} for n in notes]


@app.post("/api/notifications/seen")
def notifications_seen(request: SeenRequest):
    store.mark_seen(request.ids)
    return {}


# ---------- settings ----------

@app.get("/api/settings")
def get_settings():
    return store.get_settings()


@app.patch("/api/settings")
def change_settings(change: SettingsChange):
    return store.save_settings(change.model_dump(exclude_none=True))


@app.get("/api/rules")
def get_rules() -> Rules:
    return load_rules(MY_RULES_PATH if MY_RULES_PATH.exists() else EXAMPLE_RULES)


@app.put("/api/rules")
def save_rules(rules: Rules) -> Rules:
    # Write a new file and swap it in, so a crash can never leave half a rules file.
    draft = MY_RULES_PATH.with_suffix(".tmp")
    draft.write_text(json.dumps(rules.model_dump(), indent=2, ensure_ascii=False), encoding="utf-8")
    draft.replace(MY_RULES_PATH)
    return rules


@app.delete("/api/saved")
def clear_saved():
    store.clear_saved()
    return {}


# ---------- Google ----------

@app.get("/api/google")
def google_status():
    return google_auth.connection_status()


@app.post("/api/google/connect")
def google_connect():
    google_auth.sign_in()
    return google_auth.connection_status()


# ---------- reminders ----------

@app.get("/api/events")
def list_events():
    """Open and closed events. Emails are still shown when the calendar cannot be reached."""
    reminders, error, connected = [], None, True
    try:
        reminders = open_calendar().upcoming(days_back=30)
    except GoogleError as problem:
        error, connected = str(problem), not isinstance(problem, NotConnectedError)
    _, email = latest()
    now = datetime.now()
    email_now = DEMO_NOW if store.get_settings()["demo"] else now
    board = events.build(email["items"] if email else [], reminders, now, email_now)
    return {"events": board, "error": error, "connected": connected}


@app.get("/api/suggestions")
def list_suggestions():
    """A free time for each important message or email without a reminder. Nothing is added yet."""
    calendar = open_calendar()
    chats, email = latest()
    now = datetime.now()
    skipped = {i for i in store.seen_ids() if i.startswith("skip:")}
    found = events.to_remind(chats, email["items"] if email else [], calendar.upcoming(days_back=30), skipped, now)
    deadlines = [f["deadline"] and datetime.fromisoformat(f["deadline"]) for f in found]
    busy = taken_times(calendar, now, deadlines) if found else []
    suggestions = []
    for item, deadline in zip(found, deadlines):
        if time := suggest(now, busy, deadline):
            busy.append((time, time + LENGTH))  # so the next one gets a different time
            suggestions.append(item | {"time": time.isoformat()})
    return {"suggestions": suggestions, "main_calendar": calendar.main_calendar}


@app.get("/api/free-time")
def free_time(deadline: datetime | None = None):
    """A free time for one reminder."""
    calendar = open_calendar()
    now = datetime.now()
    if deadline and deadline.tzinfo:
        deadline = deadline.astimezone().replace(tzinfo=None)
    if deadline and deadline <= now:
        deadline = None
    time = suggest(now, taken_times(calendar, now, [deadline]), deadline)
    return {"time": time and time.isoformat(), "main_calendar": calendar.main_calendar}


def taken_times(calendar, now: datetime, deadlines: list[datetime | None]) -> list:
    """Ask once for the whole period that the suggestions could fall in."""
    ends = [min(d, now + FURTHEST) if d else now + SEARCH + timedelta(days=2) for d in deadlines]
    return calendar.busy(now, max(ends))


@app.post("/api/reminders", status_code=201)
def add_reminder(new: NewReminder):
    return open_calendar().add(new.title, new.time, reminder_rules(), new.details, new.allow_clash)


def reminder_rules() -> Rules:
    """A title may come from a sample or your own chat, so block the terms from both files."""
    rules = load_rules()
    if MY_RULES_PATH.exists():
        rules.blocked_terms += load_rules(MY_RULES_PATH).blocked_terms
    return rules


@app.patch("/api/reminders/{reminder_id}")
def move_reminder(reminder_id: str, new: NewTime):
    return open_calendar().move(reminder_id, new.time, new.allow_clash)
