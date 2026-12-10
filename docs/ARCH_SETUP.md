# Installation et exploitation sur Arch Linux

Ce document complète le [README](../README.md) pour une machine Arch Linux
allumée en permanence. Il couvre les paquets, Proton Mail Bridge, Playwright,
systemd `--user`, la sécurité et le dépannage.

## 1. Prérequis

| Besoin | Paquet / version |
|---|---|
| Python | `python` ≥ 3.10 (testé avec 3.14) |
| Environnement isolé | `python -m venv` |
| Dépendances natives Playwright | `nss`, `atk`, `at-spi2-atk`, `cups`, `libdrm`, `libxkbcommon`, `libxcomposite`, `libxdamage`, `libxfixes`, `libxrandr`, `libxshmfence`, `mesa`, `pango`, `alsa-lib` |
| Proton Mail Bridge | application officielle Proton (paquet AUR `protonmail-bridge-bin` ou build AUR `protonmail-bridge`) |
| Ordonnanceur | `systemd` (fourni par Arch) |

Installation des paquets de base et des bibliothèques Chromium :

```bash
sudo pacman -S --needed python python-pip \
  nss atk at-spi2-atk cups libdrm libxkbcommon libxcomposite \
  libxdamage libxfixes libxrandr libxshmfence mesa pango alsa-lib
```

> `playwright install-deps` cible surtout Debian/Ubuntu et peut échouer sur
> Arch. L'installation manuelle ci-dessus est la voie fiable.

## 2. Installer le projet

```bash
cd campus-sync
chmod +x setup.sh
./setup.sh
```

Le script crée `.venv/`, installe `requirements.txt`, copie `.env.example`
vers `.env`, applique `chmod 600 .env`, crée `data/` et installe Chromium.

Vérifications :

```bash
.venv/bin/python --version
.venv/bin/python sync.py doctor
.venv/bin/playwright install chromium   # si setup.sh n'a pas pu le faire
```

Sur Arch, Playwright peut afficher `OS not officially supported`. C'est un
avertissement : Chromium headless fonctionne.

## 3. Proton Mail Bridge

Bridge doit tourner **dans la session utilisateur** qui exécute campus-sync.
Il expose un IMAP local, généralement `127.0.0.1:1143` en STARTTLS avec un
certificat auto-signé.

