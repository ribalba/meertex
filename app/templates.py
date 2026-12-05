"""Project templates (docs/DESIGN.md §4, Templates).

A template is a folder of starting files, such as an IEEE conference paper or
a DFG proposal, with a ``template.toml`` that names and describes it. The
templates live in a git repository of their own, apart from meertex's code,
so they change without a deploy. The server clones that repository
(TEMPLATES_REPO) into TEMPLATES_DIR at start and pulls it every
TEMPLATES_REFRESH_MINUTES. Without TEMPLATES_REPO it reads TEMPLATES_DIR as
it is, which suits a checkout made by hand on a developer machine.

Every top-level folder with a ``template.toml`` is one template, and the
folder's name is its id. Every other file in the folder becomes a file of the
new project. In the files the template lists under ``fill``, the placeholders
``{{title}}``, ``{{author}}``, ``{{conference}}``, ``{{year}}`` and
``{{track}}`` are replaced with the project's values, escaped for LaTeX.

The repository is trusted like the server's own code, since an instance
admin chooses it. Its files are still read with the checks of a zip import:
no links, no paths a project could not hold, caps on the number and size of
files, so a broken repository cannot write anything odd into a paper.
"""

import logging
import os
import re
import shutil
import subprocess
import threading
import tomllib
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import anyio

from . import importer
from .config import get_settings
from .live import git as live_git
from .live import ydoc

logger = logging.getLogger("uvicorn.error")

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
# The two starts every server has, whatever the repository holds.
BUILT_IN = ("empty", "basic")
# The groups of the list, in this order. Any other category goes to "Other".
CATEGORIES = ("Conference paper", "Workshop paper", "Journal article", "Proposal", "Report", "Thesis", "Other")
PLACEHOLDERS = ("title", "author", "conference", "year", "track")
_PLACEHOLDER_RE = re.compile(r"\{\{(" + "|".join(PLACEHOLDERS) + r")\}\}")

MAX_FILES = 500
MAX_TOTAL_BYTES = 50 * 1024 * 1024
# How much of the main file the form shows.
PREVIEW_BYTES = 64 * 1024
GIT_TIMEOUT_SECONDS = 120
# A clone meertex made itself carries this file in .git. Only such a clone is
# ever reset, so a TEMPLATES_DIR that points at someone's own checkout is
# read but never touched.
MANAGED_MARKER = "meertex-managed"


class TemplateRefused(ValueError):
    """A template that cannot be used. ``args[0]`` says why."""


@dataclass(frozen=True)
class Template:
    id: str
    name: str
    description: str
    category: str
    classes: tuple[str, ...]
    main_file: str
    language: str
    order: int
    fill: tuple[str, ...]
    source: str
    license: str
    path: Path
    files: tuple[str, ...]

    def summary(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "classes": list(self.classes),
            "main_file": self.main_file,
            "language": self.language,
            "files": list(self.files),
            "source": self.source,
            "license": self.license,
        }


@dataclass
class _State:
    commit: str | None = None
    refreshed_at: datetime | None = None
    error: str | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)


_state = _State()


# --- The repository ---------------------------------------------------------------


