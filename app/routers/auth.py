"""Sign-in: meerpad's magic link + code flow, unchanged apart from the names."""

import html
import re
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, BackgroundTasks, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session as DBSession
from sqlalchemy.orm import aliased

from .. import moves, reminders, when
from ..config import get_settings
from ..database import DB
from ..emailer import send_login_link, send_new_user
from ..example import PEOPLE, build
from ..models import AccessMove, LoginToken, Membership, Project, User, utcnow
from ..naming import validate_pattern
from ..schemas import LoginRequest, ProfileUpdate, UserOut, VerifyCodeRequest
from ..security import (
    SESSION_COOKIE,
    CurrentUser,
    OptionalUser,
    SessionCookie,
    SessionOrTokenUser,
    consume_login_code,
    consume_login_token,
    create_login_code,
    create_login_token,
    create_session,
    delete_session,
    enforce_login_rate,
    enforce_verify_rate,
    new_api_token,
    valid_login_token,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])
settings = get_settings()


def _safe_next(path: str | None) -> str:
    """Only same-site paths: "/s/abc" yes, "//evil.com" and "https://…" no."""
    if not path or not path.startswith("/") or path.startswith("//") or "\\" in path:
        return "/"
    return path[:500]


def _set_session_cookie(response: Response, session_token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        session_token,
        max_age=settings.session_ttl_minutes * 60,
        httponly=True,
        samesite="lax",
        secure=settings.base_url.startswith("https"),
    )


def _client(agent: str) -> str:
    """Where a sign-in happened, from its User-Agent. The CLI names itself
    (cli/meertex/api.py), the desktop app keeps Electron's default."""
    if agent.startswith("meertex-cli/"):
        return "from the CLI"
    if "Electron/" in agent:
        return "in the desktop app"
    return "in a browser"


def _first_sign_in(db: DB, user: User, request: Request, background: BackgroundTasks, way: str) -> None:
    """Keep the account's first sign-in, make its example paper (§19) and
    mail NEW_USER_MAIL_TO where the person comes from (§2, Accounts). The
    update wins only once, so two sign-ins at the same moment make one
    example and send one mail."""
    if user.first_sign_in_at is not None:
        return
    first = (
        db.query(User)
        .filter(User.id == user.id, User.first_sign_in_at.is_(None))
        .update({"first_sign_in_at": utcnow()}, synchronize_session=False)
    )
    db.commit()
    if not first:
        return
    if settings.example_paper:
        # In the request, so that the paper list shows it at once.
        build.create_for(db, user)
    if not settings.new_user_mail_to:
        return
    # Every membership but an owner's is an invite (routers/members.py), and
    # so is an owner's that somebody moved here (moves.py).
    inviter = aliased(User)
    rows = (
        db.query(Membership, Project, inviter)
        .join(Project, Project.id == Membership.project_id)
        .outerjoin(inviter, inviter.id == Membership.added_by)
        .filter(Membership.user_id == user.id, or_(Membership.role != "owner", Membership.added_by != user.id))
        .order_by(Membership.added_at)
        .all()
    )
    invites = [
        (
            (f"{by.name} <{by.email}>" if by.name else by.email) if by else "Somebody",
            project.title or project.name,
            m.role,
            when.day_text(m.added_at),
        )
        for m, project, by in rows
    ]
    signed_in = db.query(func.count(User.id)).filter(User.first_sign_in_at.is_not(None)).scalar()
    # The example's made-up coauthors never sign in, and they wait for nothing.
    # Neither does an invited account whose access moved to another one.
    waiting = (
        db.query(func.count(User.id))
        .filter(User.first_sign_in_at.is_(None), User.email.not_in(PEOPLE),
                User.id.in_(select(Membership.user_id)))
        .scalar()
    )
    agent = request.headers.get("user-agent", "")
    background.add_task(
        send_new_user, settings.new_user_mail_to, user.email, invites, f"{way} {_client(agent)}",
        request.client.host if request.client else "", agent, signed_in, waiting,
    )


@router.post("/login")
def request_login(payload: LoginRequest, db: DB) -> dict:
    """Email a magic sign-in link and a short sign-in code for the same account.
    The CLI (``client="cli"``) asks for the code, the browser takes either.

    The desktop app (electron/) sends ``client="desktop"``. Its link is a
    ``meertex://`` deep link that finishes sign-in inside the app window rather
    than in the user's browser. The code, typed into the window, always works."""
    enforce_login_rate(db, payload.email)
    token = create_login_token(db, payload.email, _safe_next(payload.next))
    code = create_login_code(db, payload.email)
    if payload.client == "desktop":
        link = f"meertex://login?token={token}"
    else:
        link = f"{settings.base_url}/api/auth/callback?token={token}"
    send_login_link(payload.email, link, code)
    return {"ok": True, "message": "Check your email for a sign-in link and code."}


