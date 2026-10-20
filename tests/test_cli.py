import json

import pytest
import responses
from responses import matchers

from paperless_tools.cli import main

BASE = "http://paperless.test"

VIEWS = [
    {"id": 1, "name": "Inbox", "sort_field": "created", "sort_reverse": True,
     "filter_rules": [{"rule_type": 6, "value": "1"}]},
    {"id": 2, "name": "To pay", "sort_field": None, "sort_reverse": False,
     "filter_rules": [{"rule_type": 6, "value": "5"}, {"rule_type": 17, "value": "6"}]},
    {"id": 3, "name": "Inbox archive", "sort_field": None, "sort_reverse": False,
     "filter_rules": [{"rule_type": 6, "value": "2"}]},
]


def page(results, next_url=None):
    return {"count": len(results), "next": next_url, "previous": None, "results": results}


@pytest.fixture(autouse=True)
def isolated_cwd(tmp_path, monkeypatch):
    # keep a real .env in the working directory out of the tests
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("PAPERLESS_URL", BASE)
    monkeypatch.setenv("PAPERLESS_TOKEN", "secret")
    monkeypatch.delenv("PAPERLESS_TOKEN_FILE", raising=False)
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rsps:
        rsps.get(f"{BASE}/api/saved_views/", json=page(VIEWS),
                 match=[matchers.header_matcher({"Authorization": "Token secret"})])
        rsps.get(f"{BASE}/api/correspondents/", json=page([{"id": 3, "name": "ACME"}]))
        yield rsps


def test_list(api, capsys):
    assert main(["--list"]) == 0
    assert capsys.readouterr().out == "Inbox\nTo pay\nInbox archive\n"


def test_view_with_pagination(api, capsys):
    api.get(f"{BASE}/api/documents/",
            match=[matchers.query_param_matcher(
                {"page_size": "100", "tags__id__all": "1", "ordering": "-created"})],
            json=page([{"id": 10, "title": "Bill", "created": "2026-10-01T00:00:00Z",
                        "correspondent": 3}],
                      next_url=f"{BASE}/api/documents/?page=2&x=1"))
    api.get(f"{BASE}/api/documents/",
            match=[matchers.query_param_matcher({"page": "2", "x": "1"})],
            json=page([{"id": 11, "title": "Letter", "created": "2026-09-01",
                        "correspondent": None}]))
    assert main(["inbox"]) == 0
    assert capsys.readouterr().out == (
        "+--------------------------------------------------------------------------+\n"
        "| Inbox: 2 documents                                                       |\n"
        "+------------+--------+---------------+------------------------------------+\n"
        "| Created    | Title  | Correspondent | URL                                |\n"
        "+============+========+===============+====================================+\n"
        f"| 2026-10-01 | Bill   | ACME          | {BASE}/documents/10 |\n"
        f"| 2026-09-01 | Letter |               | {BASE}/documents/11 |\n"
        "+------------+--------+---------------+------------------------------------+\n"
        "\n\n"
    )


def test_multiple_views_empty_without_table(api, capsys):
    api.get(f"{BASE}/api/documents/",
            match=[matchers.query_param_matcher(
                {"page_size": "100", "tags__id__all": "1", "ordering": "-created"})],
            json=page([{"id": 10, "title": "A rather long title here", "created": "2026-10-01"}]))
    api.get(f"{BASE}/api/documents/",
            match=[matchers.query_param_matcher(
                {"page_size": "100", "tags__id__all": "5", "tags__id__none": "6"})],
            json=page([]))
    assert main(["Inbox", "To pay"]) == 0
    out = capsys.readouterr().out
    assert "| Inbox: 1 document " in out
    assert out.endswith("+\n\nTo pay: 0 documents\n\n\n")


def test_quiet_suppresses_empty_views(api, capsys):
    api.get(f"{BASE}/api/documents/", json=page([]))
    assert main(["-q", "Inbox", "To pay"]) == 0
    assert capsys.readouterr().out == ""