def redact(url: str) -> str:
    """The address without a user or token in it, for logs and answers."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "(an address that does not parse)"
    if not parts.netloc or "@" not in parts.netloc:
        return url
    return urlunsplit(parts._replace(netloc=parts.netloc.rsplit("@", 1)[1]))


def _git(*args: str, cwd: Path | None = None) -> str:
    env = live_git._env()
    result = subprocess.run(
        ["git", *args], cwd=cwd, env=env, capture_output=True, timeout=GIT_TIMEOUT_SECONDS, check=False
    )
    if result.returncode != 0:
        raise TemplateRefused(result.stderr.decode(errors="replace").strip() or f"git {args[0]} failed")
    return result.stdout.decode(errors="replace").strip()


def _head(directory: Path) -> str | None:
    if not (directory / ".git").exists():
        return None
    try:
        return _git("-C", str(directory), "rev-parse", "HEAD")
    except (TemplateRefused, OSError, subprocess.TimeoutExpired):
        return None


def refresh() -> dict:
    """Clone TEMPLATES_REPO into TEMPLATES_DIR, or pull it when meertex
    cloned it before. Returns status(). Never raises: a failure is logged and
    kept in the status, and the templates there already stay in use."""
    settings = get_settings()
    directory = settings.templates_path
    url, ref = settings.templates_repo.strip(), settings.templates_ref.strip() or "main"
    with _state.lock:
        error = None
        try:
            if not url:
                pass
            elif not directory.exists() or (directory.is_dir() and not any(directory.iterdir())):
                directory.parent.mkdir(parents=True, exist_ok=True)
                tmp = directory.parent / f".{directory.name}.clone-{uuid.uuid4().hex[:8]}"
                try:
                    _git("clone", "--quiet", "--depth", "1", "--branch", ref, "--", url, str(tmp))
                    (tmp / ".git" / MANAGED_MARKER).write_text("Cloned by meertex. It resets this folder on every pull.\n")
                    if directory.exists():
                        directory.rmdir()
                    tmp.rename(directory)
                finally:
                    if tmp.exists():
                        shutil.rmtree(tmp, ignore_errors=True)
                logger.info("Templates: cloned %s (%s) into %s", redact(url), ref, directory)
            elif (directory / ".git" / MANAGED_MARKER).exists():
                before = _head(directory)
                _git("-C", str(directory), "fetch", "--quiet", "--depth", "1", "--", url, ref)
                _git("-C", str(directory), "reset", "--quiet", "--hard", "FETCH_HEAD")
                _git("-C", str(directory), "clean", "-ffdxq")
                after = _head(directory)
                if after != before:
                    logger.info("Templates: %s is at %s now", redact(url), (after or "?")[:12])
            else:
                error = f"{directory} was not cloned by meertex, so it is read as it is and never pulled"
        except (TemplateRefused, OSError, subprocess.TimeoutExpired) as exc:
            error = str(exc).replace(url, redact(url)) if url else str(exc)
        if error:
            logger.warning("Templates: %s", error)
        _state.error = error
        _state.commit = _head(directory)
        _state.refreshed_at = datetime.now(UTC)
    return status()


def status() -> dict:
    """Where the templates come from. The address is shown without its token."""
    settings = get_settings()
    return {
        "repo": redact(settings.templates_repo) if settings.templates_repo else None,
        "ref": settings.templates_ref if settings.templates_repo else None,
        "commit": _state.commit,
        "refreshed_at": _state.refreshed_at.isoformat() if _state.refreshed_at else None,
        "error": _state.error,
    }


async def _loop() -> None:
    minutes = get_settings().templates_refresh_minutes
    while True:
        await anyio.to_thread.run_sync(refresh)
        if minutes <= 0:
            return
        await anyio.sleep(minutes * 60)


@asynccontextmanager
async def running() -> AsyncIterator[None]:
    """Clone and pull the templates for the app's lifetime, when TEMPLATES_REPO
    is set. The first clone runs in the background, so a slow GitHub does not
    hold up the start."""
    if not get_settings().templates_repo.strip():
        yield
        return
    async with anyio.create_task_group() as tg:
        tg.start_soon(_loop)
        try:
            yield
        finally:
            tg.cancel_scope.cancel()


# --- Reading templates ------------------------------------------------------------


def _files(folder: Path) -> tuple[str, ...]:
    """The template's files as project paths, checked like the members of a zip."""
    out: list[str] = []
    total = 0
    for root, dirs, names in os.walk(folder, followlinks=False):
        here = Path(root)
        dirs[:] = sorted(d for d in dirs if d not in importer.JUNK_PARTS and not (here / d).is_symlink())
        for name in sorted(names):
            full = here / name
            rel = full.relative_to(folder).as_posix()
            if rel == "template.toml" or name in importer.JUNK_PARTS or name.startswith("._"):
                continue
            if rel.endswith(importer.JUNK_SUFFIXES) or full.is_symlink() or not full.is_file():
                continue
            problem = ydoc.path_problem(rel)
            if problem:
                raise TemplateRefused(f"{rel}: {problem}")
            total += full.stat().st_size
            out.append(rel)
    if len(out) > MAX_FILES:
        raise TemplateRefused(f"more than {MAX_FILES} files")
    if total > MAX_TOTAL_BYTES:
        raise TemplateRefused("more than 50 MB of files")
    return tuple(sorted(out))