1. Lancer Bridge (`protonmail-bridge` ou l'entrée de menu).
2. Se connecter au compte Proton et déverrouiller le coffre.
3. Dans Bridge : **Mailbox details / IMAP**, activer IMAP.
4. Copier le **mot de passe Bridge** affiché par Bridge — ce n'est pas le mot
   de passe Proton.
5. Renseigner `.env` :

```dotenv
IMAP_HOST=127.0.0.1
IMAP_PORT=1143
IMAP_SSL_MODE=starttls
IMAP_TLS_VERIFY=false
IMAP_USER=vous@proton.me
IMAP_PASSWORD=mot-de-passe-bridge
IMAP_MAILBOX=INBOX
```

Le module ouvre la boîte en lecture seule et lit avec `BODY.PEEK[]` : les
messages ne sont pas marqués comme lus.

### Bridge sans session graphique

Bridge a besoin du trousseau de la session utilisateur. Sur un serveur sans
écran, démarrez-le dans la même session que le timer (par exemple via un
service systemd `--user`), puis vérifiez :

```bash
ss -ltnp | grep 1143
.venv/bin/python sync.py doctor --online
```

Si Bridge est un service utilisateur, décommentez dans
`deploy/campus-sync.service` :

```ini
After=protonmail-bridge.service
Wants=protonmail-bridge.service
```

## 4. Flux iCal Omnes

Copier le lien privé `.ics` depuis Omnes/Boostcamp dans `.env` :

```dotenv
ICAL_URL=https://.../calendar.ics?token=...
ICAL_DAYS_AHEAD=14
```

- Les URLs `webcal://` sont converties en `https://`.
- Le token est masqué dans les logs, mais il reste présent dans
  `data/raw/ical/*.ics` : ce dossier est ignoré par git.
- Le module affiche les événements d'aujourd'hui à J+N, développe les
  récurrences (`RRULE`, `EXDATE`) et convertit les fuseaux vers
  `APP_TIMEZONE`.

## 5. Première connexion Boostcamp / Microsoft 2FA

```bash
# Session graphique nécessaire pour la 2FA
.venv/bin/python sync.py boostcamp --login
```

La commande force Chromium visible, ouvre le portail ADFS/Microsoft, préremplit
éventuellement les champs vides si des identifiants sont dans `.env`, mais
**ne soumet jamais le formulaire automatiquement**. Termine la connexion et la
2FA dans la fenêtre ; le script attend ensuite que la session soit valide
(maximum `max(BOOSTCAMP_LOGIN_TIMEOUT_MS, BOOSTCAMP_2FA_TIMEOUT_MS)`).
Le profil persistant `browser_profile/` conserve les cookies.

Ensuite, les runs automatiques utilisent :

```dotenv
BOOSTCAMP_HEADLESS=true
BOOSTCAMP_INTERACTIVE=false
```

Si Microsoft redemande une 2FA, le run échoue proprement au lieu d'attendre
indéfiniment. `SYNC_STATUS.md` indique alors de relancer `--login`.

Le profil navigateur contient des cookies de session :

```bash
chmod 700 browser_profile
```

## 6. SoWeSign, Discord et rafraîchissement continu

### SoWeSign (intégration SoWeBot)

Le client est un portage propre et **lecture seule** de SoWeBot ; la source
originale est conservée telle quelle dans `vendor/sowebot/` et n'est jamais
modifiée.

```dotenv
SOWEBOT_ENABLED=true
SWS_KEY=
REFRESH_TOKEN=
SOWEBOT_COURSE_TYPES=elearning,conference
SOWEBOT_LOOKAHEAD_DAYS=7
SOWEBOT_PERSIST_REFRESH=true
```

- `SWS_KEY` est le jeton d'accès, `REFRESH_TOKEN` le renouvelle (environ un
  mois). Copie-les depuis ta session SoWeSign.
- Sur `400/401`, le client rafraîchit **une fois**, réessaie une fois, puis
  écrit le nouveau couple dans le `.env` de **ce projet** (`chmod 600`) si
  `SOWEBOT_PERSIST_REFRESH=true`. Le dossier SoWeBot d'origine n'est jamais
  touché.
- Si le refresh token est expiré, le module échoue clairement : récupère un
  nouveau couple et relance `sync.py sowebot`.
- Aucune signature automatique : seules les fenêtres de pointage sont affichées.

### Discord

```dotenv
DISCORD_ENABLED=true
DISCORD_WEBHOOK_URL=
# ou DISCORD_BOT_TOKEN= + DISCORD_CHANNEL_ID=
# Salon dédié aux alertes SoWeSign (bot uniquement) :
DISCORD_SOWEBOT_CHANNEL_ID=1575450822660198482
# Mention optionnelle pour un mail critique (ID numérique Discord) :
DISCORD_MENTION_USER_ID=
DISCORD_NOTIFY_ON_UNCHANGED=false
WATCH_INTERVAL_SECONDS=900
```

- Le digest est construit depuis `data/normalized/*.json` (aucun re-crawl).
- Avec un **bot**, le digest principal va dans `DISCORD_CHANNEL_ID` et les
  fenêtres/erreurs SoWeSign dans `DISCORD_SOWEBOT_CHANNEL_ID` (valeur par défaut
  `1575450822660198482`). Avec un **webhook**, Discord fixe le salon : l'ID
  SoWeSign est ignoré et son statut reste dans le digest principal, sans doublon.
