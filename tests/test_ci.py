"""Every test of the repository runs in CI (.github/workflows/tests.yml)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_every_browser_test_script_is_a_step():
    """tools/editor/tests holds scripts that pytest does not collect. The
    workflow names each one, so a new script needs a step there."""
    workflow = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    steps = set(re.findall(r"^\s+(?:run: )?\.venv/bin/python tools/editor/tests/(\w+\.py)", workflow, re.MULTILINE))
    assert steps == {p.name for p in (ROOT / "tools" / "editor" / "tests").glob("test_*.py")}
