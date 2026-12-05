"""Project templates from a repository of their own (app/templates.py,
docs/DESIGN.md §4, Templates)."""

import os
import subprocess
from pathlib import Path

import pytest
from helpers import needs_db, running_app, sign_in

from app import templates
from app.config import get_settings

PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(64))

IEEE_TOML = """
name = "IEEE conference paper"
description = "Two columns."
category = "Conference paper"
classes = ["IEEEtran"]
main_file = "main.tex"
order = 10
fill = ["main.tex"]
license = "CC0-1.0"
"""

IEEE_MAIN = r"""%% {{conference}} {{year}} {{track}}
\documentclass[conference]{IEEEtran}
\title{{{title}}}
\author{{{author}}}
\begin{document}
\maketitle
Keep {{this}} and {{ title }} as they are.
\end{document}
"""


def _write(root: Path, files: dict[str, str | bytes]) -> None:
    for rel, data in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            path.write_bytes(data)
        else:
            path.write_text(data)


def _library(root: Path) -> Path:
    """A templates folder with good and broken templates."""
    _write(root, {
        "ieee-conference/template.toml": IEEE_TOML,
        "ieee-conference/main.tex": IEEE_MAIN,
        "ieee-conference/refs.bib": "",
        "ieee-conference/figures/logo.png": PNG,
        "ieee-conference/main.log": "a build output",
        "ieee-conference/.DS_Store": "junk",
        "dfg-proposal/template.toml": 'name = "DFG proposal"\ncategory = "Proposal"\nmain_file = "main.tex"\n',
        "dfg-proposal/main.tex": "\\documentclass{article}\n",
        "dfg-proposal/sections/0-summary.tex": "Summary\n",
        "odd-category/template.toml": 'name = "Odd"\ncategory = "Poems"\nmain_file = "a.tex"\n',
        "odd-category/a.tex": "x\n",
        # Broken ones are left out, the rest stay usable.
        "no-main/template.toml": 'name = "No main"\nmain_file = "main.tex"\n',
        "no-main/other.tex": "x\n",
        "bad-toml/template.toml": "name = \n",
        "bad-toml/main.tex": "x\n",
        "Upper/template.toml": 'name = "Upper"\nmain_file = "a.tex"\n',
        "Upper/a.tex": "x\n",
        "basic/template.toml": 'name = "Shadows the built-in"\nmain_file = "a.tex"\n',
        "basic/a.tex": "x\n",
        "fill-missing/template.toml": 'name = "Fill"\nmain_file = "a.tex"\nfill = ["b.tex"]\n',
        "fill-missing/a.tex": "x\n",
        "tools/from-zip.py": "print()\n",
        "README.md": "# templates\n",
    })
    os.symlink("/etc/passwd", root / "ieee-conference" / "passwd")
    return root


@pytest.fixture
def library(tmp_path, monkeypatch):
    root = _library(tmp_path / "templates")
    monkeypatch.setattr(get_settings(), "templates_dir", root)
    monkeypatch.setattr(get_settings(), "templates_repo", "")
    return root


def test_load_reads_good_templates_and_leaves_out_broken_ones(library):
    found = templates.load()
    assert [t.id for t in found] == ["ieee-conference", "dfg-proposal", "odd-category"]
    ieee = found[0]
    # No template.toml, no build output, no junk and no link.
    assert ieee.files == ("figures/logo.png", "main.tex", "refs.bib")
    assert ieee.classes == ("IEEEtran",) and ieee.fill == ("main.tex",)
    assert found[2].category == "Other"
    assert templates.get("dfg-proposal").files == ("main.tex", "sections/0-summary.tex")
    with pytest.raises(KeyError):
        templates.get("no-main")


def test_placeholders_are_filled_and_escaped(library):
    ieee = templates.get("ieee-conference")
    filled = templates.values(title="Energy & $carbon_x$ {ok}", author="Didi", conference="ICSE", year=2027)
    out = templates.contents(ieee, filled)
    main = out["main.tex"].decode()
    assert r"\title{Energy \& \$carbon\_x\$ \{ok\}}" in main
    assert r"\author{Didi}" in main
    assert main.startswith("%% ICSE 2027 \n")
    # Only the five names count, written exactly like that.
    assert "Keep {{this}} and {{ title }} as they are." in main
    assert out["figures/logo.png"] == PNG


def test_empty_values():
    v = templates.values()
    assert v == {"title": "Untitled", "author": "", "conference": "", "year": "", "track": ""}
    # A line break would end a comment line early.
    assert templates.values(title="A\nB")["title"] == "A B"
    assert templates.latex_escape("a\\b~c^d") == r"a\textbackslash{}b\textasciitilde{}c\textasciicircum{}d"


def test_redact_hides_the_token():
    assert templates.redact("https://x-access-token:SECRET@github.com/o/r") == "https://github.com/o/r"
    assert templates.redact("https://github.com/o/r") == "https://github.com/o/r"
    assert templates.redact("/srv/templates") == "/srv/templates"


def _git(*args: str, cwd: Path) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True)


