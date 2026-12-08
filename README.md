# campus-sync ฅ^•ﻌ•^ฅ
*(V1 — a local school dashboard that quietly does the boring part)*

**campus-sync** is a small, readable Python pipeline that turns my Omnes/Boostcamp school data into clean Markdown. It reads recent school mail through Proton Mail Bridge, expands the private Omnes iCal feed, and crawls Boostcamp with a persistent Playwright session — then writes three files that are actually pleasant to open:

| Module | Source | Output |
|---|---|---|
| `mail` | Proton Mail Bridge (IMAP) | `MAILS_IMPORTANTS.md` |
| `schedule` | Omnes private iCal feed (`ICAL_URL`) | `EMPLOI_DU_TEMPS.md` |
| `boostcamp` | Boostcamp via Playwright (persistent profile) | `DEVOIRS.md` |

Every run also writes `SYNC_STATUS.md` (module state, errors, last run).

**Who it's for:** students using the same platforms (Omnes/Boostcamp, Proton Mail and an iCal feed) who want their courses, deadlines and important mail organized in one place instead of scattered across a mail server, a calendar link and a portal.

---

> **Important note:** campus-sync is read-only toward the school. It never marks a mail as read, never sends anything to Omnes/Microsoft outside the login form, and never keeps secrets in the repo. It is a personal convenience tool, not an official Omnes product.

---

## Overview

School information arrives scattered across a mail server, an iCal feed, and a Moodle-ish portal. campus-sync collects it and normalizes it so the important parts always live in the same place:

1. **Mail triage:** fetch recent/unread school mail, strip quotes, signatures and boilerplate, score it with deterministic French/English keywords, and keep only what actually matters.
2. **Schedule expansion:** download the private `.ics` feed and expand recurrences, timezones, all-day events, rooms and teachers into the current and upcoming weeks.
3. **Boostcamp assignments:** log in through ADFS/Microsoft with a persistent profile, crawl courses, assignment pages, the calendar and the student home, then merge and dedupe everything.
4. **One entry point:** run everything, a single module, or just a diagnostic, with a meaningful exit code.

---

## Tech Stack & Architecture

- **Language:** Python 3.10+ (developed on 3.14)
- **Mail:** IMAP over Proton Mail Bridge (`imaplib`, MIME parsing, `BODY.PEEK[]`)
- **Calendar:** `icalendar` + `recurring-ical-events`
- **Scraping:** Playwright + Chromium with a persistent browser profile
- **Config:** `python-dotenv`, validated once and shared across modules
- **Output:** atomic Markdown writes, rotating logs with secret redaction
- **Environment:** Linux (optimized and tested on Arch Linux), systemd `--user` timer

### Modules at a glance

| Module | Source | Output |
|---|---|---|
| `mail` | Proton Mail Bridge (IMAP) | `MAILS_IMPORTANTS.md` |
| `schedule` | Omnes private iCal feed (`ICAL_URL`) | `EMPLOI_DU_TEMPS.md` |
| `boostcamp` | Boostcamp via Playwright (persistent profile) | `DEVOIRS.md` |

---

## Project Structure

```text
campus-sync/
├── sync.py                     # single entry point
├── setup.sh                    # Arch + venv + Chromium install
├── requirements.txt
├── .env.example                # template with no secrets
├── .gitignore                  # .env, data/, profile, personal outputs
├── config/
│   ├── selectors.json          # readable Boostcamp overrides
│   └── selectors.local.json    # (optional, ignored) machine-specific tweaks
├── campus_sync/
│   ├── cli.py                  # argparse, doctor
│   ├── config.py               # validated .env, paths, secrets
│   ├── pipeline.py             # module execution + exit code
│   ├── status.py               # SYNC_STATUS.md + placeholders
│   ├── logging_setup.py        # rotating logs + redaction
│   ├── utils/
│   │   ├── dates.py            # FR/EN dates, timezones, deadlines
│   │   ├── html.py             # HTML -> safe text
│   │   ├── text.py             # mail cleanup, Markdown
│   │   └── files.py            # atomic writes
│   ├── mail/
│   │   ├── imap_client.py      # Bridge, read-only, MIME
│   │   ├── normalize.py        # bodies, links, sender hints
│   │   ├── importance.py       # scoring + why/action
│   │   ├── render.py           # MAILS_IMPORTANTS.md
│   │   └── service.py
│   ├── schedule/
│   │   ├── loader.py           # download + raw archive
│   │   ├── normalize.py        # recurrences, timezone, room/teacher
│   │   ├── render.py           # EMPLOI_DU_TEMPS.md
│   │   └── service.py
│   └── boostcamp/
│       ├── browser.py          # persistent Chromium
│       ├── auth.py             # Boostcamp + Microsoft + 2FA
│       ├── extract.py          # multi-selector strategies
│       ├── crawl.py            # courses, assignments, calendar, merge
│       ├── render.py           # DEVOIRS.md
│       ├── selectors.py        # default selectors
│       └── service.py
├── deploy/
│   ├── campus-sync.service
│   └── campus-sync.timer
├── docs/
│   ├── ARCH_SETUP.md           # Arch, Proton Bridge, Playwright, systemd
│   └── SELECTORS.md            # Boostcamp scraping, snapshots, 2FA
├── tests/                      # offline tests (unittest)
├── data/                       # ignored: raw/, normalized/, logs/, status/
├── browser_profile/            # ignored: Playwright session
├── MAILS_IMPORTANTS.md         # generated, gitignored
├── EMPLOI_DU_TEMPS.md          # generated, gitignored
├── DEVOIRS.md                  # generated, gitignored
└── SYNC_STATUS.md              # generated, gitignored
```