@router.post("/verify-code")
def verify_login_code(
    payload: VerifyCodeRequest, response: Response, request: Request, background: BackgroundTasks, db: DB
) -> dict:
    enforce_verify_rate(db, payload.email)
    user = consume_login_code(db, payload.email, payload.code)
    _set_session_cookie(response, create_session(db, user))
    _first_sign_in(db, user, request, background, "with the sign-in code")
    return {"ok": True, "redirect": "/"}


# The emailed link only shows a button. Mail scanners (Microsoft's Safe Links,
# for one) open every link in a mail, and a link that signed in right away gave
# them a session and counted as the person's first sign-in. They open links but
# do not submit forms, so only the button's POST signs in (DESIGN §2, Accounts).
_CONFIRM_HEADERS = {
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex, nofollow",
    # The token is in the URL.
    "Referrer-Policy": "no-referrer",
}


def _confirm_page(title: str, body: str, status_code: int = 200) -> HTMLResponse:
    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
  <title>{html.escape(title)} · meertex</title>
  <meta name="theme-color" content="#f6f8fa" />
  <link rel="icon" href="/favicon.ico" sizes="any" />
  <link rel="stylesheet" href="/static/css/app.css" />
</head>
<body class="login-body">
  <main class="login-wrap">
    <img class="login-logo" src="/static/img/logo-192.png" alt="meertex" width="64" height="64" />
    <h1>{html.escape(title)}</h1>
{body}
  </main>
</body>
</html>
"""
    return HTMLResponse(page, status_code=status_code, headers=_CONFIRM_HEADERS)


def _paper(db: DBSession, redirect_to: str | None) -> Project | None:
    """The paper an emailed link lands on, to name it on the button's page."""
    m = re.fullmatch(r"/p/([0-9a-f-]{36})", redirect_to or "")
    return db.get(Project, m.group(1)) if m else None


def _is_on(db: DBSession, project: Project, user: User | None) -> bool:
    return user is not None and db.get(Membership, (project.id, user.id)) is not None


def _invited(db: DBSession, lt: LoginToken, paper: Project | None) -> User | None:
    """The account an invite's link stands for. None for a link somebody asked
    for to sign in, and when the account is no longer on the paper."""
    if paper is None or lt.expires_at is not None:
        return None
    invited = db.query(User).filter(User.email == lt.email).one_or_none()
    return invited if _is_on(db, paper, invited) else None


def _dead_link() -> HTMLResponse:
    return _confirm_page(
        "This link does not work",
        '    <div class="login-box">This sign-in link is used up or expired. '
        "Ask for a new one, or sign in with your email.</div>\n"
        '    <div class="login-alt"><a href="/login">Sign in to meertex</a></div>',
        status_code=400,
    )


def _taken(db: DBSession, lt: LoginToken, paper: Project, user: User | None) -> Response:
    """An invite's link whose account is no longer on the paper, most likely
    because the access moved. If it moved to the account this browser is
    signed in to, the link still opens the paper."""
    if _is_on(db, paper, user):
        return RedirectResponse(url=lt.redirect_to, status_code=303, headers=_CONFIRM_HEADERS)
    return _confirm_page(
        "This link does not work",
        f"""    <div class="login-box"><strong>{html.escape(lt.email)}</strong> no longer has access to this paper.
    If you moved it to another account, sign in there.</div>
    <div class="login-alt"><a href="/login">Sign in to meertex</a></div>""",
        status_code=400,
    )


def _move_page(db: DBSession, move: AccessMove, token: str) -> HTMLResponse:
    """What the link of an access move opens (DESIGN §2, Moving access to
    another account)."""
    project = db.get(Project, move.project_id)
    old = db.get(User, move.user_id)
    role = db.get(Membership, (move.project_id, move.user_id)).role
    return _confirm_page(
        "Move a paper to this account",
        f"""    <form class="login-box" method="post" action="/api/auth/callback">
      <p class="mt-0"><strong>{html.escape(old.email)}</strong> moves their access to
      “{html.escape(project.title or project.name)}” to <strong>{html.escape(move.email)}</strong>.</p>
      <p>You become {role}, and {html.escape(old.email)} no longer has access.</p>
      <input type="hidden" name="token" value="{html.escape(token)}" />
      <button class="btn btn-primary btn-block" type="submit">Move it and sign in</button>
    </form>
    <div class="login-alt">Not you? Then ignore this link.</div>""",
    )


