<img src="assets/icon.svg" width="64" height="64" alt="">

# paperless-tools

Command line tools for a [paperless-ngx](https://github.com/paperless-ngx/paperless-ngx) or [paperless-ng](https://github.com/jonaswinkler/paperless-ng) instance.

paperless-tools was written with the help of Claude Opus 5.5.

## Install

```sh
pipx install git+https://github.com/mjl/paperless-tools
```

From a clone:

```sh
pip install .            # or: pipx install .
pip install -e '.[dev]'  # development, then: pytest
```

Requires Python ≥ 3.13.

## Configuration

| Option         | Env var                | Meaning                              |
|----------------|------------------------|--------------------------------------|
| `--url`        | `PAPERLESS_URL`        | base URL, e.g. `https://paperless.example.org` |
| `--token`      | `PAPERLESS_TOKEN`      | API token                            |
| `--token-file` | `PAPERLESS_TOKEN_FILE` | file containing the API token        |

Settings can also be put in an env file. By default `~/.env` and `.env` in the current directory
are read if present, the latter overriding the former; `--env-file PATH` reads only that file
instead (error if missing). Env files and the token file must be owned by you and not accessible
by group/others (`chmod 600`). A default `~/.env` or `./.env` failing this is ignored with a
warning; an `--env-file` or token file failing it makes the tool refuse to run.
Precedence: command line > environment > `./.env` > `~/.env`.

```sh
# ~/.env
PAPERLESS_URL=https://paperless.example.org
PAPERLESS_TOKEN=0123456789abcdef
```

Get a token in the paperless admin (`/admin/authtoken/tokenproxy/`) or via
`curl -d username=… -d password=… $PAPERLESS_URL/api/token/`.

## paperless-view

Lists the documents in one or more saved views, using the view's filter rules and sort order.

```sh
paperless-view --list                 # list saved view names
paperless-view Inbox "To pay"         # documents per view
paperless-view -c Inbox               # counts only
paperless-view --json Inbox           # JSON output
paperless-view -q Inbox "To pay"      # skip empty views
```

```
+----------------------------------------------------------------------------------+
| Inbox: 2 documents                                                               |
+------------+--------+---------------+--------------------------------------------+
| Created    | Title  | Correspondent | URL                                        |
+============+========+===============+============================================+
| 2026-10-01 | Bill   | ACME          | https://paperless.example.org/documents/10 |
| 2026-09-01 | Letter |               | https://paperless.example.org/documents/11 |
+------------+--------+---------------+--------------------------------------------+
```

Text output ends with two blank lines to separate it from what follows.

`VIEW` is a case-insensitive substring of the view name (`pay` finds "To pay"). A view whose
name matches exactly is always chosen, so "Inbox" still selects "Inbox" next to "Inbox archive".
If several views match, the matching names are listed and nothing is printed for any view.
Exit code 1 on errors (no or ambiguous match, HTTP failure, unsupported filter rule).

### Cron

With `-q`, nothing is printed when all views are empty, so cron only sends mail when there is work:

```cron
0 8 * * 1-5  /path/to/venv/bin/paperless-view -q --env-file /home/me/.config/paperless/env Inbox "To pay"
```

Without `--env-file` it uses `~/.env` and `./.env` (cron's cwd is usually `$HOME`).

## License

MIT, see [LICENSE](LICENSE).