The Markdown outputs are intentionally gitignored: they can contain personal information. Remove them from `.gitignore` if you want to version them on a private repository.

---

## Setup

### 1. Quick install (Arch Linux)

```bash
cd campus-sync
./setup.sh
```

The script:

1. creates `.venv/` and installs `requirements.txt`;
2. copies `.env.example` to `.env` (if missing) and applies `chmod 600`;
3. installs Chromium for Playwright;
4. creates `data/`.

If Chromium won't start, install the system libraries:

```bash
sudo pacman -S --needed \
  nss atk at-spi2-atk cups libdrm libxkbcommon libxcomposite \
  libxdamage libxfixes libxrandr libxshmfence mesa pango alsa-lib
```

Playwright prints an “OS not officially supported” warning on Arch — that's normal; the Linux build works.

Then fill in `.env`:

```bash
chmod 600 .env
$EDITOR .env
.venv/bin/python sync.py doctor
```

### 2. Commands

```bash
# Sync everything
.venv/bin/python sync.py all

# One module only
.venv/bin/python sync.py mail --debug
.venv/bin/python sync.py schedule
.venv/bin/python sync.py boostcamp --debug

# First Boostcamp login / Microsoft 2FA
.venv/bin/python sync.py boostcamp --login

# Diagnose without running a sync
.venv/bin/python sync.py doctor
.venv/bin/python sync.py doctor --online   # also tests IMAP + iCal
```

The exit code is `0` when everything is OK (unconfigured modules are `skipped`), `1` when at least one module failed, and `2` for a configuration/fatal error.

### 3. Offline tests

```bash
.venv/bin/python -m unittest discover -s tests -v
```

The tests never contact any service: they cover French/English date parsing, mail scoring, iCal expansion (recurrences, timezones, all-day events, room/teacher) and Boostcamp extraction on a synthetic DOM (including the opening-date vs. due-date distinction).

---

## Configuration (`.env`)

The `.env` file is **never** committed. `.env.example` contains every key with empty values.

### General

| Key | Default | Role |
|---|---|---|
| `APP_TIMEZONE` | `Europe/Paris` | Display, parsing and iCal window |
| `LOG_LEVEL` | `INFO` | `DEBUG` to diagnose |
| `DATA_DIR` | `data` | Raw/normalized data (ignored) |
| `CAMPUS_SYNC_ROOT` | project folder | Useful when run from elsewhere |

### Proton Mail Bridge (IMAP)

1. Start **Proton Mail Bridge** and enable IMAP.
2. In Bridge, copy the **Bridge password** (not your Proton password).
3. Fill in:

```dotenv
IMAP_HOST=127.0.0.1
IMAP_PORT=1143
IMAP_SSL_MODE=starttls
IMAP_TLS_VERIFY=false
IMAP_USER=you@proton.me
IMAP_PASSWORD=bridge-password
IMAP_MAILBOX=INBOX
IMAP_LOOKBACK_DAYS=7
IMAP_UNREAD_ONLY=false
IMAP_MAX_MESSAGES=50
MAIL_SENDER_HINTS=outlook.com,omneseducation.com,scolarite
MAIL_REQUIRE_SENDER_HINT=false
MAIL_IMPORTANCE_MIN_SCORE=3
```

