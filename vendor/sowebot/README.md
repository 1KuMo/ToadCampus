# vendor/sowebot

Verbatim, read-only copy of the original SoWeBot sources:

- `main.py` — SoWeSign API access, token refresh and attendance-window logic
- `help.md` — original technical notes and API data structures

Copied from the original SoWeBot `sowebot/` folder (outside this repository).
The original folder is never modified. The running integration lives in
`campus_sync/sowebot/` and adds safe token handling, logging, tests and
Discord/status output on top of this reference code.

Do not put secrets here. The original `.env` was intentionally **not** copied.