- Si `DISCORD_MENTION_USER_ID` est défini, un mail prioritaire (cours annulé ou
  déplacé, changement de salle, examen/échéance urgente) ajoute
  `<@ID> 🔴 **Mail prioritaire — action requise**` en tête du digest. Les
  identifiants déjà notifiés sont conservés dans
  `data/status/discord_mentions.json` : un même mail ne ping jamais deux fois,
  même si le reste du digest change. Les mentions autorisées sont limitées à cet
  ID configuré (`allowed_mentions.users`), jamais aux ID trouvés dans un mail.
- Les mails émis par Proton (`proton.me`, `protonmail.com`, `notify.proton.me`)
  et les notices d'onboarding/stockage ne sont jamais considérés comme
  importants, y compris dans un ancien `latest.json`.
- Un digest identique n'est pas renvoyé, sauf `DISCORD_NOTIFY_ON_UNCHANGED=true`
  ou `sync.py notify` (envoi forcé). Un nouveau mail critique force toutefois un
  envoi pour ne pas perdre le ping.
- `sync.py watch` boucle toutes les `WATCH_INTERVAL_SECONDS`. Si une 2FA ou un
  jeton expiré nécessite une action manuelle, la boucle s'arrête avec le code 2
  au lieu de réessayer indéfiniment.

### Runner Bash à deux cadences

`scripts/run_loop.sh` est l'option recommandée pour attraper rapidement les
fenêtres SoWeSign :

```dotenv
SOWEBOT_INTERVAL_SECONDS=300   # 5 min
SYNC_INTERVAL_SECONDS=1800     # 30 min (3600 pour une heure)
RUN_LOOP_TICK_SECONDS=15
```

- Toutes les `SOWEBOT_INTERVAL_SECONDS`, il lance `sync.py sowebot --notify`
  (rafraîchissement + alerte sur le salon SoWeSign dédié).
- Toutes les `SYNC_INTERVAL_SECONDS`, il lance `sync.py all --skip-sowebot`
  (emploi du temps, Boostcamp, mails, digest Discord).
- Un verrou d'instance (`data/status/run_loop.instance.lock`) empêche deux
  boucles de tourner ensemble ; des verrous par job
  (`data/status/run_loop_*.lock`) empêchent les chevauchements. Un job encore
  occupé est sauté et journalisé, pas exécuté en parallèle.
- Les logs horodatés vont sur la console (stdout/stderr) et dans
  `data/logs/run_loop.log`.
- `./scripts/run_loop.sh --once` exécute un cycle de chaque job pour tester et
  renvoie un code non nul si l'un des deux échoue.

Utilise **soit** ce runner, **soit** le timer/watch systemd, pas les deux.

## 7. systemd `--user`

### Installation du service et du timer

```bash
mkdir -p ~/.config/systemd/user
cp deploy/campus-sync.service deploy/campus-sync.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now campus-sync.timer
```

Vérifications :

```bash
systemctl --user list-timers campus-sync.timer
systemctl --user status campus-sync.service
journalctl --user -u campus-sync.service -n 100 --no-pager
```

Le service est un `Type=oneshot` qui lance `sync.py all` (mails, emploi du
temps, Boostcamp, SoWeSign, puis digest Discord). Le timer démarre 3 minutes
après le boot, puis toutes les 3 heures, avec un délai aléatoire et
`Persistent=true` (rattrapage après une machine éteinte).

### Rafraîchissement continu (alternative au timer)

```bash
cp deploy/campus-sync-watch.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now campus-sync-watch.service
```

`campus-sync-watch.service` lance `sync.py watch` et redémarre en cas d'échec,
sauf pour le code 2 (action manuelle requise) grâce à
`RestartPreventExitStatus=2`. Utilise **soit** le timer, **soit** ce service,
pas les deux, pour éviter les digests Discord en double.

### Fonctionner après la fermeture de la session SSH

Par défaut, les services `--user` s'arrêtent quand la dernière session de
l'utilisateur se termine. Pour un serveur always-on :

```bash
loginctl enable-linger "$USER"
```

Vérifier :

```bash
loginctl show-user "$USER" -p Linger
```

### Adapter les chemins