def _other_email_form(token: str, invited: str, *, value: str = "", problem: str = "") -> str:
    """The part of an invite's page that takes it with another account."""
    warn = f'\n      <p class="color-danger">{html.escape(problem)}</p>' if problem else ""
    return f"""    <details class="login-alt login-other"{" open" if problem else ""}>
      <summary>Use a different email</summary>
      <form method="post" action="/api/auth/callback/move">
        <p>We send a link to that address. Once you confirm there, the paper is on that account
        and no longer on {html.escape(invited)}.</p>{warn}
        <input type="hidden" name="token" value="{html.escape(token)}" />
        <input class="form-control" type="email" name="email" required placeholder="you@example.com"
          autocomplete="email" aria-label="Your other email" value="{html.escape(value)}" />
        <button class="btn btn-block" type="submit">Send the link</button>
      </form>
    </details>"""


def _sign_in_page(
    lt: LoginToken, paper: Project | None, invited: User | None, user: User | None,
    *, value: str = "", problem: str = "", status_code: int = 200,
) -> HTMLResponse:
    """The button that signs in. An invite can also be taken with another
    account, the one this browser is signed in to or one whose email is typed
    in (DESIGN §2, Moving access to another account)."""
    email, token = html.escape(lt.email), html.escape(lt.token)
    title = html.escape(paper.title or paper.name) if paper else None
    other = f"\n{_other_email_form(lt.token, lt.email, value=value, problem=problem)}" if invited else ""
    if invited and user and user.id != invited.id:
        mine = html.escape(user.email)
        return _confirm_page(
            "Which account?",
            f"""    <div class="login-box">
      <p class="mt-0">The invite to “{title}” went to <strong>{email}</strong>.
      You are signed in as <strong>{mine}</strong>.</p>
      <form method="post" action="/api/auth/callback/move">
        <input type="hidden" name="token" value="{token}" />
        <button class="btn btn-primary btn-block" type="submit">Use {mine}</button>
      </form>
      <p class="form-hint mb-3">The paper moves to this account and is no longer on {email}.</p>
      <form method="post" action="/api/auth/callback">
        <input type="hidden" name="token" value="{token}" />
        <button class="btn btn-block" type="submit">Sign in as {email}</button>
      </form>
    </div>{other}""",
            status_code=status_code,
        )
    what = f"and open “{title}”" if title else "and continue"
    return _confirm_page(
        "Sign in to meertex",
        f"""    <form class="login-box" method="post" action="/api/auth/callback">
      <p class="mt-0">You sign in as <strong>{email}</strong> {what}.</p>
      <input type="hidden" name="token" value="{token}" />
      <button class="btn btn-primary btn-block" type="submit">Sign in</button>
    </form>{other}
    <div class="login-alt">Not you? Then ignore this link.</div>""",
        status_code=status_code,
    )


@router.get("/callback")
def login_callback_page(token: str, db: DB, user: OptionalUser) -> Response:
    """The page an emailed link opens. It changes nothing and only offers the
    buttons that sign in or move the access."""
    lt = valid_login_token(db, token)
    if lt is None:
        return _dead_link()
    move = db.query(AccessMove).filter(AccessMove.token == token).one_or_none()
    if move is not None:
        return _move_page(db, move, token)
    paper = _paper(db, lt.redirect_to)
    invited = _invited(db, lt, paper)
    if paper is not None and lt.expires_at is None and invited is None:
        return _taken(db, lt, paper, user)
    return _sign_in_page(lt, paper, invited, user)


