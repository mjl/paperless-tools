# Copyright (c) 2026 Martin J. Laubach
# SPDX-License-Identifier: MIT

"""Minimal client for the paperless-ngx / paperless-ng REST API."""

from collections.abc import Iterator
from functools import cached_property
from types import NoneType
from urllib.parse import urlsplit

import requests

from .filters import ordering_param, rules_to_params

PAGE_SIZE = 100
MAX_PAGES = 10_000  # guard against a server that never stops announcing a next page

# field -> (accepted types, required); validated on every list entry the API returns, so the
# rest of the code can index without guarding against malformed responses
Schema = dict[str, tuple[type | tuple[type, ...], bool]]

SAVED_VIEW: Schema = {
    "id": (int, True), "name": (str, True), "filter_rules": ((list, NoneType), False),
    "sort_field": ((str, NoneType), False), "sort_reverse": ((bool, NoneType), False),
}
DOCUMENT: Schema = {
    "id": (int, True), "title": (str, True), "created": ((str, NoneType), False),
    "correspondent": ((int, NoneType), False),
}
CORRESPONDENT: Schema = {"id": (int, True), "name": (str, True)}


class PaperlessError(Exception):
    pass


class ViewNotFound(PaperlessError):
    pass


class AmbiguousView(PaperlessError):
    pass


def check_entry(item: object, schema: Schema, what: str) -> None:
    if not isinstance(item, dict):
        raise PaperlessError(f"unexpected {what} entry: {type(item).__name__}, expected object")
    for field, (types, required) in schema.items():
        if field not in item:
            if required:
                raise PaperlessError(f"unexpected {what} entry: missing {field!r}")
        elif not isinstance(item[field], types):
            raise PaperlessError(f"unexpected {what} entry: {field!r} is "
                                 f"{type(item[field]).__name__}")


class PaperlessClient:
    def __init__(self, base_url: str, token: str, timeout: float = 30.0,
                 session: requests.Session | None = None):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = session or requests.Session()
        self.session.headers.update({
            "Authorization": f"Token {token}",
            "Accept": "application/json",
        })

    def _get(self, url: str, params: dict | None = None) -> dict:
        try:
            resp = self.session.get(url, params=params, timeout=self.timeout)
            resp.raise_for_status()
        except requests.RequestException as e:
            raise PaperlessError(f"request to {url} failed: {e}") from e
        try:
            return resp.json()
        except ValueError as e:
            raise PaperlessError(f"invalid JSON from {url}: {e}") from e

    def _paginate(self, path: str, schema: Schema, params: dict | None = None) -> Iterator[dict]:
        base = f"{self.base_url}/api/{path}/"
        url = base
        params = {"page_size": PAGE_SIZE, **(params or {})}
        seen: set[str] = set()
        while True:
            data = self._get(url, params)
            results = data.get("results") if isinstance(data, dict) else None
            if not isinstance(results, list):
                raise PaperlessError(f"unexpected response from {url}: no 'results' list")
            for item in results:
                check_entry(item, schema, path)
            yield from results
            # "next" already carries all query parameters. Only its query is used: following the
            # server-supplied URL as-is could send the token to another host or over plain HTTP
            # (e.g. a reverse proxy announcing http://localhost:8000/...).
            next_url = data.get("next")
            if not next_url:
                return
            if not isinstance(next_url, str):
                raise PaperlessError(f"unusable next page URL from {url}: {next_url!r}")
            query = urlsplit(next_url).query
            if not query:
                raise PaperlessError(f"unusable next page URL from {url}: {next_url!r}")
            if query in seen:
                raise PaperlessError(f"pagination loop at {url}: next page {next_url!r} repeats")
            if len(seen) >= MAX_PAGES:
                raise PaperlessError(f"more than {MAX_PAGES} pages from {base}, giving up")
            seen.add(query)
            url, params = f"{base}?{query}", None

    @cached_property
    def saved_views(self) -> list[dict]:
        """All saved views; fetched once per client."""
        return list(self._paginate("saved_views", SAVED_VIEW))

    def find_view(self, name: str) -> dict:
        """Find a view by case-insensitive substring; an exact name match wins."""
        views = self.saved_views
        needle = name.casefold()
        exact = [v for v in views if v["name"].casefold() == needle]
        if len(exact) == 1:
            return exact[0]
        matches = [v for v in views if needle in v["name"].casefold()]
        if len(matches) == 1:
            return matches[0]
        if not matches:
            raise ViewNotFound(f"no saved view matching {name!r}")
        listing = "\n".join(f"  {v['name']}" for v in matches)
        raise AmbiguousView(f"{name!r} matches {len(matches)} saved views:\n{listing}")

    def view_documents(self, view: dict) -> list[dict]:
        rules = view.get("filter_rules") or []
        if not all(isinstance(r, dict) and isinstance(r.get("rule_type"), int) for r in rules):
            raise PaperlessError(f"malformed filter rules in saved view {view['name']!r}")
        params = rules_to_params(rules)
        ordering = ordering_param(view.get("sort_field"), bool(view.get("sort_reverse")))
        if ordering:
            params["ordering"] = ordering
        return list(self._paginate("documents", DOCUMENT, params))

    def correspondent_names(self) -> dict[int, str]:
        return {c["id"]: c["name"] for c in self._paginate("correspondents", CORRESPONDENT)}

    def document_url(self, doc_id: int) -> str:
        return f"{self.base_url}/documents/{doc_id}"
