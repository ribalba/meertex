"""Moving a person's access to a paper to another account (DESIGN §2, Moving
access to another account).

A move needs proof of both accounts. Whoever starts it is signed in to the one
that has the access, or holds its invite link. The other one proves itself by
opening the link mailed there, or by being signed in to it. Until then nothing
changes, so a mistyped address costs nobody their paper.
"""

from fastapi import BackgroundTasks, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DBSession

from . import live, naming
from .access import ROLE_RANK
from .config import get_settings
from .emailer import send_access_move, send_access_moved
from .models import (
    AccessMove,
    LoginToken,
    Membership,
    Project,
    ReviewRequest,
    User,
    utcnow,
)
from .security import enforce_move_rate, new_token
from .tree import next_project_position


def _locked(db: DBSession, project_id: str, user_id: str) -> Membership | None:
    """The membership, locked, so that two moves of it wait for each other."""
    return (
        db.query(Membership)
        .filter(Membership.project_id == project_id, Membership.user_id == user_id)
        .with_for_update()
        .populate_existing()
        .one_or_none()
    )


def cancel(db: DBSession, project_id: str, user_id: str) -> None:
    """Forget the person's waiting move. Its link stops working. Not committed."""
    move = db.get(AccessMove, (project_id, user_id))
    if move is not None:
        token = move.token
        db.delete(move)
        db.flush()
        db.query(LoginToken).filter(LoginToken.token == token).delete()


def start(db: DBSession, project: Project, user: User, email: str) -> AccessMove:
    """Mail ``email`` a link that moves ``user``'s access to that account. A
    move that was waiting before is replaced."""
    email = email.strip().lower()
    if email == user.email:
        raise HTTPException(status_code=422, detail=f"{email} is the account that has the access now")
    enforce_move_rate(db, user.id)
    membership = _locked(db, project.id, user.id)
    if membership is None:
        raise HTTPException(status_code=404, detail="Not a member of this project")
    cancel(db, project.id, user.id)
    # Like an invite's link it never expires. Cancelling the move ends it.
    token = new_token()
    db.add(LoginToken(token=token, email=email, redirect_to=f"/p/{project.id}"))
    db.flush()
    move = AccessMove(project_id=project.id, user_id=user.id, token=token, email=email, created_at=utcnow())
    db.add(move)
    db.commit()
    link = f"{get_settings().base_url.rstrip('/')}/api/auth/callback?token={token}"
    send_access_move(email, _who(user), project.title or project.name, membership.role, link)
    return move


def _who(user: User) -> str:
    return f"{user.name} ({user.email})" if user.name else user.email


def finish(db: DBSession, project_id: str, from_user: User, to: User, background: BackgroundTasks) -> bool:
    """Hand ``from_user``'s access over to ``to``, who proved to be there, and
    tell the owner. False when there is nothing to hand over (any more)."""
    if from_user.id == to.id:
        return False
    old = _locked(db, project_id, from_user.id)
    if old is None:
        return False
    try:
        raised = _hand_over(db, old, from_user, to)
        db.commit()
    except IntegrityError:
        # The new account joined, or took the name, at the same moment.
        db.rollback()
        raise HTTPException(status_code=409, detail="The access could not be moved just now. Try again.") from None
    live.member_left(project_id, from_user.email)
    if raised:
        live.member_role_changed(project_id, to.email)
    project = db.get(Project, project_id)
    # An owner who moved the paper, or who took a second account's access,
    # did it themselves.
    if project.owner_id != to.id:
        background.add_task(
            send_access_moved, db.get(User, project.owner_id).email, _who(from_user),
            project.title or project.name, to.email, db.get(Membership, (project_id, to.id)).role,
            f"{get_settings().base_url.rstrip('/')}/p/{project_id}/settings/access",
        )
    return True


def _hand_over(db: DBSession, old: Membership, from_user: User, to: User) -> bool:
    """The rows of :func:`finish`. True when ``to`` was on the paper already
    and has a higher role now. A lower one never replaces theirs."""
    project_id = old.project_id
    project = db.get(Project, project_id)
    mine = _locked(db, project_id, to.id)
    raised = False
    if mine is None:
        db.add(
            Membership(
                project_id=project_id,
                user_id=to.id,
                role=old.role,
                position=next_project_position(db, to.id, None),
                # Whoever invited the old account invited this person.
                added_by=from_user.id if old.role == "owner" else old.added_by,
                reminders_muted=old.reminders_muted,
                starred=old.starred,
            )
        )
    elif ROLE_RANK[old.role] > ROLE_RANK[mine.role]:
        mine.role = old.role
        raised = True
    if old.role == "owner":
        # The new owner may have a paper of that name already. Both change in
        # one UPDATE, because the name is unique per owner.
        name = naming.unique_name(db, to.id, project.name, exclude_id=project.id)
        project.owner_id, project.name = to.id, name

    # A review the old account was asked for is now the new one's to write,
    # unless it was asked itself. There is one open request per person.
    asked = db.query(ReviewRequest).filter(ReviewRequest.project_id == project_id, ReviewRequest.state == "open")
    if asked.filter(ReviewRequest.reviewer_id == to.id).first() is None:
        asked.filter(ReviewRequest.reviewer_id == from_user.id).update(
            {"reviewer_id": to.id}, synchronize_session=False
        )
    db.delete(old)
    return raised