@router.post("/callback/move")
def take_with_another_account(
    token: Annotated[str, Form()], background: BackgroundTasks, db: DB, user: OptionalUser,
    email: Annotated[str, Form()] = "",
) -> Response:
    """Take an invite with another account than the one it was sent to. The
    account this browser is signed in to gets it at once. For a typed
    ``email`` the link mailed there does it, so a mistyped one costs nothing."""
    lt = valid_login_token(db, token)
    if lt is None:
        return _dead_link()
    paper = _paper(db, lt.redirect_to)
    if paper is None or lt.expires_at is not None:
        return _dead_link()
    invited = _invited(db, lt, paper)
    if invited is None:
        # Also a second click on the button.
        return _taken(db, lt, paper, user)
    typed = email.strip().lower()
    if user is not None and user.id != invited.id and typed in ("", user.email):
        moves.finish(db, paper.id, invited, user, background)
        return RedirectResponse(url=lt.redirect_to, status_code=303)
    try:
        typed = TypeAdapter(EmailStr).validate_python(typed).lower()
    except ValidationError:
        return _sign_in_page(
            lt, paper, invited, user, value=typed, problem="That is not an email address.", status_code=422
        )
    try:
        moves.start(db, paper, invited, typed)
    except HTTPException as exc:
        # The invited address itself, or too many tries.
        return _sign_in_page(
            lt, paper, invited, user, value=typed, problem=exc.detail, status_code=exc.status_code
        )
    return _confirm_page(
        "Check your email",
        f"""    <div class="login-box">
      <p class="mt-0">We sent a link to <strong>{html.escape(typed)}</strong>.
      “{html.escape(paper.title or paper.name)}” moves to that account when you confirm it there.</p>
      <p>Until then the invite stays on {html.escape(lt.email)}.</p>
    </div>
    <div class="login-alt"><a href="/api/auth/callback?token={html.escape(token)}">Wrong address? Go back</a></div>""",
    )


@router.post("/callback")
def login_callback(
    token: Annotated[str, Form()], request: Request, background: BackgroundTasks, db: DB
) -> Response:
    """Consume a magic link, establish a session cookie, and redirect into the
    app. The link of an access move moves the access first."""
    user, redirect_to = consume_login_token(db, token)
    move = db.query(AccessMove).filter(AccessMove.token == token).one_or_none()
    if move is not None:
        moves.finish(db, move.project_id, db.get(User, move.user_id), user, background)
    session_token = create_session(db, user)
    # Only the links of invites (routers/members.py) and of access moves
    # (moves.py) never expire.
    invite = db.get(LoginToken, token).expires_at is None
    _first_sign_in(db, user, request, background, "with the invite link" if invite else "with a sign-in link")
    # 303, so the browser follows with a GET.
    resp = RedirectResponse(url=_safe_next(redirect_to), status_code=303)
    _set_session_cookie(resp, session_token)
    return resp


@router.get("/me", response_model=UserOut)
def me(user: SessionOrTokenUser) -> UserOut:
    return user


@router.patch("/me", response_model=UserOut)
def update_me(payload: ProfileUpdate, db: DB, user: SessionOrTokenUser) -> UserOut:
    data = payload.model_dump(exclude_unset=True)
    if data.get("timezone") is not None:
        try:
            ZoneInfo(data["timezone"])
        except (ZoneInfoNotFoundError, ValueError):
            raise HTTPException(status_code=422, detail="Unknown timezone")
        user.timezone = data["timezone"]
    if "name" in data:
        user.name = (data["name"] or "").strip() or None
    if data.get("naming_pattern") is not None:
        pattern = data["naming_pattern"].strip()
        problem = validate_pattern(pattern)
        if problem:
            raise HTTPException(status_code=422, detail=problem)
        user.naming_pattern = pattern
    if data.get("writing_days") is not None:
        user.writing_days = data["writing_days"]
    if data.get("reminders") is not None:
        user.reminders = data["reminders"]
    if data.get("reminder_days") is not None:
        try:
            user.reminder_days = reminders.clean_days(data["reminder_days"])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    if data.get("reminder_hour") is not None:
        user.reminder_hour = data["reminder_hour"]
    if data.get("mention_mails") is not None:
        user.mention_mails = data["mention_mails"]
    db.commit()
    db.refresh(user)
    return user


@router.post("/api-token", response_model=UserOut)
def ensure_api_token(db: DB, user: CurrentUser) -> UserOut:
    """Create the user's API token if they don't have one yet."""
    if not user.api_token:
        user.api_token = new_api_token()
        db.commit()
        db.refresh(user)
    return user


@router.post("/api-token/rotate", response_model=UserOut)
def rotate_api_token(db: DB, user: CurrentUser) -> UserOut:
    """Replace the API token (invalidates the old one)."""
    user.api_token = new_api_token()
    db.commit()
    db.refresh(user)
    return user


@router.post("/logout")
def logout(response: Response, db: DB, meertex_session: SessionCookie = None) -> dict:
    delete_session(db, meertex_session)
    response.delete_cookie(SESSION_COOKIE)
    return {"ok": True}
