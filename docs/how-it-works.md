# How aret works

    chats:  .zip/.txt -> parser -> privacy -> filter -> summarise (Claude) -> page
    email:  Gmail     -> emails -> privacy ----------> triage    (Claude) -> page
                                                       reminders -> Google Calendar

| File | Job |
|---|---|
| `app/parser.py` | Reads a WhatsApp export. A line starting with a date begins a new message. |
| `app/exports.py` | Finds exports in your Downloads folder by file name. |
| `app/emails.py` | Turns an email into sender, subject, body and date. Ignores attachments. |
| `app/gmail.py` | Asks Gmail for recent emails and opens only those from allowed senders. Reads just the subject and sender of possible opportunities from others. |
| `app/privacy.py` | The gate. Drops blocked items and removes addresses and phone numbers from email. |
| `app/filter.py` | Your own rules: which chat messages to keep, and which emails are internships, awards or congratulations. |
| `app/summarise.py` | Picks chat messages needing action. Holds the only code that sends Claude your messages. |
| `app/check_key.py` | Lets `start.ps1` test your API key before aret starts. Sends only "hello". |
| `app/triage.py` | Labels emails urgent, important or ignore, and checks the deadlines. |
| `app/store.py` | The SQLite database: settings, saved results, read notifications. |
| `app/schedule.py` | Finds a free time for a reminder, in the daytime and before the deadline. |
| `app/deadlines.py` | Accepts a deadline only if its words are really in the message or email. |
| `app/events.py` | Arranges email deadlines and reminders into the open and closed board. |
| `app/notifications.py` | Builds the list behind the bell. |
| `app/google_auth.py` | Google sign-in. `app/reminders.py` uses it for Calendar. |
| `app/main.py` | Web routes that join the steps together. |

## The privacy gate

- Only `privacy.py` can create a `CleanMessage` or `CleanEmail`, and the Claude steps refuse
  anything else.
- If a rules file is missing or has a mistake, nothing is processed.
- An email sender must match an allowed address or exact domain. The display name is not trusted.
- Important senders count as allowed, but blocked senders and terms still win.
- Emails from other senders are matched by subject only. They are shown on the page, and are never
  sent to Claude by aret, and never saved.
- Reminder titles and details get the blocked-terms check before going to Google.
- If aret cannot tell which sender is you, it asks before sending, so your own messages stay private.
- Pause is checked inside `ask_claude()`, the only function that sends Claude your messages.
- Messages go only to api.anthropic.com. The address is fixed in the code, so settings left by other
  tools cannot send them elsewhere.
- This prevents mistakes in the code. It cannot stop someone who edits the code on purpose.

## What leaves the laptop

- **To Claude:** chat messages matching your rules, and emails from allowed senders. Senders
  become "Person 1" and your name becomes `[you]`. Other names inside the text are still sent.
  Phone numbers and addresses are removed from email, but not from chats.
- **To Google:** reminder titles, times and details, only when you press Add or Save.
- **To claude.ai, only when you press a Research button:** the subject line and the sender's address or
  domain, in your browser. Paused means the button does nothing.

## What Claude decides, and what aret checks

- Claude returns ids and reasons, and aret looks up the original text. Claude cannot invent a message.
- A deadline counts only if Claude's quote is really in the email. The quote is shown beside it.
- "Urgent" is worked out by aret from the deadline: within 48 hours, or it is only important.
- An email from an important sender, or about an internship, an award or congratulations, is always
  flagged, even if Claude says to ignore it.
- The short summary on each card is Claude's own wording and is not checked. The full email is one click away.
- A requirement is shown only if its words are really in the email.
- An email Claude forgets to label is flagged as important, not lost.

## What is saved

`data/aret.db` keeps flagged items for 30 days. Each result has a fingerprint made from its
input and your rules. The same input loads instantly; changed rules delete the old results.
Blocked text is never saved, and git ignores the file.

## Suggested reminders and taken times

- Every important message or email without a reminder gets a suggestion. You choose which to add.
- The time is about a day before the deadline, or tomorrow morning if there is none, between 8:00
  and 21:00. aret moves it until it finds a free 15 minutes.
- Saving checks again. If the time is taken, aret offers the next free one, or you can keep both.
- Google tells aret only when your main calendar is busy, never what the events are. Your other
  calendars, and all-day events marked "free", are not checked.

## When the connection drops

Each request to Google is tried up to three times. A new reminder carries its own id, so trying
again cannot add it twice. If Gmail still fails, the Email page shows your last check.

## Known limits

- An important domain matches exactly: `uni.org` does not include `students.uni.org`. Add both.
- "Award" is matched as a word, so an advert from an allowed sender that uses it is flagged too.
- An important chat message with no keyword is missed. This is the cost of sending less.
- Claude does not see your own replies, so it may list something you have already handled.
- Blocked terms match exact words. "PIN" does not catch "P.I.N." or a photo of one.
- A forged email can claim an allowed address. Gmail catches most of these as spam.
- At most 100 emails are checked at once.
- Dates can be day first or month first. aret works it out for each file. A very short chat
  where every date fits both ways, such as 3/4, is read day first.
