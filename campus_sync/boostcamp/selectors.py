"""Default Playwright selectors for Boostcamp (Moodle-based).

The crawler does not rely on a single selector. Each key is a list: the first
matching element wins, and generic fallbacks run afterwards. Override these in
config/selectors.json (tracked) or config/selectors.local.json (ignored) after
inspecting your own pages with browser devtools.

Selectors use Playwright CSS syntax; `:has-text()` and `:visible` are valid.
"""

from __future__ import annotations

from typing import Any

DEFAULT_SELECTORS: dict[str, Any] = {
    # Cookie banners vary by region/language.
    "cookie_accept": [
        "button:has-text('Tout accepter')",
        "button:has-text('Accepter')",
        "button:has-text('Accept all')",
        "button:has-text('J\\'accepte')",
        "[id*='cookie'] button",
    ],
    "user_menu": [
        "a[href*='logout']",
        "[data-region='user-menu']",
        ".usermenu",
        "#user-menu-toggle",
        ".userpicture",
    ],
    "login_password_input": [
        # Omnes ADFS
        "input[name='Password']:visible",
        "#passwordInput:visible",
        "input[type='password']:visible",
        "input[name='password']:visible",
        "#password:visible",
    ],
    "login_username_input": [
        # Omnes ADFS uses a text/domain input such as UserName / #userNameInput.
        "input[name='UserName']:visible",
        "#userNameInput:visible",
        "input[name='username']:visible",
        "input[name='loginfmt']:visible",
        "input[type='email']:visible",
        "input[autocomplete='username']:visible",
        "#username:visible",
    ],
    "login_submit": [
        # Omnes ADFS
        "#submitButton:visible",
        "button[type='submit']:visible",
        "input[type='submit']:visible",
        "#idSIButton9:visible",
        "button:has-text('Se connecter')",
        "button:has-text('Sign in')",
        "button:has-text('Suivant')",
        "button:has-text('Next')",
    ],
    "stay_signed_in_no": [
        "#idBtn_Back",
        "button:has-text('Non')",
        "button:has-text('No')",
    ],

    # my_parcours course cards/links.
    "course_link": [
        ".coursebox a[href*='/course/view.php']",
        "[data-region='course-content'] a[href*='/course/view.php']",
        "a[href*='/course/view.php?id=']",
        "a[href*='/course/view.php']",
        ".card a[href*='/course/']",
    ],
    "course_title": [
        "h1",
        ".page-header-headings h1",
        "[data-region='course-header'] h1",
        ".coursename",
        ".course-title",
    ],

    # Course sections / weekly blocks (W48, "Semaine 48", tabs, Moodle sections).
    # Moodle renders all sections in the same page most of the time, so a DOM
    # scan is more reliable than clicking every tab.
    "course_section": [
        "li.section.main",
        "li.section",
        "div.section.main",
        "div[data-sectionid]",
        ".course-section",
        "section.section",
        "[data-region='course-content'] > ul > li",
        "[data-region='section']",
    ],
    "section_title": [
        "h3.sectionname",
        ".sectionname",
        "[data-region='section-title']",
        ".section-title",
        "h3",
        "h4",
        "a[href*='section=']",
    ],
    "direct_assignment_link": [
        "a[href*='/mod/assign/view.php']",
        "a[href*='/mod/assign/']",
    ],
    # Tabs / collapsed blocks: clicked only when they stay on the same page.
    "course_tab": [
        "a.nav-link[data-toggle='tab']",
        "a[data-toggle='tab']",
        "[role='tab']",
    ],
    "section_toggle": [
        "a[data-toggle='collapse'][aria-expanded='false']",
        "button[data-toggle='collapse'][aria-expanded='false']",
    ],

    # Activity/assignment rows on a course page.
    "assignment_item": [
        "li.activity.modtype_assign",
        "li.activity.assign",
        "[data-for='cmitem'].modtype_assign",
        ".activity.assign",
        ".activity-item:has(a[href*='/mod/assign/view.php'])",
        "tr:has(a[href*='/mod/assign/view.php'])",
        "li:has(a[href*='/mod/assign/view.php'])",
        "div:has(> a[href*='/mod/assign/view.php'])",
    ],
    "assignment_title": [
        ".instancename",
        ".activityname",
        "a[href*='/mod/assign/view.php']",
        "a",
        "h3",
        "h4",
    ],
    "assignment_link": [
        "a[href*='/mod/assign/view.php']",
        "a[href*='/mod/assign/']",
    ],
    "assignment_due": [
        "[data-region='activity-dates']",
        ".activity-dates",
        ".displaydescription",
        ".duedate",
        ".assignment-date",
    ],
    "assignment_status": [
        ".submissionstatussubmitted",
        ".submissionstatus",
        "[data-region='submission-status']",
        ".badge",
        ".text-success",
        ".text-danger",
    ],
    "assignment_description": [
        ".activity-description",
        ".activityaltcontent",
        ".description",
        ".summary",
        ".text-muted",
    ],

    # Assignment detail page.
    "assignment_page_title": [
        "h1",
        ".page-header-headings h1",
        "[role='main'] h1",
        ".activity-header h2",
    ],
    "assignment_page_description": [
        "#intro",
        ".activity-description",
        "[data-region='activity-information'] .activity-description",
        "[role='main'] .no-overflow",
        ".box.generalbox",
        ".assignmenttext",
    ],
    "assignment_page_status": [
        "[data-region='submission-status']",
        ".submissionstatussubmitted",
        ".submissionstatus",
        ".badge",
        "table.submissionstatus",
    ],
    "due_label_rows": [
        "[data-region='activity-dates'] tr",
        "[data-region='activity-dates'] > div",
        ".activity-dates tr",
        ".activity-dates > div",
        ".activity-dates",
        ".displaydescription",
        "table tr",
        "dl > div",
        "li",
    ],

    # Upcoming calendar / timeline events.
    "calendar_event": [
        "[data-region='event-list-item']",
        "[data-region='event-item']",
        ".calendar_event",
        ".event",
        "li:has(a[href*='/calendar/view.php'])",
        "div:has(a[href*='/mod/assign/view.php'])",
    ],
    "calendar_title": [
        "a[href*='/calendar/view.php']",
        "a[href*='/mod/assign/view.php']",
        ".eventname",
        "h3",
        "h4",
        "a",
    ],
    "calendar_due": [
        "time[datetime]",
        "[data-region='event-date']",
        ".date",
        ".event-date",
    ],
    "timeline_event": [
        "[data-region='timeline'] [data-region='event-list-item']",
        "[data-region='event-list-item']",
        ".timeline .event",
        "li:has(a[href*='/mod/assign/view.php'])",
    ],
}
