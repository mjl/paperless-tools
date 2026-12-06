# Copyright (c) 2026 Martin J. Laubach
# SPDX-License-Identifier: MIT

"""paperless-view: list the documents in one or more saved views."""

import argparse
import io
import json
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TextIO

from dotenv import dotenv_values

from .client import PaperlessClient, PaperlessError
from .filters import UnknownRuleType

PROG = "paperless-view"


def default_env_files() -> list[Path]:
    """Default env files, lowest precedence first: ~/.env, then ./.env."""
    home, cwd = Path.home() / ".env", Path.cwd() / ".env"
    if cwd.resolve() == home.resolve():
        return [home]
    return [home, cwd]


def env_file_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument("--env-file", type=Path,
                   help="read settings from this file only "
                        "(default: ~/.env and ./.env, if present)")
    return p


def read_secret_file(path: Path, what: str) -> str:
    """Contents of a file holding the API token; refused if owned by someone else or open to
    group/others. Checked on the open file, so it cannot be swapped between check and read."""
    with open(path, encoding="utf-8") as f:
        st = os.fstat(f.fileno())
        if st.st_uid != os.getuid():
            raise PermissionError(f"{what} {path} is not owned by the current user")
        if st.st_mode & 0o077:
            raise PermissionError(
                f"{what} {path} is accessible by group/others (mode {st.st_mode & 0o777:o}); "
                f"run: chmod 600 {path}")
        return f.read()


def load_config(env_file: Path | None) -> dict[str, str]:
    """Settings from the env file(s), overridden by the real environment. Without an explicit
    env file, ~/.env and ./.env are read if present, ./.env winning; one with unsafe owner or
    permissions is skipped with a warning (an explicit env file is an error instead)."""
    explicit = env_file is not None
    if not explicit:
        env_files = [f for f in default_env_files() if f.is_file()]
    elif not env_file.is_file():
        raise FileNotFoundError(f"env file not found: {env_file}")
    else:
        env_files = [env_file]
    config = {}
    for f in env_files:
        try:
            text = read_secret_file(f, "env file")
        except PermissionError as e:
            if explicit:
                raise
            print(f"{PROG}: warning: {e}; ignoring it", file=sys.stderr)
            continue
        values = dotenv_values(stream=io.StringIO(text))
        config.update({k: v for k, v in values.items() if v is not None})
    config.update(os.environ)
    return config


def positive_float(value: str) -> float:
    try:
        result = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {value!r}") from None
    if not result > 0:
        raise argparse.ArgumentTypeError(f"must be > 0: {value!r}")
    return result


def optional_path(value: str) -> Path | None:
    # Path("") is Path("."), which would count as a token file given; empty means unset, as an
    # empty PAPERLESS_TOKEN does
    return Path(value) if value else None


def build_parser(config: Mapping[str, str]) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=PROG,
        description="List the documents contained in paperless saved views.",
        parents=[env_file_parser()],
    )
    p.add_argument("views", nargs="*", metavar="VIEW", help="saved view name(s)")
    p.add_argument("--url", default=config.get("PAPERLESS_URL"),
                   help="paperless base URL (env PAPERLESS_URL)")
    p.add_argument("--token", default=config.get("PAPERLESS_TOKEN"),
                   help="API token (env PAPERLESS_TOKEN)")
    p.add_argument("--token-file", type=optional_path, default=config.get("PAPERLESS_TOKEN_FILE"),
                   help="read API token from file (env PAPERLESS_TOKEN_FILE)")
    p.add_argument("-l", "--list", action="store_true", help="list saved view names and exit")
    p.add_argument("-q", "--quiet", action="store_true",
                   help="print nothing for empty views (cron mails only when there is output)")
    p.add_argument("-c", "--count", action="store_true", help="only print document counts")
    p.add_argument("--json", action="store_true", help="JSON output")
    p.add_argument("--timeout", type=positive_float, default=30.0, help="HTTP timeout in seconds")
    return p


def resolve_token(args: argparse.Namespace) -> str | None:
    if args.token:
        return args.token
    if args.token_file:
        return read_secret_file(args.token_file, "token file").strip()
    return None