Les unités utilisent `%h/campus-sync`. Si le projet est ailleurs, remplacez
les chemins dans `ExecStart`, `WorkingDirectory` et `Documentation`. Le
service peut aussi charger un fichier d'environnement dédié, mais `.env` est
déjà lu par l'application : ne dupliquez pas les secrets dans l'unité.

### Modifier la cadence

Dans `deploy/campus-sync.timer` :

```ini
OnUnitActiveSec=3h
```

Après modification : `systemctl --user daemon-reload`, puis
`systemctl --user restart campus-sync.timer`.

### Lancer une synchronisation à la demande

```bash
systemctl --user start campus-sync.service
journalctl --user -u campus-sync.service -f
```

## 8. Sécurité et sauvegarde

À ne jamais versionner :

- `.env` (identifiants, token iCal, jetons SoWeSign, webhook Discord) ;
- `data/` (mails bruts, `.ics`, snapshots Boostcamp, réponses SoWeSign, logs) ;
- `browser_profile/` (cookies de session) ;
- les fichiers Markdown générés (informations personnelles).

Le `.gitignore` les couvre déjà. Vérifier avant tout commit :

```bash
git status --short
git check-ignore -v .env data browser_profile MAILS_IMPORTANTS.md
```

Permissions recommandées :

```bash
chmod 700 data browser_profile
chmod 600 .env
```

Sauvegarde minimale : `.env` (dans un gestionnaire de secrets), éventuellement
`config/selectors.local.json`, et le code. Il n'est pas nécessaire de
sauvegarder `data/` ni le profil navigateur, qui peut être recréé par
`sync.py boostcamp --login`.

## 9. Dépannage

| Symptôme | Diagnostic |
|---|---|
| `IMAP en échec` | Bridge lancé ? IMAP activé ? mot de passe **Bridge** ? port 1143 libre ? |
| `iCal HTTP 401/403` | token expiré : régénérer le lien côté Omnes et mettre à jour `ICAL_URL` |
| SoWeSign `HTTP 401` | `SWS_KEY` expiré : le client rafraîchit une fois ; sinon recopier `SWS_KEY` + `REFRESH_TOKEN` dans `.env` |
| SoWeSign refresh expiré | se reconnecter à SoWeSign, copier un nouveau couple de jetons, puis `sync.py sowebot` |
| Digest Discord absent | vérifier `DISCORD_WEBHOOK_URL` (ou bot + salon) et `DISCORD_ENABLED` ; un digest identique est ignoré par design |
| `watch` s'arrête avec le code 2 | action manuelle requise (2FA / jetons) ; corriger puis redémarrer l'unité |
| `Chromium absent` | `.venv/bin/playwright install chromium` puis vérifier les bibliothèques natives |
| Chromium ne démarre pas | lancer `sync.py boostcamp --headed --debug` pour voir l'erreur |
| 2FA demandée en timer | comportement voulu : relancer `--login` en session graphique |
| Erreur ADFS `invalid ID` / identifiant vide | vérifier `login_username_input` (`UserName` / `#userNameInput`) ; un run automatique refuse désormais de soumettre sans identifiant |
| Aucun devoir détecté | consulter les snapshots `data/raw/boostcamp/<run>/` et [SELECTORS.md](SELECTORS.md) |
| Écriture impossible | vérifier les droits sur `data/`, `browser_profile/` et la racine du projet |
| Service `--user` arrêté après SSH | `loginctl enable-linger "$USER"` |
| Timer ne se déclenche pas | `systemctl --user list-timers --all`, `journalctl --user -u campus-sync.timer` |

Consulter aussi `SYNC_STATUS.md`, `data/status/latest.json` et
`data/logs/campus-sync.log`. Les secrets y sont masqués.

## 10. Mise à jour

```bash
cd campus-sync
git pull
.venv/bin/pip install -r requirements.txt
.venv/bin/playwright install chromium
.venv/bin/python sync.py doctor
.venv/bin/python sync.py all
```

Après une mise à jour de Playwright, relancer l'installation de Chromium est
nécessaire.
