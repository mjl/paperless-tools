# Copyright (c) 2026 Martin J. Laubach
# SPDX-License-Identifier: MIT

import json
import os
from pathlib import Path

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
def isolated_home(tmp_path, monkeypatch):
    # keep the real ~/.env and ./.env out of the tests; tmp_path is $HOME, cwd is a subdir
    monkeypatch.setenv("HOME", str(tmp_path))
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)


def write_env(path, text, mode=0o600):
    path.write_text(text)
    path.chmod(mode)
    return path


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


def test_next_url_host_is_ignored(api, capsys):
    # a foreign or downgraded "next" must not receive the token; only its query is used
    api.get(f"{BASE}/api/documents/",
            match=[matchers.query_param_matcher({"page_size": "100", "tags__id__all": "1",
                                                 "ordering": "-created"})],
            json=page([{"id": 1, "title": "One", "created": "2026-10-01"}],
                      next_url="http://evil.test/api/documents/?page=2&x=1"))
    api.get(f"{BASE}/api/documents/",
            match=[matchers.query_param_matcher({"page": "2", "x": "1"})],
            json=page([{"id": 2, "title": "Two", "created": "2026-10-02"}]))
    assert main(["Inbox"]) == 0
    assert "| One " in capsys.readouterr().out
    assert all(c.request.url.startswith(BASE) for c in api.calls)


def test_next_url_without_query_is_error(api, capsys):
    api.get(f"{BASE}/api/documents/",
            json=page([{"id": 1, "title": "One"}], next_url=f"{BASE}/api/documents/"))
    assert main(["Inbox"]) == 1
    assert "unusable next page URL" in capsys.readouterr().err


def test_control_characters_are_defused(api, capsys):
    api.get(f"{BASE}/api/documents/",
            json=page([{"id": 1, "title": "Evil\x1b]0;pwned\x07\ttitle\nx\x9b2J",
                        "created": "2026-10-01"}]))
    assert main(["Inbox"]) == 0
    out = capsys.readouterr().out
    assert "| Evil?]0;pwned? title x?2J |" in out
    assert not any(ch in out for ch in "\x1b\x07\t\x9b")


def test_list_and_errors_defuse_view_names(api, capsys):
    api.replace(responses.GET, f"{BASE}/api/saved_views/", json=page([
        {"id": 1, "name": "A\x1b[31m", "filter_rules": []},
        {"id": 2, "name": "AB", "filter_rules": []},
    ]))
    assert main(["--list"]) == 0
    assert capsys.readouterr().out == "A?[31m\nAB\n"
    assert main(["-c", "a"]) == 1
    assert capsys.readouterr().err == "paperless-view: 'a' matches 2 saved views:\n  A?[31m\n  AB\n"


