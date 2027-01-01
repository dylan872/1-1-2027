# aret

A local web app that checks your WhatsApp exports and email, and shows only what needs you.

- **Chats:** reads exported WhatsApp chats (`.zip` or `.txt`), one-to-one or group.
- **Email:** reads your Gmail inbox and flags emails as urgent or important.
- **Privacy first:** blocked chats, senders and words are dropped before anything goes to Claude.
- **Always flagged:** senders you mark as important, internships, awards and congratulations, with a filter for each.
- **Research:** opens Claude with a question about an opportunity ready to send.
- **Reminders:** a board of open and closed events with what each one needs, saved to a Google Calendar of their own.

## Set up (PowerShell)

    .\.venv\Scripts\python.exe -m pip install -r requirements.txt

For Gmail and reminders, follow [docs/google-setup.md](docs/google-setup.md).

## Run

    powershell -ExecutionPolicy Bypass -File .\start.ps1

Copy your Claude API key, then press Enter when asked. It checks that Claude accepts the key, keeps it
hidden, never saves it, and opens the page. If the key is refused, it says why and asks again.

Then open **Settings** and fill in your name, allowed chats and allowed email senders.
Nothing is allowed until you do.

## Add a chat

1. In WhatsApp on your phone, open the chat and choose **Export chat**, then **Without media**.
2. Get the file into your Downloads folder, for example by sending it to yourself.
3. It appears on the Chats page by itself. Keep its name: it tells aret which chat it is.

To watch another folder, add `"export_folder": "C:/path/to/folder"` to `config/my_rules.json`.

## Present it

Turn on **Demo data** in Settings to show only invented chats and emails. Run each one once
with your key; after that they load from saved results, even offline.

## Test

    .\.venv\Scripts\python.exe -m pytest

Tests use a fake Claude and a fake Google, so they are free and work offline.

[docs/how-it-works.md](docs/how-it-works.md) explains the design.
