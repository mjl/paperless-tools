"""paperless-view: list the documents in one or more saved views."""

import argparse
import json
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TextIO

from dotenv import dotenv_values

from .client import PaperlessClient, PaperlessError
from .filters import UnknownRuleType


DEFAULT_ENV_FILE = ".env"


def env_file_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument("--env-file", type=Path,
                   help=f"read settings from this file (default: {DEFAULT_ENV_FILE} if present)")
    return p


def load_config(env_file: Path | None) -> dict[str, str]:
    """Settings from the .env file, overridden by the real environment."""
    if env_file is None:
        env_file = Path(DEFAULT_ENV_FILE)
        if not env_file.is_file():
            env_file = None
    elif not env_file.is_file():
        raise FileNotFoundError(f"env file not found: {env_file}")
    values = dotenv_values(env_file) if env_file else {}
    config = {k: v for k, v in values.items() if v is not None}
    config.update(os.environ)
    return config


def build_parser(config: Mapping[str, str]) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="paperless-view",
        description="List the documents contained in paperless saved views.",
        parents=[env_file_parser()],
    )
    p.add_argument("views", nargs="*", metavar="VIEW", help="saved view name(s)")
    p.add_argument("--url", default=config.get("PAPERLESS_URL"),
                   help="paperless base URL (env PAPERLESS_URL)")
    p.add_argument("--token", default=config.get("PAPERLESS_TOKEN"),
                   help="API token (env PAPERLESS_TOKEN)")
    p.add_argument("--token-file", type=Path, default=config.get("PAPERLESS_TOKEN_FILE"),
                   help="read API token from file (env PAPERLESS_TOKEN_FILE)")
    p.add_argument("-l", "--list", action="store_true", help="list saved view names and exit")
    p.add_argument("-q", "--quiet", action="store_true",
                   help="print nothing for empty views (cron mails only when there is output)")
    p.add_argument("-c", "--count", action="store_true", help="only print document counts")
    p.add_argument("--json", action="store_true", help="JSON output")
    p.add_argument("--timeout", type=float, default=30.0, help="HTTP timeout in seconds")
    return p


def resolve_token(args: argparse.Namespace) -> str | None:
    if args.token:
        return args.token
    if args.token_file:
        return Path(args.token_file).read_text().strip()
    return None


def format_document(doc: dict, client: PaperlessClient, correspondents: dict[int, str]) -> str:
    created = (doc.get("created") or "")[:10]
    line = f"  {created}  {doc['title']}"
    corr = correspondents.get(doc.get("correspondent"))
    if corr:
        line += f" ({corr})"
    return f"{line}\n    {client.document_url(doc['id'])}"


def run(args: argparse.Namespace, client: PaperlessClient, out: TextIO) -> int:
    if args.list:
        for view in client.saved_views():
            print(view["name"], file=out)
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

    first = True
    for view, docs in results:
        if not docs and args.quiet:
            continue
        if args.count:
            print(f"{view['name']}: {len(docs)}", file=out)
            continue
        if not first:
            print(file=out)
        first = False
        print(f"{view['name']}: {len(docs)} document(s)", file=out)
        for doc in docs:
            print(format_document(doc, client, correspondents), file=out)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    pre_args, _ = env_file_parser().parse_known_args(argv)
    try:
        config = load_config(pre_args.env_file)
    except OSError as e:
        print(f"paperless-view: {e}", file=sys.stderr)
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
        print(f"paperless-view: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
