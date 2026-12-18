"""Moving access to another account (DESIGN §2): from Settings, Access, and
from an invite's page."""

from contextlib import contextmanager

import pytest
from helpers import needs_db, running_app, second_client, sign_in

pytestmark = needs_db

OLD = "didi@work.example.com"
NEW = "didi@home.example.com"
MAX = "max@example.com"


@pytest.fixture
def mails(monkeypatch) -> list[dict]:
    """The invite and move mails: to, role, token."""
    from app import moves
    from app.routers import members

    sent: list[dict] = []

    def capture(to: str, who: str, title: str, role: str, link: str) -> None:
        sent.append({"to": to, "who": who, "title": title, "role": role, "token": link.split("token=", 1)[1]})

    monkeypatch.setattr(members, "send_invite", capture)
    monkeypatch.setattr(moves, "send_access_move", capture)
    return sent


@contextmanager
def browser():
    """A browser nobody is signed in to."""
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app, follow_redirects=False) as client:
        yield client


def _open(client, token: str):
    return client.get("/api/auth/callback", params={"token": token}, follow_redirects=False)


def _confirm(client, token: str):
    return client.post("/api/auth/callback", data={"token": token}, follow_redirects=False)


def _use(client, token: str, email: str | None = None):
    data = {"token": token} | ({"email": email} if email is not None else {})
    return client.post("/api/auth/callback/move", data=data, follow_redirects=False)


def _roles(client, pid: str) -> dict[str, str]:
    return {m["email"]: m["role"] for m in client.get(f"/api/projects/{pid}/members").json()}


def _invited(client, mails, role: str = "editor", name: str = "green") -> tuple[str, str]:
    """A paper of ``client`` with OLD invited. Its id and the invite's token."""
    pid = client.post("/api/projects", json={"name": name, "title": "Green LLMs"}).json()["id"]
    r = client.post(f"/api/projects/{pid}/members", json={"email": OLD, "role": role})
    assert r.status_code == 201, r.text
    return pid, mails[-1]["token"]


def test_the_owner_moves_a_paper(mails):
    with running_app() as client:
        sign_in(client, OLD)
        pid = client.post("/api/projects", json={"name": "green", "title": "Green LLMs"}).json()["id"]
        url = f"/api/projects/{pid}/move"
        assert client.get(url).json() is None
        r = client.post(url, json={"email": " Didi@Home.Example.com "})
        assert r.status_code == 201, r.text
        assert r.json()["email"] == NEW
        assert client.get(url).json() == r.json()
        [mail] = mails
        assert (mail["to"], mail["who"], mail["title"], mail["role"]) == (NEW, OLD, "Green LLMs", "owner")

        with browser() as home:
            # Opening the link changes nothing.
            page = _open(home, mail["token"])
            assert page.status_code == 200
            assert "Green LLMs" in page.text and OLD in page.text and NEW in page.text
            assert _roles(client, pid) == {OLD: "owner"}

            r = _confirm(home, mail["token"])
            assert (r.status_code, r.headers["location"]) == (303, f"/p/{pid}")
            assert home.get("/api/auth/me").json()["email"] == NEW
            paper = home.get(f"/api/projects/{pid}").json()
            assert (paper["role"], paper["owner"]["email"], paper["name"]) == ("owner", NEW, "green")
            assert _roles(home, pid) == {NEW: "owner"}
            # The link still signs in, and there is nothing left to move.
            assert _confirm(home, mail["token"]).status_code == 303
            assert _roles(home, pid) == {NEW: "owner"}
            assert home.delete(f"/api/projects/{pid}", params={"confirm": "green"}).status_code == 200
        assert client.get(f"/api/projects/{pid}").status_code == 404


def test_a_moved_paper_gets_a_free_name(mails):
    with running_app() as client:
        sign_in(client, OLD)
        pid = client.post("/api/projects", json={"name": "green"}).json()["id"]
        with second_client(NEW) as home:
            home.post("/api/projects", json={"name": "green"})
            client.post(f"/api/projects/{pid}/move", json={"email": NEW})
            assert _confirm(home, mails[-1]["token"]).status_code == 303
            assert home.get(f"/api/projects/{pid}").json()["name"] == "green-2"


