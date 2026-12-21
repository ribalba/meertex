"""Email delivery (meerpad's, rebranded).

If ``smtp_host`` is configured the message is sent via SMTP. Otherwise it is
printed to the console, so the app is fully usable in development without an
email provider.
"""

import smtplib
import textwrap
from email.message import EmailMessage
from email.utils import formataddr

from .config import get_settings
from .example import made_up

settings = get_settings()

APP_NAME = "meertex"
SIGNATURE = f"-- \n{APP_NAME} · {settings.base_url}"


def _compose(subject: str, body: str) -> tuple[str, str]:
    full_subject = f"{APP_NAME} · {subject}"
    full_body = f"{textwrap.dedent(body).strip()}\n\n{SIGNATURE}"
    return full_subject, full_body


def deliver(to: str, subject: str, body: str) -> None:
    """Send a mail and raise when the mail server does not take it, for a
    caller that tries again later."""
    if made_up(to):
        # The example paper's coauthors (app/example) have no mailbox.
        return
    full_subject, full_body = _compose(subject, body)

    if not settings.smtp_host:
        _print_to_console(to, full_subject, full_body)
        return

    msg = EmailMessage()
    msg["From"] = formataddr((APP_NAME, settings.email_from))
    msg["To"] = to
    msg["Subject"] = full_subject
    # Disable Brevo/Sendinblue (Mailin) open and click tracking on a per-email basis.
    msg["X-Mailin-Track"] = "false"
    msg["X-Mailin-Track-Clicks"] = "false"
    msg["X-Mailin-Track-Opens"] = "false"
    msg.set_content(full_body)

    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
        if settings.smtp_use_tls:
            smtp.starttls()
        if settings.smtp_user:
            smtp.login(settings.smtp_user, settings.smtp_password)
        smtp.send_message(msg)


def send_email(to: str, subject: str, body: str) -> None:
    """Send a mail, or print it when the mail server does not take it."""
    try:
        deliver(to, subject, body)
    except Exception as exc:  # noqa: BLE001 - never let email failure break a request
        print(f"[emailer] SMTP send failed ({exc!r}); falling back to console:")
        _print_to_console(to, *_compose(subject, body))


def _print_to_console(to: str, subject: str, body: str) -> None:
    banner = "=" * 70
    print(
        f"\n{banner}\n[EMAIL] From: {APP_NAME} <{settings.email_from}>\nTo: {to}\n"
        f"Subject: {subject}\n{'-' * 70}\n{body}\n{banner}\n",
        flush=True,
    )


def send_login_link(to: str, link: str, code: str) -> None:
    """Both ways to sign in: the magic link, and the code to type in by hand
    (the CLI only ever uses the code)."""
    send_email(
        to,
        "Your sign-in link",
        f"""
        Hi,

        Click the link below to sign in to {APP_NAME}:

        {link}

        Or enter this code on the sign-in screen:

            {code}

        Both expire in {settings.login_token_ttl_minutes} minutes.

        If you didn't request this, you can ignore this email.
        """,
    )


def send_invite(to: str, inviter: str, project_title: str, role: str, link: str) -> None:
    """Someone added you to a project. The link signs you in and lands on it."""
    send_email(
        to,
        f"{inviter} added you to {project_title}",
        f"""
        Hi,

        {inviter} added you to the paper "{project_title}" as {role}.

        Open it here (the link also signs you in):

        {link}

        You can also sign in at {settings.base_url} with this email address.
        If you use {APP_NAME} with another address, open the link and enter it there.
        """,
    )


def send_access_move(to: str, who: str, project_title: str, role: str, link: str) -> None:
    """Someone moves their access to a project to the account ``to`` (DESIGN
    §2, Moving access to another account). The link asks before it does."""
    send_email(
        to,
        f"Move {project_title} to this account",
        f"""
        Hi,

        {who} wants to move their access to the paper "{project_title}" to this email address. You become {role}, and the old account no longer has access.

        Confirm it here (the link also signs you in):

        {link}

        Nothing changes until you do. If you don't know what this is about, you can ignore this email.
        """,
    )


def send_access_moved(to: str, who: str, project_title: str, new: str, role: str, link: str) -> None:
    """Tells the owner that a member's access is on another account now
    (DESIGN §2, Moving access to another account). ``link`` is the paper's
    Access page."""
    send_email(
        to,
        f"{who} moved their access to {project_title}",
        f"""
        Hi,

        {who} moved their access to your paper "{project_title}" to another account. {new} is {role} now, and the old account no longer has access.

        If that is not right, you can change the role or remove the account here:

        {link}
        """,
    )


def send_new_user(
    to: str, email: str, invites: list[tuple[str, str, str, str]], way: str, address: str, agent: str,
    signed_in: int, waiting: int,
) -> None:
    """Somebody signed in for the first time (DESIGN §2, Accounts). Goes to
    NEW_USER_MAIL_TO and says where they come from. ``invites`` holds the
    inviter, the paper, the role and the day of each invite, and is empty
    for somebody who signed up on their own."""
    parts = [f"{email} signed in to {APP_NAME} for the first time."]
    if invites:
        parts.append("\n".join(
            f'{inviter} invited them to "{title}" as {role} on {day}.' for inviter, title, role, day in invites
        ))
    else:
        parts.append("Nobody invited them. They signed up on their own.")
    parts.append(
        f"They signed in {way}.\n"
        f"Their IP address is {address or 'unknown'} and their user agent is {agent or 'unknown'}."
    )
    count = f"{signed_in} {'account has' if signed_in == 1 else 'accounts have'} signed in so far."
    if waiting:
        count += f" {waiting} invited {'person has' if waiting == 1 else 'people have'} not signed in yet."
    parts.append(count)
    send_email(to, f"New user {email}", "\n\n".join(parts))