@pytest.mark.parametrize("body, message", [
    ([], "no 'results' list"),
    ({"count": 0, "next": None}, "no 'results' list"),
    (page(["nope"]), "documents entry: str, expected object"),
    (page([{"id": 1}]), "documents entry: missing 'title'"),
    (page([{"id": 1, "title": "T", "created": 20261001}]), "'created' is int"),
    (page([{"id": 1, "title": "T", "correspondent": [3]}]), "'correspondent' is list"),
    ({"count": 1, "next": 2, "results": [{"id": 1, "title": "T"}]}, "unusable next page URL"),
])
def test_malformed_document_response_is_error(api, capsys, body, message):
    api.get(f"{BASE}/api/documents/", json=body)
    assert main(["Inbox"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("paperless-view: ") and message in err
    assert "Traceback" not in err


@pytest.mark.parametrize("views, message", [
    ([{"id": 1}], "saved_views entry: missing 'name'"),
    ([{"id": 1, "name": 5}], "'name' is int"),
    ([{"id": 1, "name": "Inbox", "filter_rules": "x"}], "'filter_rules' is str"),
    ([{"id": 1, "name": "Inbox", "filter_rules": [{"value": "1"}]}], "malformed filter rules"),
    ([{"id": 1, "name": "Inbox", "filter_rules": ["x"]}], "malformed filter rules"),
])
def test_malformed_saved_views_is_error(api, capsys, views, message):
    api.replace(responses.GET, f"{BASE}/api/saved_views/", json=page(views))
    api.get(f"{BASE}/api/documents/", json=page([]))
    assert main(["Inbox"]) == 1
    assert message in capsys.readouterr().err


def test_malformed_correspondents_is_error(api, capsys):
    api.replace(responses.GET, f"{BASE}/api/correspondents/", json=page([{"id": 3}]))
    api.get(f"{BASE}/api/documents/", json=page([{"id": 1, "title": "T", "correspondent": 3}]))
    assert main(["Inbox"]) == 1
    assert "correspondents entry: missing 'name'" in capsys.readouterr().err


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
    token_file = write_env(tmp_path / "token", "secret\n")
    assert main(["--token-file", str(token_file), "--list"]) == 0
    assert "Inbox" in capsys.readouterr().out


def test_missing_token(monkeypatch):
    monkeypatch.setenv("PAPERLESS_URL", BASE)
    monkeypatch.delenv("PAPERLESS_TOKEN", raising=False)
    monkeypatch.delenv("PAPERLESS_TOKEN_FILE", raising=False)
    with pytest.raises(SystemExit) as exc:
        main(["--list"])
    assert exc.value.code == 2


def test_empty_token_file_means_unset(monkeypatch, capsys):
    monkeypatch.setenv("PAPERLESS_URL", BASE)
    monkeypatch.delenv("PAPERLESS_TOKEN", raising=False)
    monkeypatch.setenv("PAPERLESS_TOKEN_FILE", "")
    with pytest.raises(SystemExit) as exc:
        main(["--list"])
    assert exc.value.code == 2
    assert "API token missing" in capsys.readouterr().err


@pytest.fixture
def no_env(monkeypatch):
    for var in ("PAPERLESS_URL", "PAPERLESS_TOKEN", "PAPERLESS_TOKEN_FILE"):
        monkeypatch.delenv(var, raising=False)


def test_default_env_file_in_home(api, no_env, tmp_path, capsys):
    write_env(tmp_path / ".env", f"PAPERLESS_URL={BASE}\nPAPERLESS_TOKEN=secret\n")
    assert main(["--list"]) == 0
    assert capsys.readouterr().out == "Inbox\nTo pay\nInbox archive\n"


def test_default_env_file_in_cwd(api, no_env, tmp_path, capsys):
    write_env(Path.cwd() / ".env", f"PAPERLESS_URL={BASE}\nPAPERLESS_TOKEN=secret\n")
    assert main(["--list"]) == 0
    assert capsys.readouterr().out == "Inbox\nTo pay\nInbox archive\n"


def test_cwd_env_file_overrides_home(api, no_env, tmp_path, capsys):
    write_env(tmp_path / ".env", "PAPERLESS_URL=http://wrong.test\nPAPERLESS_TOKEN=secret\n")
    write_env(Path.cwd() / ".env", f"PAPERLESS_URL={BASE}\n")
    assert main(["--list"]) == 0


def test_cwd_is_home_reads_env_file_once(api, no_env, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    write_env(tmp_path / ".env", f"PAPERLESS_URL={BASE}\nPAPERLESS_TOKEN=secret\n")
    assert main(["--list"]) == 0


def test_explicit_env_file_skips_defaults(api, no_env, tmp_path, capsys):
    write_env(Path.cwd() / ".env", "PAPERLESS_URL=http://wrong.test\n")
    env_file = write_env(tmp_path / "paperless.env", f"PAPERLESS_URL={BASE}\nPAPERLESS_TOKEN=secret\n")
    assert main(["--env-file", str(env_file), "--list"]) == 0


@pytest.mark.parametrize("where", ["home", "cwd"])
@pytest.mark.parametrize("mode", [0o640, 0o604, 0o620])
def test_default_env_file_open_to_others_ignored(api, no_env, tmp_path, capsys, mode, where):
    good, bad = (Path.cwd(), tmp_path) if where == "home" else (tmp_path, Path.cwd())
    write_env(good / ".env", f"PAPERLESS_URL={BASE}\nPAPERLESS_TOKEN=secret\n")
    write_env(bad / ".env", "PAPERLESS_URL=http://wrong.test\n", mode)
    assert main(["--list"]) == 0
    out, err = capsys.readouterr()
    assert out == "Inbox\nTo pay\nInbox archive\n"
    assert "warning" in err and "chmod 600" in err and str(bad / ".env") in err


def test_default_env_file_foreign_owner_ignored(api, no_env, tmp_path, monkeypatch, capsys):
    write_env(tmp_path / ".env", f"PAPERLESS_URL={BASE}\nPAPERLESS_TOKEN=secret\n")
    env_file = write_env(Path.cwd() / ".env", "PAPERLESS_URL=http://wrong.test\n")
    real_fstat = os.fstat
    other = env_file.stat().st_ino

    def fstat(fd):
        st = real_fstat(fd)
        if st.st_ino == other:
            return os.stat_result((st.st_mode, st.st_ino, st.st_dev, st.st_nlink,
                                   st.st_uid + 1, *tuple(st)[5:]))
        return st

    monkeypatch.setattr(os, "fstat", fstat)
    assert main(["--list"]) == 0
    err = capsys.readouterr().err
    assert "warning" in err and "not owned by the current user" in err


@pytest.mark.parametrize("mode", [0o640, 0o604, 0o620])
def test_explicit_env_file_open_to_others_rejected(no_env, tmp_path, capsys, mode):
    env_file = write_env(tmp_path / "paperless.env", f"PAPERLESS_URL={BASE}\n", mode)
    assert main(["--env-file", str(env_file), "--list"]) == 2
    assert "chmod 600" in capsys.readouterr().err


def test_token_file_open_to_others_rejected(api, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("PAPERLESS_TOKEN")
    token_file = write_env(tmp_path / "token", "secret\n", 0o644)
    with pytest.raises(SystemExit) as exc:
        main(["--token-file", str(token_file), "--list"])
    assert exc.value.code == 2
    assert "token file" in (err := capsys.readouterr().err) and "chmod 600" in err


def test_token_file_foreign_owner_rejected(api, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("PAPERLESS_TOKEN")
    token_file = write_env(tmp_path / "token", "secret\n")
    monkeypatch.setattr(os, "getuid", lambda: token_file.stat().st_uid + 1)
    with pytest.raises(SystemExit):
        main(["--token-file", str(token_file), "--list"])
    assert "not owned by the current user" in capsys.readouterr().err


@pytest.mark.parametrize("value", ["0", "-1", "nan", "abc"])
def test_invalid_timeout_rejected(api, capsys, value):
    with pytest.raises(SystemExit) as exc:
        main(["--timeout", value, "--list"])
    assert exc.value.code == 2
    assert "--timeout" in capsys.readouterr().err


def test_pagination_loop_is_error(api, capsys):
    api.get(f"{BASE}/api/documents/",
            json=page([{"id": 1, "title": "One"}], next_url=f"{BASE}/api/documents/?page=2"))
    assert main(["Inbox"]) == 1
    assert "pagination loop" in capsys.readouterr().err
    assert len([c for c in api.calls if "/api/documents/" in c.request.url]) == 2


def test_endless_pagination_is_capped(api, monkeypatch, capsys):
    monkeypatch.setattr("paperless_tools.client.MAX_PAGES", 3)
    pages = iter(range(2, 100))
    api.add_callback(responses.GET, f"{BASE}/api/documents/", callback=lambda req: (
        200, {}, json.dumps(page([{"id": 1, "title": "x"}],
                                 next_url=f"{BASE}/api/documents/?page={next(pages)}"))))
    assert main(["Inbox"]) == 1
    assert "more than 3 pages" in capsys.readouterr().err


def test_saved_views_fetched_once(api, capsys):
    api.get(f"{BASE}/api/documents/", json=page([]))
    assert main(["-c", "Inbox", "To pay", "archive"]) == 0
    calls = [c for c in api.calls if "/api/saved_views/" in c.request.url]
    assert len(calls) == 1


def test_explicit_env_file(api, no_env, tmp_path, capsys):
    env_file = tmp_path / "conf" / "paperless.env"
    env_file.parent.mkdir()
    write_env(env_file, f'PAPERLESS_URL="{BASE}"\n# comment\nexport PAPERLESS_TOKEN=secret\n')
    assert main(["--env-file", str(env_file), "--list"]) == 0
    assert "Inbox" in capsys.readouterr().out


def test_environment_overrides_env_file(api, tmp_path, capsys):
    # api fixture sets the correct token in the environment
    write_env(tmp_path / ".env", "PAPERLESS_TOKEN=wrong\n")
    assert main(["--list"]) == 0


def test_cli_overrides_env_file(api, no_env, tmp_path, capsys):
    write_env(tmp_path / ".env", "PAPERLESS_URL=http://wrong.test\nPAPERLESS_TOKEN=secret\n")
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