def test_any_member_moves_the_role_they_have(mails):
    with running_app() as client:
        sign_in(client, MAX)
        pid, _ = _invited(client, mails, "viewer")
        with second_client(OLD) as work, second_client("eve@example.com") as eve:
            assert eve.post(f"/api/projects/{pid}/move", json={"email": NEW}).status_code == 404
            assert work.post(f"/api/projects/{pid}/move", json={"email": OLD}).status_code == 422
            assert work.post(f"/api/projects/{pid}/move", json={"email": "nope"}).status_code == 422
            assert work.post(f"/api/projects/{pid}/move", json={"email": NEW}).status_code == 201
            # It is the person's own business, also for the owner.
            assert client.get(f"/api/projects/{pid}/move").json() is None
            with browser() as home:
                _confirm(home, mails[-1]["token"])
            assert work.get(f"/api/projects/{pid}").status_code == 404
        assert _roles(client, pid) == {MAX: "owner", NEW: "viewer"}


def test_the_higher_role_wins_when_both_accounts_are_on_the_paper(mails):
    with running_app() as client:
        sign_in(client, MAX)
        for name, old, new, after in (("a", "editor", "viewer", "editor"), ("b", "viewer", "editor", "editor")):
            pid, token = _invited(client, mails, old, name)
            client.post(f"/api/projects/{pid}/members", json={"email": NEW, "role": new})
            with second_client(NEW) as home:
                assert _use(home, token).status_code == 303
            assert _roles(client, pid) == {MAX: "owner", NEW: after}
        # Moving to the owner leaves the owner the owner.
        pid, token = _invited(client, mails, "editor", "c")
        assert _use(client, token).status_code == 303
        assert _roles(client, pid) == {MAX: "owner"}


def test_cancelling_and_starting_again(mails):
    with running_app() as client:
        sign_in(client, OLD)
        pid = client.post("/api/projects", json={"name": "green"}).json()["id"]
        url = f"/api/projects/{pid}/move"
        client.post(url, json={"email": "typo@example.com"})
        client.post(url, json={"email": NEW})
        assert client.get(url).json()["email"] == NEW
        with browser() as other:
            # A new move replaces the one before, whose link is dead.
            assert _open(other, mails[0]["token"]).status_code == 400
            assert _confirm(other, mails[0]["token"]).status_code == 400
            assert client.delete(url).json() == {"ok": True}
            assert client.get(url).json() is None
            assert client.delete(url).status_code == 200
            assert _confirm(other, mails[1]["token"]).status_code == 400
        assert _roles(client, pid) == {OLD: "owner"}


def test_moves_are_limited(mails):
    """Each one mails an address the person picks."""
    from app.config import get_settings

    with running_app() as client:
        sign_in(client, OLD)
        pid = client.post("/api/projects", json={"name": "green"}).json()["id"]
        limit = get_settings().login_rate_max
        codes = [client.post(f"/api/projects/{pid}/move", json={"email": NEW}).status_code for _ in range(limit + 1)]
        assert codes == [201] * limit + [429]
        assert len(mails) == limit


def test_an_invites_page_shows_the_limit(mails):
    from app.config import get_settings

    with running_app() as client:
        sign_in(client, MAX)
        _, token = _invited(client, mails)
        with browser() as other:
            codes = {_use(other, token, NEW).status_code for _ in range(get_settings().login_rate_max)}
            assert codes == {200}
            r = _use(other, token, NEW)
            assert r.status_code == 429
            assert "Too many moves started" in r.text and "Use a different email" in r.text