def _strings(value, key: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return tuple(value)
    raise TemplateRefused(f"{key} must be a list of strings")


def _read(folder: Path) -> Template:
    try:
        meta = tomllib.loads((folder / "template.toml").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise TemplateRefused(f"template.toml does not parse ({exc})") from exc
    name = meta.get("name")
    main_file = meta.get("main_file")
    if not isinstance(name, str) or not name.strip():
        raise TemplateRefused("template.toml has no name")
    if not isinstance(main_file, str) or not main_file:
        raise TemplateRefused("template.toml has no main_file")
    files = _files(folder)
    if main_file not in files:
        raise TemplateRefused(f"the main file {main_file} is not among its files")
    fill = _strings(meta.get("fill"), "fill")
    missing = [f for f in fill if f not in files]
    if missing:
        raise TemplateRefused(f"fill names files it does not have: {', '.join(missing)}")
    category = meta.get("category") if isinstance(meta.get("category"), str) else ""
    order = meta.get("order", 100)
    return Template(
        id=folder.name,
        name=name.strip(),
        description=str(meta.get("description", "")).strip(),
        category=category if category in CATEGORIES else "Other",
        classes=_strings(meta.get("classes"), "classes"),
        main_file=main_file,
        language=str(meta.get("language", "")).strip(),
        order=order if isinstance(order, int) else 100,
        fill=fill,
        source=str(meta.get("source", "")).strip(),
        license=str(meta.get("license", "")).strip(),
        path=folder,
        files=files,
    )


def load() -> list[Template]:
    """Every usable template, in list order (category, order, name). A broken
    one is left out and logged, the others stay usable."""
    directory = get_settings().templates_path
    if not directory.is_dir():
        return []
    out: list[Template] = []
    for folder in sorted(directory.iterdir()):
        if folder.name.startswith(".") or folder.is_symlink() or not folder.is_dir():
            continue
        if not (folder / "template.toml").is_file():
            continue
        if not ID_RE.match(folder.name) or folder.name in BUILT_IN:
            logger.warning("Templates: %s is not a usable template id, left out", folder.name)
            continue
        try:
            out.append(_read(folder))
        except (TemplateRefused, OSError) as exc:
            logger.warning("Templates: %s left out, %s", folder.name, exc.args[0] if exc.args else exc)
    out.sort(key=lambda t: (CATEGORIES.index(t.category), t.order, t.name.lower(), t.id))
    return out


def get(template_id: str) -> Template:
    """The template with this id. Raises KeyError when there is none."""
    for t in load():
        if t.id == template_id:
            return t
    raise KeyError(template_id)


def preview(t: Template) -> str:
    """The start of the main file as the repository has it, placeholders and all."""
    data = (t.path / t.main_file).read_bytes()[:PREVIEW_BYTES]
    return data.decode("utf-8", errors="replace")


# --- Making a project's files -----------------------------------------------------

_LATEX_SPECIAL = {"\\": r"\textbackslash{}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}


def latex_escape(text: str) -> str:
    """Text set in a LaTeX argument, in one pass like the new-paper form's."""
    return re.sub(r"[\\&%$#_{}~^]", lambda m: _LATEX_SPECIAL.get(m.group(0), "\\" + m.group(0)), text)


def values(*, title: str = "", author: str = "", conference: str = "", year: int | None = None, track: str = "") -> dict[str, str]:
    """The placeholders' values, escaped. A paper without a title is Untitled."""
    raw = {
        "title": (title or "").strip() or "Untitled",
        "author": (author or "").strip(),
        "conference": (conference or "").strip(),
        "year": str(year) if year else "",
        "track": (track or "").strip(),
    }
    # A line break in a field would end a LaTeX comment line early.
    return {k: latex_escape(" ".join(v.split())) for k, v in raw.items()}


def contents(t: Template, filled: dict[str, str]) -> dict[str, bytes]:
    """The template's files with the placeholders of its ``fill`` files replaced."""
    out: dict[str, bytes] = {}
    for rel in t.files:
        data = (t.path / rel).read_bytes()
        if rel in t.fill:
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                pass
            else:
                data = _PLACEHOLDER_RE.sub(lambda m: filled.get(m.group(1), ""), text).encode()
        out[rel] = data
    return out


def apply(project_id: str, t: Template, filled: dict[str, str], editor: str) -> importer.Imported:
    """Write the template's files into the project's live document as one
    snapshot. Raises importer.ImportRefused when files are there already."""
    return importer.write_files(project_id, contents(t, filled), editor)