# --- Reviews (DESIGN §13) --------------------------------------------------------

THREAD_EVENTS = {
    "comment": "{actor} commented on {title}",
    "reply": "{actor} replied on {title}",
    "resolved": "{actor} resolved a thread on {title}",
    "applied": "{actor} applied a suggestion on {title}",
    "accepted": "{actor} accepted a thread on {title}",
    "reopened": "{actor} reopened a thread on {title}",
}
# The same, for the people the comment or the note @-mentions (§13, Mentions).
MENTION_EVENTS = {
    "comment": "{actor} mentioned you in a comment on {title}",
    "reply": "{actor} mentioned you in a reply on {title}",
    "edited": "{actor} mentioned you in a comment on {title}",
    "resolved": "{actor} resolved a thread on {title} and mentioned you",
    "accepted": "{actor} accepted a thread on {title} and mentioned you",
    "reopened": "{actor} reopened a thread on {title} and mentioned you",
}
QUOTE_LINES = 8
QUOTE_CHARS = 600


def _quoted(text: str) -> str:
    """The first lines of a span, each behind "> " as mail quotes are."""
    short = text if len(text) <= QUOTE_CHARS else text[:QUOTE_CHARS] + "…"
    lines = short.splitlines() or [""]
    if len(lines) > QUOTE_LINES:
        lines = [*lines[:QUOTE_LINES], "…"]
    return "\n".join(f"> {line}".rstrip() for line in lines)


def _why_mentioned(actor: str) -> str:
    base = settings.base_url.rstrip("/")
    return f"You get this mail because {actor} mentioned you. Turn these mails off at {base}/settings#mentions."


def send_review_comment(
    to: str, reviewer: str, project_title: str, first: bool, where: str, quote: str, text: str, link: str
) -> None:
    """A reviewer commented in their review, and the comment starts a sitting:
    it is the review's first (``first``), or the first after a pause. The
    other comments of a sitting mail nobody, so a long review is one mail.
    Goes to the owner and the editors, ``link`` is the review."""
    if first:
        subject = f"{reviewer} started a review of {project_title}"
        headline = f'{reviewer} started a review of "{project_title}" with this comment.'
    else:
        subject = f"{reviewer} commented in their review of {project_title}"
        headline = f'{reviewer} is back at their review of "{project_title}" with this comment.'
    parts = [headline, f"{where}\n{_quoted(quote)}" if quote else where]
    if text.strip():
        parts.append(text.strip())
    parts.append("More comments may follow without a mail each. Open the review to read and answer them.")
    parts.append(link)
    send_email(to, subject, "\n\n".join(parts))


def send_review_request(
    to: str, requester: str, project_title: str, version: str | None, note: str, link: str,
    *, at_start: bool = False,
) -> None:
    """An author asks a member to review the paper, on a version (its label),
    on the text as it was then, or (``at_start``) on the text as it reads when
    the review starts. The link starts the review."""
    if at_start:
        what, where = f'"{project_title}"', "on the text as it reads when you open it"
    elif version:
        what, where = f'the version "{version}" of "{project_title}"', "there"
    else:
        what, where = f'"{project_title}" as it reads now', "there"
    parts = [f"{requester} asked you to review {what}."]
    if note.strip():
        parts.append(note.strip())
    parts.append(
        f"The link starts your review {where}. Everybody on the paper sees your comments as soon as you"
        " write them. There is nothing to submit at the end."
    )
    parts.append(link)
    send_email(to, f"{requester} asked you to review {project_title}", "\n\n".join(parts))


def send_thread_event(
    to: str, actor: str, project_title: str, event: str, where: str, quote: str, text: str, link: str
) -> None:
    """Something happened in a thread: ``event`` is a key of THREAD_EVENTS.
    ``where`` names the file and lines, ``text`` is the comment or the note."""
    headline = THREAD_EVENTS.get(event, "{actor} wrote on {title}")
    parts = [headline.format(actor=actor, title=f'"{project_title}"') + "."]
    parts.append(f"{where}\n{_quoted(quote)}" if quote else where)
    if text.strip():
        parts.append(text.strip())
    parts.append("Open the thread to answer.")
    parts.append(link)
    send_email(to, headline.format(actor=actor, title=project_title), "\n\n".join(parts))


def send_mention(
    to: str, actor: str, project_title: str, event: str, where: str, quote: str, text: str, link: str
) -> None:
    """``send_thread_event`` for somebody the comment or the note mentions.
    It takes the place of that mail, so nobody gets both."""
    headline = MENTION_EVENTS.get(event, "{actor} mentioned you on {title}")
    parts = [headline.format(actor=actor, title=f'"{project_title}"') + "."]
    parts.append(f"{where}\n{_quoted(quote)}" if quote else where)
    if text.strip():
        parts.append(text.strip())
    parts.append("Open the thread to answer.")
    parts.append(link)
    parts.append(_why_mentioned(actor))
    send_email(to, f"{actor} mentioned you on {project_title}", "\n\n".join(parts))
