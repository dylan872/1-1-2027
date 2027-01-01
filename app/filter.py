"""Your own rules for what matters, applied in code rather than by Claude."""

from app.emails import Email
from app.privacy import CleanEmail, CleanMessage, Rules, address_in, contains_any, is_blocked_email, name_in

CONGRATULATIONS = ["congratulations", "congratulation", "congrats"]
OPENING = 150  # characters: enough for "Dear Dee," before the first sentence


def pick_candidates(messages: list[CleanMessage], rules: Rules) -> list[CleanMessage]:
    """Keep messages with a keyword or from a priority sender. Skip my own."""
    return [
        m
        for m in messages
        if not name_in(m.sender, [rules.my_name])
        and (name_in(m.sender, rules.priority_senders) or contains_any(m.text, rules.keywords))
    ]


def email_tags(email: CleanEmail | Email, rules: Rules, topic: str = "other") -> list[str]:
    """What an email is about. `topic` is Claude's opinion, which can add a tag but not remove one."""
    text = f"{email.subject}\n{email.body}"
    tags = []
    if topic == "internship" or contains_any(text, rules.internship_words):
        tags.append("internship")
    if topic == "award" or contains_any(text, rules.award_words):
        tags.append("award")
    if contains_any(email.subject, CONGRATULATIONS) or contains_any(email.body[:OPENING], CONGRATULATIONS):
        tags.append("congratulations")
    return tags


def find_leads(emails: list[Email], rules: Rules) -> list[tuple[Email, list[str]]]:
    """Possible opportunities from senders you have not allowed, judged by subject line only.

    These are shown to you, never sent to Claude and never saved.
    """
    leads = []
    for e in emails:
        subject_only = Email(e.id, e.sender_name, e.sender_address, e.subject, "", e.received, e.link)
        known = address_in(e.sender_address, rules.trusted_email_senders())
        tags = email_tags(subject_only, rules)
        if e.sender_address and tags and not known and not is_blocked_email(subject_only, rules):
            leads.append((subject_only, tags))
    return leads