def test_a_removed_member_moves_nothing(mails):
    with running_app() as client:
        sign_in(client, MAX)
        pid, _ = _invited(client, mails)
        with second_client(OLD) as work:
            work.post(f"/api/projects/{pid}/move", json={"email": NEW})
            me = work.get("/api/auth/me").json()["id"]
        assert client.delete(f"/api/projects/{pid}/members/{me}").status_code == 200
        with browser() as home:
            assert _open(home, mails[-1]["token"]).status_code == 400
            _confirm(home, mails[-1]["token"])
            assert home.get(f"/api/projects/{pid}").status_code == 404
        assert _roles(client, pid) == {MAX: "owner"}


def test_an_invite_goes_to_the_account_the_browser_is_signed_in_to(mails):
    with running_app() as client:
        sign_in(client, MAX)
        pid, token = _invited(client, mails)
        with second_client(NEW) as home:
            page = _open(home, token)
            assert page.status_code == 200
            assert f"Use {NEW}" in page.text and f"Sign in as {OLD}" in page.text
            assert _roles(client, pid) == {MAX: "owner", OLD: "editor"}

            # Both accounts are proven, so it needs no mail.
            for _ in range(2):
                r = _use(home, token)
                assert (r.status_code, r.headers["location"]) == (303, f"/p/{pid}")
            assert len(mails) == 1
            assert home.get("/api/auth/me").json()["email"] == NEW
            assert _roles(client, pid) == {MAX: "owner", NEW: "editor"}
            # The old mail still opens the paper here, and nowhere else.
            assert _open(home, token).headers["location"] == f"/p/{pid}"
        with browser() as other:
            page = _open(other, token)
            assert page.status_code == 400
            assert f"<strong>{OLD}</strong> no longer has access" in page.text
            assert _use(other, token, "eve@example.com").status_code == 400


def test_an_invite_goes_to_a_typed_email_once_it_confirms(mails):
    with running_app() as client:
        sign_in(client, MAX)
        pid, token = _invited(client, mails)
        with browser() as other:
            page = _open(other, token)
            assert "Use a different email" in page.text
            for bad in ("", "nope", '"><script>', OLD):
                r = _use(other, token, bad)
                assert r.status_code == 422, bad
                assert "<script>" not in r.text
            r = _use(other, token, NEW.upper())
            assert r.status_code == 200
            assert NEW in r.text
            assert "meertex_session" not in other.cookies
            assert _roles(client, pid) == {MAX: "owner", OLD: "editor"}
            assert (mails[-1]["to"], mails[-1]["role"]) == (NEW, "editor")

            assert _confirm(other, mails[-1]["token"]).status_code == 303
            assert other.get("/api/auth/me").json()["email"] == NEW
        assert _roles(client, pid) == {MAX: "owner", NEW: "editor"}


def test_only_an_invite_offers_another_account(mails, monkeypatch):
    """A sign-in link somebody asked for moves nothing, also when it lands on
    a paper."""
    from app.routers import auth

    links = []
    monkeypatch.setattr(auth, "send_login_link", lambda to, link, code: links.append(link))
    with running_app() as client:
        sign_in(client, MAX)
        pid, _ = _invited(client, mails)
        client.post("/api/auth/login", json={"email": OLD, "next": f"/p/{pid}"})
        token = links[0].split("token=", 1)[1]
        with second_client(NEW) as home:
            assert "different email" not in _open(home, token).text
            assert _use(home, token).status_code == 400
        assert _use(client, "nope").status_code == 400
        assert _roles(client, pid) == {MAX: "owner", OLD: "editor"}


def test_the_open_review_request_moves_along(mails):
    with running_app() as client:
        sign_in(client, MAX)
        pid, token = _invited(client, mails, "reviewer")
        r = client.post(f"/api/projects/{pid}/review-requests", json={"reviewer": OLD})
        assert r.status_code == 201, r.text
        with second_client(NEW) as home:
            _use(home, token)
            [rq] = home.get(f"/api/projects/{pid}/review-requests").json()
            assert rq["reviewer"]["email"] == NEW
            assert home.post(f"/api/projects/{pid}/review-requests/{rq['id']}/start").status_code == 201


