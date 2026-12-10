# campus-sync ฅ^•ﻌ•^ฅ
*(V1 — a local school dashboard that quietly does the boring part)*

**campus-sync** is a small, readable Python pipeline that turns my Omnes/Boostcamp school data into clean Markdown. It reads recent school mail through Proton Mail Bridge, expands the private Omnes iCal feed, crawls Boostcamp with a persistent Playwright session, and reports SoWeSign check-in windows — then writes four files that are actually pleasant to open and can push a compact digest to Discord:

| Module | Source | Output |
|---|---|---|
| `mail` | Proton Mail Bridge (IMAP) | `MAILS_IMPORTANTS.md` |
| `schedule` | Omnes private iCal feed (`ICAL_URL`) | `EMPLOI_DU_TEMPS.md` |
| `boostcamp` | Boostcamp via Playwright (persistent profile) | `DEVOIRS.md` |
| `sowebot` | SoWeSign API (Bearer tokens) | `SOWEBOT_STATUS.md` |
| `discord` | webhook or bot, from normalized JSON | Discord message |

Every run also writes `SYNC_STATUS.md` (module state, errors, last run).

### About SoWeBot

This repository includes a **modified/adapted version of [SoWeBot](https://github.com/1KuMo/SoWeBot)** (`campus_sync/sowebot/`) so the complete pipeline — schedule, mail, Boostcamp and SoWeSign check-in windows — works from one entry point. A verbatim, read-only copy is kept in `vendor/sowebot/`; the original SoWeBot installation is never modified.

You can still use **both projects separately**: keep the original SoWeBot for its own CLI/configuration, and use campus-sync for the combined dashboard and Discord digest. Only the adapted copy in this repository writes refreshed tokens to campus-sync's own `.env`.

> **Original SoWeBot repository:** `https://github.com/1KuMo/SoWeBot`
>
> *(Replace this line if you use a fork or a different upstream URL.)*

**Who it's for:** students using the same platforms (Omnes/Boostcamp, Proton Mail and an iCal feed) who want their courses, deadlines and important mail organized in one place instead of scattered across a mail server, a calendar link and a portal.

---

> **Important note:** campus-sync is read-only toward the school. It never marks a mail as read, never sends anything to Omnes/Microsoft outside the login form, and never keeps secrets in the repo. It is a personal convenience tool, not an official Omnes product.

---

## Overview

School information arrives scattered across a mail server, an iCal feed, and a Moodle-ish portal. campus-sync collects it and normalizes it so the important parts always live in the same place:

1. **Mail triage:** fetch recent/unread school mail, strip quotes, signatures and boilerplate, score it with deterministic French/English keywords, and keep only what actually matters.
2. **Schedule expansion:** download the private `.ics` feed and expand recurrences, timezones, all-day events, rooms and teachers into the current and upcoming weeks.
3. **Boostcamp assignments:** log in through ADFS/Microsoft with a persistent profile, crawl course pages, week/section blocks (`W48`–`W51`), assignment pages, the calendar and the student home, then merge and dedupe everything — including deadlines written as prose ("each Sunday at 23h55").
4. **SoWeSign attendance:** read the same API as SoWeBot and show when manual check-in windows open. It never signs for you.
5. **Discord + continuous refresh:** send a compact digest of schedule, assignments, important mail and check-in windows, ping you once for genuinely critical school mail, and keep everything fresh through a systemd timer, the `watch` loop, or the two-cadence Bash runner.
6. **One entry point:** run everything, a single module, or just a diagnostic, with a meaningful exit code.

---

## Tech Stack & Architecture

- **Language:** Python 3.10+ (developed on 3.14)
- **Mail:** IMAP over Proton Mail Bridge (`imaplib`, MIME parsing, `BODY.PEEK[]`)
- **Calendar:** `icalendar` + `recurring-ical-events`
- **Scraping:** Playwright + Chromium with a persistent browser profile
- **APIs:** `requests` for SoWeSign and Discord
- **Config:** `python-dotenv`, validated once and shared across modules
- **Output:** atomic Markdown writes, rotating logs with secret redaction
- **Environment:** Linux (optimized and tested on Arch Linux), systemd `--user` timer or `watch` service

### Modules at a glance

| Module | Source | Output |
|---|---|---|
| `mail` | Proton Mail Bridge (IMAP) | `MAILS_IMPORTANTS.md` |
| `schedule` | Omnes private iCal feed (`ICAL_URL`) | `EMPLOI_DU_TEMPS.md` |
| `boostcamp` | Boostcamp via Playwright (persistent profile) | `DEVOIRS.md` |
| `sowebot` | SoWeSign API (read-only SoWeBot copy) | `SOWEBOT_STATUS.md` |
| `discord` | webhook or bot (built from `data/normalized/`) | Discord digest |

---

## Project Structure

```text
campus-sync/
├── sync.py                     # single entry point
├── setup.sh                    # Arch + venv + Chromium install
├── scripts/
│   └── run_loop.sh             # two-cadence Bash runner (5m / 30m)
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
│   ├── boostcamp/
│       ├── browser.py          # persistent Chromium
│       ├── auth.py             # Boostcamp + Microsoft + 2FA
│       ├── extract.py          # multi-selector + prose deadlines
│       ├── crawl.py            # courses, sections, assignments, merge
│       ├── render.py           # DEVOIRS.md
│       ├── selectors.py        # default selectors
│       └── service.py
│   ├── sowebot/                # read-only SoWeSign integration
│   │   ├── client.py           # API + safe token refresh
│   │   ├── models.py           # occurrences + check-in windows
│   │   ├── render.py           # SOWEBOT_STATUS.md
│   │   └── service.py
│   └── discord/
│       └── notify.py           # digest build, dedupe, webhook/bot
├── deploy/
│   ├── campus-sync.service     # oneshot `sync.py all`
│   ├── campus-sync.timer       # periodic refresh
│   └── campus-sync-watch.service  # optional continuous `sync.py watch`
├── docs/
│   ├── ARCH_SETUP.md           # Arch, Proton Bridge, Playwright, systemd
│   └── SELECTORS.md            # Boostcamp scraping, snapshots, 2FA
├── vendor/
│   └── sowebot/                # verbatim read-only SoWeBot source
├── tests/                      # offline tests (unittest)
├── data/                       # ignored: raw/, normalized/, logs/, status/
├── browser_profile/            # ignored: Playwright session
├── MAILS_IMPORTANTS.md         # generated, gitignored
├── EMPLOI_DU_TEMPS.md          # generated, gitignored
├── DEVOIRS.md                  # generated, gitignored
├── SOWEBOT_STATUS.md           # generated, gitignored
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
# Sync everything (+ Discord digest when configured)
.venv/bin/python sync.py all

# One module only (local only, no Discord spam)
.venv/bin/python sync.py mail --debug
.venv/bin/python sync.py schedule
.venv/bin/python sync.py boostcamp --debug
.venv/bin/python sync.py sowebot

# First Boostcamp login / Microsoft 2FA
.venv/bin/python sync.py boostcamp --login

# Continuous refresh (stop with Ctrl+C). Stops loudly if manual 2FA/token
# renewal is required instead of retrying forever.
.venv/bin/python sync.py watch
.venv/bin/python sync.py watch --once
.venv/bin/python sync.py watch --interval 600

# Two-cadence runner: SoWeSign every 5m, the rest every 30m (configurable).
./scripts/run_loop.sh
./scripts/run_loop.sh --once   # one SoWeSign job + one full sync, then exit

# Send the SoWeSign alert to its dedicated Discord channel without the digest
.venv/bin/python sync.py sowebot --notify

# Discord digest without re-crawling
.venv/bin/python sync.py notify --dry-run
.venv/bin/python sync.py notify

# Diagnose without running a sync
.venv/bin/python sync.py doctor
.venv/bin/python sync.py doctor --online   # also tests IMAP + iCal + SoWeSign
```

The exit code is `0` when everything is OK (unconfigured modules are `skipped`), `1` when at least one module failed, and `2` for a configuration/fatal error.

### 3. Offline tests

```bash
.venv/bin/python -m unittest discover -s tests -v
```

The tests never contact any service: they cover French/English date parsing, mail scoring and Proton filtering, iCal expansion and Pronote-style rendering (recurrences, timezones, all-day events, room/teacher/state), Boostcamp extraction on a synthetic DOM (including opening-vs-due dates, week labels and prose deadlines), SoWeSign snapshot classification/token refresh with a fake session, and Discord digest building/chunking/deduplication plus one-shot critical-mail mentions.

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
MAIL_REQUIRED=false
```

- Bridge uses a local self-signed certificate: `IMAP_TLS_VERIFY=false` is the usual setting.
- The mailbox is opened **read-only** and mail is read with `BODY.PEEK[]`: no message is ever marked as read.
- If Bridge is down, the module is reported as an error but the rest of the sync continues. Set `MAIL_REQUIRED=true` only if you want `watch` to stop.
- Mail sent by Proton itself (`proton.me`, `protonmail.com`, `notify.proton.me`) and onboarding/storage/system notices are never treated as important, even if a stale digest still contains them.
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

### SoWeSign (SoWeBot integration)

The SoWeSign client is a clean, read-only port of my earlier [SoWeBot](https://github.com/1KuMo/SoWeBot); the original source is kept verbatim under `vendor/sowebot/` for provenance and is never modified at runtime.

```dotenv
SOWEBOT_ENABLED=true
SWS_KEY=
REFRESH_TOKEN=
SOWEBOT_COURSE_TYPES=elearning,conference
SOWEBOT_LOOKAHEAD_DAYS=7
SOWEBOT_TIMEOUT_SECONDS=15
SOWEBOT_PERSIST_REFRESH=true
SOWEBOT_STATUS_FILE=SOWEBOT_STATUS.md
```

- `SWS_KEY` is the access token, `REFRESH_TOKEN` renews it (roughly one month). Copy them from your SoWeSign browser session.
- On `HTTP 400/401` the client refreshes **once**, retries once, and writes the new pair back to **this project's** `.env` (`chmod 600`) when `SOWEBOT_PERSIST_REFRESH=true`. The original SoWeBot folder is never touched.
- If the refresh token itself is expired, the module fails loudly with instructions; it never loops or hangs.
- `campus-sync` only reports windows: `start - openingDelay → start + closingDelay`. It **never signs automatically**.

### Discord digest

```dotenv
DISCORD_ENABLED=true
DISCORD_WEBHOOK_URL=
# or:
# DISCORD_BOT_TOKEN=
# DISCORD_CHANNEL_ID=
# Dedicated SoWeSign channel (bot only; default shown):
DISCORD_SOWEBOT_CHANNEL_ID=1575450822660198482
# Optional: ping this user once per critical email (numeric Discord ID):
DISCORD_MENTION_USER_ID=
DISCORD_NOTIFY_ON_UNCHANGED=false
DISCORD_TIMEOUT_SECONDS=20
```

- A webhook is the simplest option; a bot token + channel id also works.
- The digest is built from `data/normalized/*.json`, so sending it never re-crawls.
- **Critical-mail ping:** when a high-priority school email is detected (cancelled/moved class, room change, urgent exam/deadline, urgent notice), the digest starts with `<@DISCORD_USER_ID> 🔴 **Mail prioritaire — action requise**`. The email identifier is stored in `data/status/discord_mentions.json`, so the same message is never pinged again — even when other digest sections change. Proton system mail is excluded.
- Identical digests are skipped unless `DISCORD_NOTIFY_ON_UNCHANGED=true` or `sync.py notify` is run (forced send). A newly detected critical email forces one send so the ping is not lost.
- **Routing:** with `DISCORD_BOT_TOKEN`, the main digest goes to `DISCORD_CHANNEL_ID` and SoWeSign windows/alerts go to `DISCORD_SOWEBOT_CHANNEL_ID` (default `1575450822660198482`). A webhook is bound to a single channel by Discord, so the SoWeSign channel id is ignored and the SoWeSign status stays in the main digest instead of being posted twice.
- Messages are chunked under Discord's 2000-character limit. `allowed_mentions` is restricted to the user IDs actually present in the message (no `@everyone`/`@here`).
- The webhook URL, bot token and all other secrets are redacted from logs and never included in the message.

### Continuous refresh

```dotenv
WATCH_INTERVAL_SECONDS=900

# Two-cadence Bash runner
SOWEBOT_INTERVAL_SECONDS=300   # 5 minutes
SYNC_INTERVAL_SECONDS=1800     # 30 minutes (use 3600 for hourly)
RUN_LOOP_TICK_SECONDS=15
```

`sync.py watch` runs all modules, sends the digest, sleeps, and repeats. If Boostcamp needs a manual 2FA or SoWeSign needs a new refresh token, the loop stops with exit code `2` and a clear message instead of retrying forever.

`scripts/run_loop.sh` is the recommended always-on option when SoWeSign windows must be caught quickly:

- every `SOWEBOT_INTERVAL_SECONDS` (default **5 min**) it runs `sync.py sowebot --notify`, so the dedicated SoWeSign channel is updated;
- every `SYNC_INTERVAL_SECONDS` (default **30 min**, or `3600` for hourly) it runs `sync.py all --skip-sowebot` once, which refreshes schedule, Boostcamp, mail and sends the Discord digest;
- a single-instance `flock` plus per-job lockfiles (`data/status/run_loop_*.lock`) prevent overlapping runs; a job that is still busy is skipped and logged instead of colliding;
- logs go to the console (stdout/stderr) and `data/logs/run_loop.log` with timestamps, duration and exit code; `--once` exits non-zero if a job fails.

Run it in the foreground, under tmux/systemd, or with `./scripts/run_loop.sh --once` for a smoke test. Do not run it alongside the systemd timer/watch service unless you accept redundant refreshes.

---

## Data Flow & Guarantees

### Mail

`IMAP SEARCH SINCE ... [UNSEEN]` → `BODY.PEEK[]` → MIME parsing (`text/plain` first, HTML fallback) → strip quotes/signatures/footers → local scoring → `MAILS_IMPORTANTS.md`.

- Raw data: `data/raw/mail/<run>/<uid>.eml`
- Normalized: `data/normalized/mail/latest.json`
- The Markdown only contains subject, sender, date, category, why, action, deadline, snippet and links.

### Schedule

Download → raw `.ics` archive → `icalendar` + `recurring-ical-events` (RRULE/EXDATE) → `APP_TIMEZONE` conversion → extract room/teacher/notes → Pronote-style `EMPLOI_DU_TEMPS.md`.

- Raw data: `data/raw/ical/*.ics` (contains the token, therefore ignored)
- Normalized: `data/normalized/schedule/latest.json`
- The Markdown is grouped by ISO week and by day, in chronological `HH:MM – HH:MM` order, with a **🟢 en cours / ⚪ terminé / 🚫 annulé** marker and a “now / next” summary.
- Note shown in the file: **SoWeSign / Boostcamp** remain optional fallbacks if the feed is incomplete.

### Boostcamp

`my_parcours.php` → course links → course pages → week/tab sections (`W48`–`W51`) → assignment pages → `upcoming` calendar → student home → merge/dedupe → `DEVOIRS.md`.

For each page, several strategies are tried:

1. configured selectors (`config/selectors.json` → `config/selectors.local.json`);
2. `<time datetime="...">` attributes;
3. text around “échéance / remise / deadline / due”;
4. direct `/mod/assign/view.php` links;
5. weekly/section blocks and prose around drop boxes (e.g. “chaque dimanche à 23h55 de chaque semaine concernée”);
6. calendar and timeline as safety nets.

Each assignment records its section/week, deadline rule, a short evidence sentence and a confidence level (🟢 structured `<time>`, 🟡 date read from text, 🟠 recurring rule / no date). Recurring rules are summarized at the top of `DEVOIRS.md`.

The crawler archives visited pages (HTML + screenshot) in `data/raw/boostcamp/<run-id>/` so selectors can be tuned without guessing. See [docs/SELECTORS.md](docs/SELECTORS.md).

### SoWeSign

`future-courses?limit=25` → filter categories (`SOWEBOT_COURSE_TYPES`) → compute check-in windows → classify active / later today / upcoming / past → `SOWEBOT_STATUS.md`, plus `data/normalized/sowebot/latest.json` for the digest.

- Tokens are refreshed once on `400/401` and persisted only to this project's `.env`.
- Raw response: `data/raw/sowebot/<run>/courses.json`.
- No signature is ever sent to SoWeSign.

### Discord

`data/normalized/*/latest.json` → compact digest (modules, open check-ins, today/tomorrow courses, upcoming work, important mail) → webhook or bot → deduplicated by SHA-256 in `data/status/discord_last.json`.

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

**Continuous mode (alternative to the timer):**

```bash
cp deploy/campus-sync-watch.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now campus-sync-watch.service
```

`campus-sync-watch.service` runs `sync.py watch` (`WATCH_INTERVAL_SECONDS`, default 15 min) and restarts on failure. Use **either** the timer **or** the watch service, not both, to avoid duplicate Discord digests.
- For a headless server to keep running after SSH closes: `loginctl enable-linger $USER`.
- Headless Playwright needs no screen. Proton Mail Bridge must run in the same user session; if Bridge is a user service, add `After=protonmail-bridge.service` and `Wants=protonmail-bridge.service` to the service.
- Logs: `journalctl --user -u campus-sync.service -n 100` and `data/logs/campus-sync.log`.

Details and checks: [docs/ARCH_SETUP.md](docs/ARCH_SETUP.md).

---

## Security

- No secrets in the code, selectors or Markdown files.
- `.env`, `.env.*` (except `.env.example`), `data/`, `browser_profile/`, generated `.md` files and logs are gitignored. Never force-add them.
- The iCal URL (token), IMAP/Boostcamp passwords, SoWeSign tokens (`SWS_KEY` / `REFRESH_TOKEN`) and the Discord webhook/bot token are masked in the console, log files and exception traces.
- SoWeSign token refreshes are written only to this project's `.env`; the verbatim `vendor/sowebot/` copy is read-only and the original SoWeBot installation is never modified. The adapted copy lives in `campus_sync/sowebot/` and can coexist with a separate original SoWeBot checkout.
- `DISCORD_MENTION_USER_ID` only enables a numeric `<@id>` ping for critical school mail. It is not a secret, but it is personal: keep the real value in `.env`, not in README examples.
- The Discord digest contains only course/assignment/mail metadata — never tokens, webhook URLs or full mail bodies. `allowed_mentions` is limited to the ping user present in the text.
- `scripts/run_loop.sh` reads only the interval keys from `.env` (it never sources the file), stores lockfiles and logs under gitignored `data/`, and does not print credentials.
- The Boostcamp password is only used to fill the form if the persistent profile isn't already logged in. The browser profile contains session cookies: it is gitignored and should stay at `chmod 700`.
- Boostcamp links written to `DEVOIRS.md` are cleaned (`sesskey` removed).
- Mail links are written locally; common tracking parameters are removed.

---

## Moving to Another Server

1. Copy the project **without** `.env`, `data/` or `browser_profile/` (or copy the profile if you accept transferring the session).
2. On the new machine: `./setup.sh`, then recreate `.env` with the same keys (including fresh SoWeSign tokens and the Discord webhook).
3. First Boostcamp login: `sync.py boostcamp --login` (2FA is tied to the session, not just the profile).
4. Check `sync.py doctor`, then enable the timer or the watch service.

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
| SoWeSign HTTP 401 | `SWS_KEY` expired: the client refreshes once via `REFRESH_TOKEN`; if that fails, copy fresh tokens from SoWeSign into `.env` |
| SoWeSign refresh expired (~1 month) | Log in to SoWeSign, copy a new `SWS_KEY` + `REFRESH_TOKEN`, update `.env`, then `sync.py sowebot` |
| Discord digest not sent | Set `DISCORD_WEBHOOK_URL` (or bot token + channel), check `DISCORD_ENABLED`; identical digests are skipped by design |
| Critical mail did not ping | Set `DISCORD_MENTION_USER_ID` (numeric ID), ensure the mail passes the importance threshold and is not Proton system mail; already-pinged IDs are in `data/status/discord_mentions.json` |
| `run_loop.sh` skips a job | A previous run still holds `data/status/run_loop_*.lock`; wait for it or check `data/logs/run_loop.log` |
| `run_loop.sh` exits immediately | Another instance holds `data/status/run_loop.instance.lock`, or the interval values are outside their allowed range |
| `watch` stops with code 2 | A manual action is required (2FA / tokens); fix it then restart the unit |
| No assignment detected | Look at `data/raw/boostcamp/.../*.html`, then `config/selectors.local.json`; see docs/SELECTORS.md |
| Chromium won't start | `sudo pacman -S ...` (see §1), then `.venv/bin/playwright install chromium` |
| Output overwritten by an error | It isn't: an error keeps the last valid file and writes a message to `SYNC_STATUS.md` |

---

## V1 Limitations

- The Discord relay is webhook/bot based and sends a digest, not an interactive bot.
- SoWeSign windows are informational only: campus-sync never signs attendance.
- Mail scoring is heuristic (FR/EN keywords), not a language model.
- Boostcamp may change its DOM: selectors are overridable and snapshots make maintenance easier. Prose deadlines are best-effort, hence the confidence marker.
- Microsoft 2FA can't be automated safely; V1 favors a persistent session and an explicit failure in non-interactive mode. The `watch` loop stops rather than retrying forever.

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
