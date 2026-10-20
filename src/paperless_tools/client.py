"""Minimal client for the paperless-ng REST API."""

from collections.abc import Iterator

import requests

from .filters import ordering_param, rules_to_params

PAGE_SIZE = 100


class PaperlessError(Exception):
    pass


class ViewNotFound(PaperlessError):
    pass


class AmbiguousView(PaperlessError):
    pass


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
            return resp.json()
        except requests.RequestException as e:
            raise PaperlessError(f"request to {url} failed: {e}") from e
        except ValueError as e:
            raise PaperlessError(f"invalid JSON from {url}: {e}") from e

    def _paginate(self, path: str, params: dict | None = None) -> Iterator[dict]:
        url: str | None = f"{self.base_url}/api/{path}/"
        params = {"page_size": PAGE_SIZE, **(params or {})}
        while url:
            data = self._get(url, params)
            yield from data["results"]
            # "next" already carries all query parameters
            url, params = data.get("next"), None

    def saved_views(self) -> list[dict]:
        return list(self._paginate("saved_views"))

    def find_view(self, name: str) -> dict:
        """Find a view by case-insensitive substring; an exact name match wins."""
        views = self.saved_views()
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
        params = rules_to_params(view.get("filter_rules", []))
        ordering = ordering_param(view.get("sort_field"), view.get("sort_reverse", False))
        if ordering:
            params["ordering"] = ordering
        return list(self._paginate("documents", params))

    def correspondent_names(self) -> dict[int, str]:
        return {c["id"]: c["name"] for c in self._paginate("correspondents")}

    def document_url(self, doc_id: int) -> str:
        return f"{self.base_url}/documents/{doc_id}"