def test_refresh_clones_and_pulls_only_its_own_clone(tmp_path, monkeypatch):
    upstream = tmp_path / "upstream"
    _write(upstream, {"ieee-conference/template.toml": IEEE_TOML, "ieee-conference/main.tex": IEEE_MAIN})
    _git("init", "-q", "-b", "main", cwd=upstream)
    _git("add", ".", cwd=upstream)
    _git("commit", "-q", "-m", "one", cwd=upstream)

    target = tmp_path / "data" / "templates"
    settings = get_settings()
    monkeypatch.setattr(settings, "templates_dir", target)
    monkeypatch.setattr(settings, "templates_repo", upstream.as_uri())
    monkeypatch.setattr(settings, "templates_ref", "main")

    state = templates.refresh()
    assert state["error"] is None and state["commit"]
    assert (target / ".git" / templates.MANAGED_MARKER).exists()
    assert [t.id for t in templates.load()] == ["ieee-conference"]

    # A new template upstream arrives with the next pull, and whatever was
    # left in the clone goes.
    _write(upstream, {"report-de/template.toml": 'name = "Bericht"\ncategory = "Report"\nmain_file = "main.tex"\n',
                      "report-de/main.tex": "x\n"})
    _git("add", ".", cwd=upstream)
    _git("commit", "-q", "-m", "two", cwd=upstream)
    (target / "stray.txt").write_text("left behind")
    second = templates.refresh()
    assert second["error"] is None and second["commit"] != state["commit"]
    assert [t.id for t in templates.load()] == ["ieee-conference", "report-de"]
    assert not (target / "stray.txt").exists()

    # A folder meertex did not clone is read but never reset.
    mine = tmp_path / "mine"
    _write(mine, {"x/template.toml": 'name = "X"\nmain_file = "a.tex"\n', "x/a.tex": "x\n", "notes.txt": "keep"})
    monkeypatch.setattr(settings, "templates_dir", mine)
    third = templates.refresh()
    assert "was not cloned by meertex" in third["error"]
    assert (mine / "notes.txt").read_text() == "keep"
    assert [t.id for t in templates.load()] == ["x"]


def test_a_failed_clone_keeps_the_token_out_of_the_error(tmp_path, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "templates_dir", tmp_path / "templates")
    monkeypatch.setattr(settings, "templates_repo", "https://x-access-token:SECRET@127.0.0.1:1/none.git")
    state = templates.refresh()
    assert state["error"] and "SECRET" not in state["error"]
    assert "SECRET" not in (state["repo"] or "")
    assert templates.load() == []


# --- Through the API ---------------------------------------------------------------


@needs_db
def test_listing_and_one_template(library, monkeypatch):
    with running_app() as client:
        sign_in(client)
        out = client.get("/api/templates").json()
        assert [t["id"] for t in out["templates"]] == ["ieee-conference", "dfg-proposal", "odd-category"]
        assert "source" not in out
        one = client.get("/api/templates/ieee-conference").json()
        assert one["main_file"] == "main.tex" and one["preview"].startswith("%% {{conference}}")
        assert client.get("/api/templates/nope").status_code == 404
        assert client.post("/api/templates/refresh").status_code == 404

        monkeypatch.setattr(get_settings(), "instance_admins", "didi@example.com")
        out = client.get("/api/templates").json()
        assert out["source"]["repo"] is None
        assert client.post("/api/templates/refresh").status_code == 200


@needs_db
def test_a_new_paper_starts_from_a_template(library):
    with running_app() as client:
        sign_in(client)
        client.patch("/api/auth/me", json={"name": "Didi Hoffmann"})
        body = {"title": "Green_AI", "conference": "ICSE", "year": 2027, "starter": "ieee-conference"}
        r = client.post("/api/projects", json=body)
        assert r.status_code == 201, r.text
        p = r.json()
        assert p["main_file"] == "main.tex"
        files = {f["path"] for f in client.get(f"/api/projects/{p['id']}/files").json()}
        assert files == {"main.tex", "refs.bib", "figures/logo.png"}
        main = client.get(f"/api/projects/{p['id']}/files/main.tex").text
        assert r"\title{Green\_AI}" in main and r"\author{Didi Hoffmann}" in main
        assert client.get(f"/api/projects/{p['id']}/files/figures/logo.png").content == PNG
        # The files are in the history already.
        head = client.get(f"/api/projects/{p['id']}/files", params={"ref": "HEAD"}).json()
        assert {f["path"] for f in head} == files

        # A main file of its own: the dfg template's is main.tex too, so ask
        # for another one and keep it.
        r = client.post("/api/projects", json={"title": "Proposal", "starter": "dfg-proposal", "main_file": "x.tex"})
        assert r.status_code == 201 and r.json()["main_file"] == "x.tex"


@needs_db
def test_an_unknown_template_makes_nothing(library):
    with running_app() as client:
        sign_in(client)
        r = client.post("/api/projects", json={"title": "T", "starter": "no-main"})
        assert r.status_code == 422 and "no template called no-main" in r.json()["detail"]
        assert client.post("/api/projects", json={"title": "T", "starter": "Not An Id"}).status_code == 422
        assert client.get("/api/projects").json() == []


@needs_db
def test_starting_a_plan_from_a_template(library):
    with running_app() as client:
        sign_in(client)
        plan = client.post("/api/projects", json={"planned": True, "conference": "ICT4S", "year": 2027}).json()
        assert client.post(f"/api/projects/{plan['id']}/start", json={"title": "T", "starter": "nope"}).status_code == 422
        r = client.post(f"/api/projects/{plan['id']}/start", json={"title": "Consent energy", "starter": "dfg-proposal"})
        assert r.status_code == 200, r.text
        files = {f["path"] for f in client.get(f"/api/projects/{plan['id']}/files").json()}
        assert files == {"main.tex", "sections/0-summary.tex"}