- Bridge uses a local self-signed certificate: `IMAP_TLS_VERIFY=false` is the usual setting.
- The mailbox is opened **read-only** and mail is read with `BODY.PEEK[]`: no message is ever marked as read.
- `MAIL_SENDER_HINTS` is optional. If forwards come from your own Outlook address, leave `MAIL_REQUIRE_SENDER_HINT=false`.
- Scoring is local and deterministic, with no LLM. Categories: urgency, deadline/submission, exam, schedule/room, administration, task.

### iCal

Copy the private `.ics` link from Omnes/Boostcamp (it contains a token):

```dotenv
ICAL_URL=https://.../calendar.ics?token=...
ICAL_DAYS_AHEAD=14
```

The link **never** appears in the logs (redaction) or in `EMPLOI_DU_TEMPS.md`. `webcal://` URLs are converted to `https://`.

### Boostcamp

```dotenv
BOOSTCAMP_COURSES_URL=https://boostcamp.omneseducation.com/course/format/omnes_parcours/my_parcours.php?tab=ongoing&display=semester
BOOSTCAMP_HOME_URL=https://boostcamp.omneseducation.com/home/student
BOOSTCAMP_CALENDAR_URL=https://boostcamp.omneseducation.com/calendar/view.php?view=upcoming

BOOSTCAMP_USER=
BOOSTCAMP_PASSWORD=
BOOSTCAMP_PROFILE_DIR=./browser_profile
BOOSTCAMP_HEADLESS=true
BOOSTCAMP_INTERACTIVE=false
BOOSTCAMP_LOGIN_TIMEOUT_MS=60000
BOOSTCAMP_2FA_TIMEOUT_MS=180000
BOOSTCAMP_NAV_TIMEOUT_MS=45000
BOOSTCAMP_MAX_COURSES=30
BOOSTCAMP_MAX_ASSIGNMENT_PAGES=40
BOOSTCAMP_SAVE_SNAPSHOTS=true
```

**First login:**

```bash
.venv/bin/python sync.py boostcamp --login
```

This forces Chromium **visible**, opens the ADFS/Microsoft portal, prefills empty fields if credentials are configured, but **never submits the form automatically**. Finish the login and 2FA in the window; the script then waits for a valid session. The `browser_profile/` directory keeps the cookies, so later runs can be headless.

**Automatic runs:** `BOOSTCAMP_HEADLESS=true`, `BOOSTCAMP_INTERACTIVE=false`. On the Omnes ADFS page, the username (`UserName` / `#userNameInput`) is filled before the password; if the username field can't be found, the run stops without submitting, to avoid an `invalid ID` error. If Microsoft asks for 2FA again, the run stops with an explicit error and `SYNC_STATUS.md` tells you to rerun `--login`.

---

## Data Flow & Guarantees

### Mail

`IMAP SEARCH SINCE ... [UNSEEN]` → `BODY.PEEK[]` → MIME parsing (`text/plain` first, HTML fallback) → strip quotes/signatures/footers → local scoring → `MAILS_IMPORTANTS.md`.

- Raw data: `data/raw/mail/<run>/<uid>.eml`
- Normalized: `data/normalized/mail/latest.json`
- The Markdown only contains subject, sender, date, category, why, action, deadline, snippet and links.

### Schedule

Download → raw `.ics` archive → `icalendar` + `recurring-ical-events` (RRULE/EXDATE) → `APP_TIMEZONE` conversion → extract room/teacher/notes → `EMPLOI_DU_TEMPS.md`.

- Raw data: `data/raw/ical/*.ics` (contains the token, therefore ignored)
- Normalized: `data/normalized/schedule/latest.json`
- Note shown in the file: **SoWeSign / Boostcamp** remain optional fallbacks if the feed is incomplete.

### Boostcamp

`my_parcours.php` → course links → course pages → assignment pages → `upcoming` calendar → student home → merge/dedupe → `DEVOIRS.md`.

For each page, several strategies are tried:

1. configured selectors (`config/selectors.json` → `config/selectors.local.json`);
2. `<time datetime="...">` attributes;
3. text around “échéance / remise / deadline / due”;
4. direct `/mod/assign/view.php` links;
5. calendar and timeline as safety nets.

