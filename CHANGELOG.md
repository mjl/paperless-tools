# Changelog

## 0.1.20261206

- Fix: Empty `PAPERLESS_TOKEN_FILE` is treated as unset instead of failing to read a token file.

## 0.1.20261126

- Add: `paperless-view`, lists documents in saved views using their filter rules and sort order.
- Add: Configuration via options, environment, `.env` files or a token file.
- Add: Refuse env and token files readable by others.