def test_count_and_json(api, capsys):
    api.get(f"{BASE}/api/documents/",
            match=[matchers.query_param_matcher(
                {"page_size": "100", "tags__id__all": "5", "tags__id__none": "6"})],
            json=page([{"id": 7, "title": "Invoice", "created": "2026-10-02"}]))
    assert main(["-c", "To pay"]) == 0
    assert capsys.readouterr().out == (
        "+--------+-----------+\n"
        "| View   | Documents |\n"
        "+========+===========+\n"
        "| To pay |         1 |\n"
        "+--------+-----------+\n"
        "\n\n"
    )

    assert main(["--json", "To pay"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data == [{"view": "To pay", "count": 1, "documents": [
        {"id": 7, "title": "Invoice", "created": "2026-10-02", "url": f"{BASE}/documents/7"}]}]


def test_unknown_view(api, capsys):
    assert main(["Nope"]) == 1
    assert "no saved view matching 'Nope'" in capsys.readouterr().err


def test_substring_match(api, capsys):
    api.get(f"{BASE}/api/documents/",
            match=[matchers.query_param_matcher({"page_size": "100", "tags__id__all": "2"})],
            json=page([]))
    assert main(["-c", "ARCH"]) == 0
    assert "| Inbox archive |         0 |" in capsys.readouterr().out


def test_exact_match_beats_substring(api, capsys):
    api.get(f"{BASE}/api/documents/",
            match=[matchers.query_param_matcher(
                {"page_size": "100", "tags__id__all": "1", "ordering": "-created"})],
            json=page([]))
    assert main(["-c", "inbox"]) == 0
    assert "| Inbox |         0 |" in capsys.readouterr().out


def test_ambiguous_view(api, capsys):
    assert main(["-c", "a"]) == 1
    assert capsys.readouterr().err == (
        "paperless-view: 'a' matches 2 saved views:\n"
        "  To pay\n"
        "  Inbox archive\n"
    )


def test_http_error(api, capsys):
    api.get(f"{BASE}/api/documents/", status=500)
    assert main(["Inbox"]) == 1
    assert "failed" in capsys.readouterr().err


def test_token_file(api, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("PAPERLESS_TOKEN")
    token_file = tmp_path / "token"
    token_file.write_text("secret\n")
    assert main(["--token-file", str(token_file), "--list"]) == 0
    assert "Inbox" in capsys.readouterr().out


def test_missing_token(monkeypatch):
    monkeypatch.setenv("PAPERLESS_URL", BASE)
    monkeypatch.delenv("PAPERLESS_TOKEN", raising=False)
    monkeypatch.delenv("PAPERLESS_TOKEN_FILE", raising=False)
    with pytest.raises(SystemExit) as exc:
        main(["--list"])
    assert exc.value.code == 2


@pytest.fixture
def no_env(monkeypatch):
    for var in ("PAPERLESS_URL", "PAPERLESS_TOKEN", "PAPERLESS_TOKEN_FILE"):
        monkeypatch.delenv(var, raising=False)


def test_default_env_file_in_cwd(api, no_env, tmp_path, capsys):
    (tmp_path / ".env").write_text(f"PAPERLESS_URL={BASE}\nPAPERLESS_TOKEN=secret\n")
    assert main(["--list"]) == 0
    assert capsys.readouterr().out == "Inbox\nTo pay\nInbox archive\n"


def test_explicit_env_file(api, no_env, tmp_path, capsys):
    env_file = tmp_path / "conf" / "paperless.env"
    env_file.parent.mkdir()
    env_file.write_text(f'PAPERLESS_URL="{BASE}"\n# comment\nexport PAPERLESS_TOKEN=secret\n')
    assert main(["--env-file", str(env_file), "--list"]) == 0
    assert "Inbox" in capsys.readouterr().out


def test_environment_overrides_env_file(api, tmp_path, capsys):
    # api fixture sets the correct token in the environment
    (tmp_path / ".env").write_text("PAPERLESS_TOKEN=wrong\n")
    assert main(["--list"]) == 0


def test_cli_overrides_env_file(api, no_env, tmp_path, capsys):
    (tmp_path / ".env").write_text("PAPERLESS_URL=http://wrong.test\nPAPERLESS_TOKEN=secret\n")
    assert main(["--url", BASE, "--list"]) == 0


def test_missing_explicit_env_file(no_env, tmp_path, capsys):
    assert main(["--env-file", str(tmp_path / "nope"), "--list"]) == 2
    assert "env file not found" in capsys.readouterr().err


def test_names_differing_only_in_case_are_ambiguous(api, capsys):
    api.replace(responses.GET, f"{BASE}/api/saved_views/", json=page([
        {"id": 1, "name": "Inbox", "filter_rules": []},
        {"id": 2, "name": "INBOX", "filter_rules": []},
    ]))
    assert main(["-c", "Inbox"]) == 1
    assert "'Inbox' matches 2 saved views" in capsys.readouterr().err