The crawler archives visited pages (HTML + screenshot) in `data/raw/boostcamp/<run-id>/` so selectors can be tuned without guessing. See [docs/SELECTORS.md](docs/SELECTORS.md).

---

## systemd `--user` (Arch, always-on machine)

Ready-made files live in `deploy/`. Copy them and adjust the path if needed:

```bash
mkdir -p ~/.config/systemd/user
cp deploy/campus-sync.service deploy/campus-sync.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now campus-sync.timer
systemctl --user list-timers campus-sync.timer
```

- `campus-sync.service` is a `Type=oneshot` that runs `sync.py all`.
- `campus-sync.timer` refreshes at startup and then every 3 h (`OnUnitActiveSec=3h`). Adjust the cadence to your needs.
- For a headless server to keep running after SSH closes: `loginctl enable-linger $USER`.
- Headless Playwright needs no screen. Proton Mail Bridge must run in the same user session; if Bridge is a user service, add `After=protonmail-bridge.service` and `Wants=protonmail-bridge.service` to the service.
- Logs: `journalctl --user -u campus-sync.service -n 100` and `data/logs/campus-sync.log`.

Details and checks: [docs/ARCH_SETUP.md](docs/ARCH_SETUP.md).

---

## Security

- No secrets in the code, selectors or Markdown files.
- `.env`, `data/`, `browser_profile/`, generated `.md` files and logs are gitignored.
- The iCal URL (token) and the IMAP/Boostcamp passwords are masked in the console, log files and exception traces.
- The Boostcamp password is only used to fill the form if the persistent profile isn't already logged in. The browser profile contains session cookies: it is gitignored and should stay at `chmod 700`.
- Boostcamp links written to `DEVOIRS.md` are cleaned (`sesskey` removed).
- Mail links are written locally; common tracking parameters are removed.

---

## Moving to Another Server

1. Copy the project **without** `.env`, `data/` or `browser_profile/` (or copy the profile if you accept transferring the session).
2. On the new machine: `./setup.sh`, then recreate `.env` with the same keys.
3. First Boostcamp login: `sync.py boostcamp --login` (2FA is tied to the session, not just the profile).
4. Check `sync.py doctor`, then enable the timer.

Paths are relative to the project root; URLs and credentials come only from `.env`.

---

## Troubleshooting

| Symptom | Hint |
|---|---|
| IMAP refused | Bridge running? IMAP enabled? **Bridge** password? `IMAP_SSL_MODE=starttls`, `IMAP_TLS_VERIFY=false` |
| No mail selected | Lower `MAIL_IMPORTANCE_MIN_SCORE`, widen `IMAP_LOOKBACK_DAYS`, check `MAIL_SENDER_HINTS` |
| iCal HTTP 401/403 | Token expired: regenerate the link on Omnes, update `ICAL_URL` |
| Boostcamp: login requested | `sync.py boostcamp --login` in a graphical session |
| Boostcamp: 2FA in a timer run | Intended behavior: fast error in `SYNC_STATUS.md`, no infinite wait |
| No assignment detected | Look at `data/raw/boostcamp/.../*.html`, then `config/selectors.local.json`; see docs/SELECTORS.md |
| Chromium won't start | `sudo pacman -S ...` (see §1), then `.venv/bin/playwright install chromium` |
| Output overwritten by an error | It isn't: an error keeps the last valid file and writes a message to `SYNC_STATUS.md` |

---

## V1 Limitations

- No Discord/multi-device relay: the structure (`data/normalized/*.json` + Markdown outputs) is ready for a future bot or local API.
- Mail scoring is heuristic (FR/EN keywords), not a language model.
- Boostcamp may change its DOM: selectors are overridable and snapshots make maintenance easier.
- Microsoft 2FA can't be automated safely; V1 favors a persistent session and an explicit failure in non-interactive mode.

---

> **Note:** I used AI to help structure and complete this documentation to make it as thorough and clear as possible. The code itself is frankly mostly vibe-coded — campus-sync is a personal convenience project, built mainly so my own life is easier, so it follows my workflow first and is shared in case it helps someone else. It is a direct continuation of my earlier attendance reminder bot, [SoWeBot](https://github.com/1KuMo/SoWeBot). Contributions and feedback are warmly welcomed!

```text
 /\_/\  
( o.o ) 
 > ^ <  
           ____  __    __   ____
          (_  _)/  \  / _\ (    \
            )( (  O )/    \ ) D (
           (__) \__/ \_/\_/(____/
```
