"""meertex templates lists the project templates a new paper can start from
(docs/DESIGN.md §4, Templates).

`meertex new --starter <id>` and `meertex start <plan> --starter <id>` take
the ids it prints. `meertex templates <id>` shows one template's files and
the start of its main file.
"""

import argparse
from collections.abc import Callable
from urllib.parse import quote

from . import cli, output
from .output import paint, print_json, table


def cmd_templates(args) -> int:
    with cli.api() as a:
        if args.id:
            data = a.get("/api/templates/" + quote(args.id, safe=""))
        else:
            data = a.get("/api/templates")
    if args.json:
        print_json(data)
        return 0
    if args.id:
        print(f"{paint(data['id'], output.BOLD)}  {data['name']}  ({data['category']})")
        if data.get("description"):
            print(f"  {data['description']}")
        print(f"  main file  {data['main_file']}")
        if data.get("classes"):
            print(f"  class      {', '.join(data['classes'])}")
        if data.get("license"):
            print(f"  licence    {data['license']}")
        if data.get("source"):
            print(f"  source     {data['source']}")
        print("\nFiles:")
        for path in data.get("files") or []:
            print(f"  {path}")
        print(f"\n{data['main_file']}:\n")
        print("\n".join(data.get("preview", "").splitlines()[:40]))
        return 0

    found = data.get("templates") or []
    source = data.get("source")
    if source and source.get("error"):
        print(paint(f"The last pull of the templates failed: {source['error']}", output.RED))
    if not found:
        print("This server has no templates. A new paper starts empty or with --starter basic.")
        return 0
    groups: dict[str, list[list[str]]] = {}
    for t in found:
        groups.setdefault(t["category"], []).append([t["id"], t["name"]])
    for n, (category, rows) in enumerate(groups.items()):
        print(("\n" if n else "") + paint(category, output.BOLD))
        print(table(rows, indent="  "))
    print(paint("\nStart a paper with meertex new ... --starter <id>, see one with meertex templates <id>.", output.DIM))
    return 0


def add_commands(cmd: Callable[..., argparse.ArgumentParser], common: argparse.ArgumentParser) -> None:
    p = cmd("templates", cmd_templates, "The templates a new paper can start from")
    p.add_argument("id", nargs="?", help="show this template's files and the start of its main file")
