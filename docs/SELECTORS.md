# Boostcamp : extraction, sélecteurs et 2FA

Le crawler Boostcamp est volontairement **multi-stratégies**. Aucun sélecteur
unique n'est considéré comme fiable : Moodle/Omnes change de thème, de langue
et parfois de structure HTML. En cas de doute, le crawler archive la page pour
permettre un ajustement sans deviner.

> Les sélecteurs par défaut n'ont pas été validés contre le DOM réel de votre
> compte. Le premier run doit donc être inspecté via les snapshots, puis
> ajusté si nécessaire dans `config/selectors.local.json`.

## 1. Parcours de crawl

```text
my_parcours.php
  ├─ collecte des liens /course/view.php?id=...
  ├─ pour chaque cours :
  │    ├─ onglets/blocs repliés (dépliés si le lien reste sur la page)
  │    ├─ sections hebdomadaires (W48–W51, Semaine 48, onglets)
  │    ├─ lignes d'activités (li.activity, .assign, liens /mod/assign/view.php)
  │    ├─ consignes en prose autour des remises (« chaque dimanche à 23h55 »)
  │    ├─ détail de chaque devoir (/mod/assign/view.php?id=...)
  │    └─ fusion des informations
  ├─ calendar/view.php?view=upcoming   (filet de sécurité)
  ├─ home/student                     (timeline, filet de sécurité)
  └─ déduplication -> DEVOIRS.md
```

À chaque étape :

1. des sélecteurs configurables sont essayés ;
2. les attributs `<time datetime="...">` sont lus ;
3. le texte autour des libellés (`échéance`, `remise`, `deadline`, `due`) est
   analysé ;
4. les liens directs `/mod/assign/view.php` servent de dernier recours ;
5. les blocs hebdomadaires et la prose autour des remises sont extraits avec
   une règle conservée telle quelle et un niveau de confiance
   (🟢 structuré, 🟡 texte, 🟠 récurrent/absent) ;
6. les pages sont archivées sous `data/raw/boostcamp/<run-id>/`.

## 2. Fichiers de sélecteurs

| Fichier | Rôle | Git |
|---|---|---|
| `campus_sync/boostcamp/selectors.py` | valeurs par défaut du code | suivi |
| `config/selectors.json` | surcharges lisibles, versionnées | suivi |
| `config/selectors.local.json` | réglages propres à la machine | ignoré |

L'ordre de fusion est : défauts → `config/selectors.json` →
`config/selectors.local.json`. La fusion est récursive pour les objets, mais
**une liste remplace entièrement la liste précédente** (elle ne s'y ajoute
pas). Pour conserver des sélecteurs par défaut, recopiez-les dans votre
override puis ajoutez le vôtre.

Les chemins sont configurables :

```dotenv
BOOSTCAMP_SELECTORS_FILE=config/selectors.json
BOOSTCAMP_LOCAL_SELECTORS_FILE=config/selectors.local.json
```

## 3. Clés de sélecteurs

### Cookies et session

| Clé | Usage |
|---|---|
| `cookie_accept` | boutons de consentement (FR/EN) |
| `user_menu` | preuve visuelle d'une session connectée |
| `login_username_input` | champ identifiant ; ADFS Omnes `input[name='UserName']` / `#userNameInput`, puis email Microsoft |
| `login_password_input` | champ mot de passe ; ADFS `input[name='Password']` / `#passwordInput` |
| `login_submit` | bouton suivant / connexion ; ADFS `#submitButton` |
| `stay_signed_in_no` | refus de « rester connecté » |

### Mes cours (`my_parcours.php`)

| Clé | Usage |
|---|---|
| `course_link` | liens vers les cours (`/course/view.php?id=...`) |
| `course_title` | titre du cours sur sa page |
| `course_section` | blocs/sections d'un cours (`li.section`, `[data-region='section']`…) |
| `section_title` | titre d'une section (`h3.sectionname`, `Semaine 48`, `W48`…) |
| `course_tab` | onglets de cours (cliqués seulement si le lien reste sur la page) |
| `section_toggle` | blocs repliés à déplier (`aria-expanded='false'`) |

### Liste des activités d'un cours

| Clé | Usage |
|---|---|
| `assignment_item` | conteneur d'une activité/devoir |
| `assignment_title` | titre lisible dans le conteneur |
| `assignment_link` | lien vers `/mod/assign/view.php` |
| `assignment_due` | bloc contenant la date de remise |
| `assignment_status` | badge/texte de statut (remis, à faire…) |
| `assignment_description` | description/consignes courtes |
| `direct_assignment_link` | filet de sécurité : tous les liens de devoir |

### Page de détail d'un devoir

| Clé | Usage |
|---|---|
| `assignment_page_title` | titre principal |
| `assignment_page_description` | consignes complètes |
| `assignment_page_status` | statut de remise |
| `due_label_rows` | lignes libellé + date (`Ouvert`, `Remise`, `Échéance`) |

`due_label_rows` est important : Moodle affiche souvent **deux** dates
(ouverture et remise). Le code lit d'abord le libellé, puis associe la date au
libellé « remise/échéance » pour éviter de prendre la date d'ouverture comme
échéance.

### Calendrier et accueil

| Clé | Usage |
|---|---|
| `calendar_event` | éléments de la liste `calendar/view.php?view=upcoming` |
| `calendar_title` | titre d'un événement |
| `calendar_due` | date/heure d'un événement |
| `timeline_event` | éléments de la timeline `home/student` |

## 4. Format d'une surcharge

`config/selectors.local.json` (ignoré par git) :

