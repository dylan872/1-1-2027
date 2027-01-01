"""Sign in to Google once, for both Calendar and Gmail.

Calendar access covers only the calendar aret creates, plus when you are busy in your main one. Gmail access is read-only:
aret cannot send, change or delete email.

Use the Connect button on the page, or run:  python -m app.google_auth
"""

import json
import os
import threading
import time
from pathlib import Path
from urllib.parse import quote

import requests
from google.auth.exceptions import GoogleAuthError, RefreshError
from google.auth.transport.requests import AuthorizedSession
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

ROOT = Path(__file__).parent.parent
CLIENT_FILE = ROOT / "google_client.json"  # downloaded from Google Cloud
TOKEN_FILE = ROOT / "google_token.json"  # written when you sign in

CALENDAR = "https://www.googleapis.com/auth/calendar.app.created"
GMAIL = "https://www.googleapis.com/auth/gmail.readonly"
FREEBUSY = "https://www.googleapis.com/auth/calendar.freebusy"  # when you are busy, not why
FREEBUSY_URL = "https://www.googleapis.com/calendar/v3/freeBusy"
CALENDARS_URL = "https://www.googleapis.com/calendar/v3/calendars"

# Google lets you untick a permission. Without this, doing so would be an error.
os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")

RETRY_WAITS = (0.5, 2)  # seconds to wait before the second and third try

_signing_in = threading.Lock()


class GoogleError(Exception):
    """Something the user should read."""


class NotConnectedError(GoogleError):
    """Google sign-in is missing, has expired, or lacks a permission."""


class TemporaryError(GoogleError):
    """A dropped connection or a busy Google. Trying again may work."""


class AlreadyThereError(GoogleError):
    """Google already has an item with this id."""


def _read_token() -> dict:
    try:
        return json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise NotConnectedError("Google is not connected yet.") from None
    except (OSError, ValueError):
        raise NotConnectedError("The saved Google sign-in is damaged. Connect again.") from None


def _granted(saved: dict) -> list[str]:
    return saved.get("granted") or saved["google"]["scopes"]


def open_session(scope: str) -> tuple[AuthorizedSession, dict]:
    """A signed-in connection, if you gave this permission."""
    saved = _read_token()
    try:
        granted = _granted(saved)
        if scope not in granted:
            name = "Gmail" if scope == GMAIL else "Google Calendar"
            raise NotConnectedError(f"{name} is not connected yet.")
        return AuthorizedSession(Credentials.from_authorized_user_info(saved["google"], granted)), saved
    except (ValueError, KeyError, TypeError, AttributeError):
        raise NotConnectedError("The saved Google sign-in is damaged. Connect again.") from None


def connection_status() -> dict:
    try:
        granted = _granted(_read_token())
    except (NotConnectedError, KeyError, TypeError, AttributeError):
        granted = []
    return {"client_file": CLIENT_FILE.exists(), "calendar": CALENDAR in granted, "gmail": GMAIL in granted, "busy": FREEBUSY in granted}


def google_call(session, method: str, url: str, **kwargs) -> dict:
    """Ask Google, and try again after a short wait if the connection drops or Google is busy."""
    # Repeating a POST could add something twice, unless it carries its own id.
    repeatable = method != "POST" or url == FREEBUSY_URL or "id" in kwargs["json"]
    for wait in RETRY_WAITS if repeatable else ():
        try:
            return _call_once(session, method, url, **kwargs)
        except TemporaryError:
            time.sleep(wait)
    return _call_once(session, method, url, **kwargs)


def _call_once(session, method: str, url: str, **kwargs) -> dict:
    try:
        response = session.request(method, url, timeout=15, **kwargs)
    except RefreshError as error:
        if error.retryable:
            raise TemporaryError("Google is busy. Try again in a minute.") from None
        raise NotConnectedError("Google sign-in has expired. Connect again.") from None
    except (requests.RequestException, GoogleAuthError):
        raise TemporaryError("Could not reach Google. Check your internet connection.") from None
    status = response.status_code
    if status == 401:
        raise NotConnectedError("Google sign-in has expired. Connect again.")
    if status == 403 and "accessNotConfigured" in str(response.json()):
        raise GoogleError("This Google API is switched off. Enable it in your Google Cloud project.")
    if status == 429 or status >= 500 or (status == 403 and "ratelimitexceeded" in str(response.json()).casefold()):
        raise TemporaryError(f"Google is busy ({status}). Try again in a minute.")
    if status == 409:
        raise AlreadyThereError("Google already has that item.")
    if status in (404, 410):
        raise GoogleError("Google could not find that item.")
    if not response.ok:
        raise GoogleError(f"Google returned an error ({status}).")
    return response.json()


def sign_in() -> None:
    """Open the browser, ask for permission, and save the result."""
    if not CLIENT_FILE.exists():
        raise GoogleError(f"{CLIENT_FILE.name} not found. See docs/google-setup.md.")
    if not _signing_in.acquire(blocking=False):
        raise GoogleError("A Google sign-in is already open in your browser.")
    try:
        flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_FILE), [CALENDAR, GMAIL, FREEBUSY])
        # "consent" makes Google send a long-lasting sign-in every time.
        credentials = flow.run_local_server(port=0, prompt="consent", timeout_seconds=180)
        granted = list(credentials.granted_scopes or credentials.scopes)
        calendar_id = _calendar_id(AuthorizedSession(credentials)) if CALENDAR in granted else None
        saved = {"calendar_id": calendar_id, "granted": granted, "google": json.loads(credentials.to_json())}
        TOKEN_FILE.write_text(json.dumps(saved), encoding="utf-8")
    except GoogleError:
        raise
    except Exception:  # closed window, refused permission, damaged file: same advice for all
        raise GoogleError("Google sign-in was not finished. Try again.") from None
    finally:
        _signing_in.release()


def _calendar_id(session) -> str:
    """Reuse the calendar from last time if this account still has it, or make one."""
    try:
        old = _read_token()["calendar_id"]
        google_call(session, "GET", f"{CALENDARS_URL}/{quote(old, safe='')}")
        return old
    except TemporaryError:
        raise  # a second calendar would hide the reminders in the first
    except (GoogleError, KeyError, TypeError):
        pass
    return google_call(session, "POST", CALENDARS_URL, json={"summary": "aret"})["id"]


if __name__ == "__main__":
    try:
        sign_in()
        print("Connected:", connection_status())
    except GoogleError as error:
        raise SystemExit(str(error))