def test_the_new_user_mail_names_who_invited_the_old_account(mails, monkeypatch):
    """Max invited the person, whichever account they took it with. The
    account the invite made is not waiting for anything any more."""
    from app.routers import auth

    sent = []
    monkeypatch.setattr(auth.settings, "new_user_mail_to", "admin@example.com")
    monkeypatch.setattr(auth, "send_new_user", lambda *args: sent.append(args))
    with running_app() as client:
        sign_in(client, MAX)
        pid, token = _invited(client, mails)
        with browser() as home:
            _use(home, token, NEW)
            _confirm(home, mails[-1]["token"])
        _, email, invites, *_, signed_in, waiting = sent[-1]
        assert email == NEW
        assert [(who, title, role) for who, title, role, _ in invites] == [(MAX, "Green LLMs", "editor")]
        assert (signed_in, waiting) == (2, 0)

        # A paper that its owner moved came from them.
        client.post(f"/api/projects/{pid}/move", json={"email": "moritz@example.com"})
        with browser() as other:
            _confirm(other, mails[-1]["token"])
        assert [(who, role) for who, _, role, _ in sent[-1][2]] == [(MAX, "owner")]


def test_the_owner_is_told_when_a_member_moves(mails, monkeypatch):
    from app import moves

    told = []
    monkeypatch.setattr(moves, "send_access_moved", lambda *args: told.append(args))
    with running_app() as client:
        sign_in(client, MAX)
        # Through the mailed link. Asking for it tells nobody yet.
        pid, _ = _invited(client, mails)
        link = f"http://testserver/p/{pid}/settings/access"
        with second_client(OLD) as work:
            work.patch("/api/auth/me", json={"name": "Didi"})
            work.post(f"/api/projects/{pid}/move", json={"email": NEW})
        assert told == []
        with browser() as home:
            for _ in range(2):
                _confirm(home, mails[-1]["token"])
        assert told == [(MAX, f"Didi ({OLD})", "Green LLMs", NEW, "editor", link)]

        # On an invite's page, with the role the account has afterwards.
        pid, token = _invited(client, mails, "viewer", "blue")
        client.post(f"/api/projects/{pid}/members", json={"email": NEW, "role": "reviewer"})
        with second_client(NEW) as home:
            for _ in range(2):
                _use(home, token)
        assert len(told) == 2
        assert (told[1][0], told[1][3], told[1][4]) == (MAX, NEW, "reviewer")

        # Not for what the owner does: taking a member's access, or moving the paper.
        pid, token = _invited(client, mails, "editor", "red")
        _use(client, token)
        client.post(f"/api/projects/{pid}/move", json={"email": NEW})
        with browser() as home:
            _confirm(home, mails[-1]["token"])
            assert _roles(home, pid) == {NEW: "owner"}
        assert len(told) == 2


def test_the_mail_to_the_owner(monkeypatch):
    from app import emailer

    sent = []
    monkeypatch.setattr(emailer, "send_email", lambda to, subject, body: sent.append((to, subject, body)))
    emailer.send_access_moved(MAX, f"Didi ({OLD})", "Green LLMs", NEW, "editor", "http://testserver/p/1/settings/access")
    [(to, subject, body)] = sent
    assert (to, subject) == (MAX, f"Didi ({OLD}) moved their access to Green LLMs")
    assert f"{NEW} is editor now" in body
    assert "http://testserver/p/1/settings/access" in body


def test_open_sync_connections_of_the_old_account_close(mails, monkeypatch):
    from app import live

    kicked = []
    monkeypatch.setattr(live, "member_left", lambda pid, email: kicked.append(("left", email)))
    monkeypatch.setattr(live, "member_role_changed", lambda pid, email: kicked.append(("role", email)))
    with running_app() as client:
        sign_in(client, MAX)
        pid, token = _invited(client, mails, "editor")
        client.post(f"/api/projects/{pid}/members", json={"email": NEW, "role": "viewer"})
        with second_client(NEW) as home:
            _use(home, token)
    assert kicked == [("left", OLD), ("role", NEW)]