```json
{
  "course_link": [
    ".coursebox a[href*='/course/view.php']",
    "a[href*='/course/view.php?id=']",
    ".my-custom-course-card a"
  ],
  "assignment_item": [
    "li.activity.modtype_assign",
    "div.cm-item:has(a[href*='/mod/assign/view.php'])"
  ],
  "due_label_rows": [
    "[data-region='activity-dates'] tr",
    ".custom-deadline-row"
  ]
}
```

Playwright accepte la syntaxe CSS, `:has-text()`, `:has()`, `:visible` et
`xpath=...`. Utilisez de préférence des attributs stables
(`data-region`, `href`, classes Moodle) plutôt que des positions (`nth-child`).

## 5. Diagnostic d'un run

```bash
# Trace détaillée + snapshots
.venv/bin/python sync.py boostcamp --debug

# Chromium visible, sans attendre la 2FA (inspection manuelle)
.venv/bin/python sync.py boostcamp --headed --debug
```

Les snapshots sont écrits dans :

```text
data/raw/boostcamp/<AAAAMMJJ-HHMMSS>/
├── 001-my_parcours.html
├── 001-my_parcours.png
├── 002-course-<titre>.html
├── ...
├── 0xx-assignment-<titre>.html
├── 0xx-calendar-upcoming.html
├── 0xx-home-student.html
└── manifest.json
```

`manifest.json` résume les cours, le nombre de devoirs et les alertes.

### Trouver un bon sélecteur

1. Ouvrir le snapshot HTML dans un navigateur ou l'inspecteur.
2. Chercher un conteneur stable autour du devoir (souvent
   `li.activity.modtype_assign`).
3. Tester dans la console du navigateur :

```js
document.querySelectorAll("li.activity.modtype_assign").length
```

4. Vérifier que le conteneur contient bien le titre, le lien
   `/mod/assign/view.php`, la date de remise et le statut.
5. Ajouter le sélecteur dans `config/selectors.local.json`.
6. Relancer `sync.py boostcamp --debug` et vérifier `DEVOIRS.md`.

Si un cours est détecté mais aucun devoir ne l'est :

- vérifier que `assignment_item` correspond au thème ;
- vérifier que `assignment_due` ou `due_label_rows` contient une date ;
- vérifier que le lien pointe vers `/mod/assign/` ;
- augmenter temporairement `BOOSTCAMP_MAX_ASSIGNMENT_PAGES` si beaucoup de
  devoirs sont visités.

## 6. Dates et statuts

- Les dates ISO (`<time datetime="...">`) sont privilégiées.
- Les dates françaises (`15 décembre 2026 à 14h`, `15/12/2026`) sont analysées
  par `campus_sync/utils/dates.py`.
- Sans heure explicite, l'échéance est placée à **23:59** le jour indiqué.
- Les libellés de statut sont normalisés : `À faire`, `Remis`, `En retard`,
  `Brouillon`, `En attente`, `Inconnu`.
- Une date de remise absente n'empêche pas d'afficher le devoir ; il apparaît
  dans la section « sans échéance ».

## 7. Connexion et 2FA

Le crawler distingue :

- **session valide** : `user_menu` visible, pas de formulaire de mot de passe,
  pas de page login/SSO ;
- **login Boostcamp/Microsoft** : URL de login, champ mot de passe, marqueurs
  `microsoftonline`, `adfs`, `saml`, etc. ;
- **2FA** : textes du type `Vérifiez votre identité`, `Authenticator`,
  `Saisissez le code`, `Approve sign-in request` ;
- **sélecteur de compte** Microsoft : choix du compte existant.

Comportement :

| Situation | `--login` (interactif) | Run automatique |
|---|---|---|
| Profil déjà connecté | utilise la session | utilise la session |
| Formulaire ADFS/Microsoft | préremplit les champs **vides** si identifiants fournis, **ne soumet jamais** | remplit l'identifiant puis le mot de passe, puis soumet une fois |
| Mot de passe visible sans champ identifiant | avertit et attend l'action manuelle | s'arrête sans soumettre (évite l'erreur `invalid ID`) |
| 2FA | attend la validation manuelle | échoue proprement |
| Mode non interactif | — | message explicite dans `SYNC_STATUS.md` |

En mode `--login`, l'attente dure au maximum
`max(BOOSTCAMP_LOGIN_TIMEOUT_MS, BOOSTCAMP_2FA_TIMEOUT_MS)` (3 min par défaut
avec les valeurs fournies). Aucun terminal n'est requis : le mode interactif
est activé explicitement par `--login`. Un timer systemd doit laisser
`BOOSTCAMP_INTERACTIVE=false` pour ne jamais bloquer.

Le formulaire ADFS Omnes peut afficher l'identifiant et le mot de passe sur la
même page. C'est le cas couvert par les sélecteurs `UserName` /
`#userNameInput` : l'identifiant est rempli avant le mot de passe, et un champ
identifiant introuvable bloque la soumission au lieu d'envoyer un formulaire
incomplet.

Première connexion :

```bash
.venv/bin/python sync.py boostcamp --login
```

Puis vérifier que `browser_profile/` existe et que les runs headless
fonctionnent :

```bash
.venv/bin/python sync.py boostcamp
```

## 8. Limites connues

- Le DOM réel peut différer des sélecteurs par défaut : c'est pourquoi les
  snapshots et les overrides existent.
- Les pages très dynamiques peuvent nécessiter un délai supplémentaire ; le
  crawler attend déjà `domcontentloaded` + 700 ms et des timeouts Playwright.
- Un changement de thème peut casser la collecte des cours ; dans ce cas,
  vérifier d'abord `course_link` et `assignment_item`.
- La 2FA Microsoft n'est jamais contournée : une session persistante ou une
  validation manuelle est requise.
