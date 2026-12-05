"""The project templates a new paper can start from (docs/DESIGN.md §4,
Templates, and §11). Any signed-in account may list them. Pulling the
repository at once is for instance admins."""

from fastapi import APIRouter, HTTPException

from .. import templates
from ..security import SessionOrTokenUser
from .admin import InstanceAdmin

router = APIRouter(prefix="/api/templates", tags=["templates"])


def _listing(admin: bool) -> dict:
    out = {"templates": [t.summary() for t in templates.load()]}
    # Where they come from, and why a pull failed, is for the admins.
    if admin:
        out["source"] = templates.status()
    return out


@router.get("")
def list_templates(user: SessionOrTokenUser) -> dict:
    return _listing(user.instance_admin)


@router.post("/refresh")
def refresh_templates(user: InstanceAdmin) -> dict:
    """Pull the templates repository now instead of at the next hour."""
    templates.refresh()
    return _listing(True)


@router.get("/{template_id}")
def get_template(template_id: str, user: SessionOrTokenUser) -> dict:
    try:
        t = templates.get(template_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"No template called {template_id}") from None
    return t.summary() | {"preview": templates.preview(t)}