def clean(text: str, keep_newlines: bool = False) -> str:
    """Defuse server-supplied text for the terminal: whitespace controls become spaces,
    other non-printable characters (ESC, C1 controls, ...) become '?'."""
    return "".join(
        ch if ch.isprintable() or (keep_newlines and ch == "\n")
        else " " if ch.isspace() else "?"
        for ch in text)


def render_table(headers: Sequence[str], rows: Sequence[Sequence[str]],
                 title: str | None = None, right: Sequence[int] = ()) -> list[str]:
    """ASCII table lines; optional title row spanning all columns, `right` = right-aligned columns."""
    headers = [clean(h) for h in headers]
    rows = [[clean(c) for c in r] for r in rows]
    title = clean(title) if title else title
    widths = [max(len(c) for c in col) for col in zip(headers, *rows)]
    inner = sum(widths) + 3 * (len(widths) - 1)
    if title and len(title) > inner:
        widths[-1] += len(title) - inner
        inner = len(title)

    def row(cells: Sequence[str]) -> str:
        parts = [c.rjust(w) if i in right else c.ljust(w)
                 for i, (c, w) in enumerate(zip(cells, widths))]
        return "| " + " | ".join(parts) + " |"

    rule = "+" + "+".join("-" * (w + 2) for w in widths) + "+"
    lines = []
    if title:
        lines += ["+" + "-" * (inner + 2) + "+", f"| {title.ljust(inner)} |"]
    lines += [rule, row(headers), rule.replace("-", "=")]
    lines += [row(r) for r in rows]
    lines.append(rule)
    return lines


def plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def document_row(doc: dict, client: PaperlessClient, correspondents: dict[int, str]) -> list[str]:
    return [(doc.get("created") or "")[:10], doc["title"],
            correspondents.get(doc.get("correspondent"), ""), client.document_url(doc["id"])]


def run(args: argparse.Namespace, client: PaperlessClient, out: TextIO) -> int:
    if args.list:
        for view in client.saved_views:
            print(clean(view["name"]), file=out)
        return 0

    results = []
    for name in args.views:
        view = client.find_view(name)
        results.append((view, client.view_documents(view)))

    if args.json:
        payload = [
            {"view": view["name"], "count": len(docs),
             "documents": [{"id": d["id"], "title": d["title"], "created": d.get("created"),
                            "url": client.document_url(d["id"])} for d in docs]}
            for view, docs in results
            if docs or not args.quiet
        ]
        if payload or not args.quiet:
            json.dump(payload, out, indent=2)
            out.write("\n")
        return 0

    correspondents: dict[int, str] = {}
    if not args.count and any(docs for _, docs in results):
        correspondents = client.correspondent_names()

    lines: list[str] = []
    shown = [(view, docs) for view, docs in results if docs or not args.quiet]
    if args.count:
        if shown:
            lines = render_table(["View", "Documents"],
                                 [[view["name"], str(len(docs))] for view, docs in shown],
                                 right=[1])
    else:
        for view, docs in shown:
            if lines:
                lines.append("")
            title = f"{view['name']}: {plural(len(docs), 'document')}"
            if docs:
                lines += render_table(["Created", "Title", "Correspondent", "URL"],
                                      [document_row(d, client, correspondents) for d in docs],
                                      title=title)
            else:
                lines.append(title)
    if lines:
        # trailing blank lines set the output apart from whatever follows in the terminal
        print("\n".join(lines), end="\n\n\n", file=out)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    pre_args, _ = env_file_parser().parse_known_args(argv)
    try:
        config = load_config(pre_args.env_file)
    except OSError as e:
        print(f"{PROG}: {e}", file=sys.stderr)
        return 2
    parser = build_parser(config)
    args = parser.parse_args(argv)
    if not args.list and not args.views:
        parser.error("give at least one VIEW, or --list")
    if not args.url:
        parser.error("paperless URL missing (--url or PAPERLESS_URL)")
    try:
        token = resolve_token(args)
    except OSError as e:
        parser.error(f"cannot read token file: {e}")
    if not token:
        parser.error("API token missing (--token, --token-file, PAPERLESS_TOKEN or PAPERLESS_TOKEN_FILE)")

    client = PaperlessClient(args.url, token, timeout=args.timeout)
    try:
        return run(args, client, sys.stdout)
    except (PaperlessError, UnknownRuleType) as e:
        print(f"{PROG}: {clean(str(e), keep_newlines=True)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
