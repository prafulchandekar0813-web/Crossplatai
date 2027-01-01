"""The public Home page: brand, navigation (with dropdowns), headline, footer and a few simple pages. The admin edits it; anyone may read it.

It lives in one JSON file in the data folder. Everything is validated before it is saved, so a bad edit never reaches the page: links may only
go to the Home page, the workbench, one of the site's own pages, or an https, mailto or tel address (never javascript: or data:).
"""
import copy
import json
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, List

MAX_NAV, MAX_CHILDREN, MAX_PAGES, MAX_COLUMNS, MAX_LINKS = 8, 8, 20, 4, 8
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
URL = re.compile(r"^(?:https://[^\s]+|http://[^\s]+|mailto:[^\s@]+@[^\s@]+|tel:\+?[0-9 ()\-]{4,24})$", re.I)
RESERVED_SLUGS = {"home", "login", "chat", "files", "build", "manage", "memory", "knowledge", "admin", "review", "profile", "subscription", "page"}

GETTING_STARTED = """# Create an account
Choose Log in, then Create an account (if sign-ups are open). Pick a username and a password of at least 8 characters. Your chats, files and apps are private to your account.

# Start a build
Press Build to open the workbench. Describe what you want in the chat: who will use the app, what it must do, and anything it has to include, such as a login, payments or a look you like. The assistant asks only what it needs.

# What happens next
- For a larger build the assistant usually writes a short plan first, with the options it considered and the risks, so you can correct it before any code is written.
- It writes the files, starts the app and checks it. When the server has a browser available it also looks at the screens at phone and desktop sizes.
- It then tells you what it verified and what it could not. Read that part before you publish.

# Tips for good results
- Say who uses the app and the three most important things they do.
- Once the first version works, ask for one change at a time.
- If a task stops, send "continue". When a usage limit is reached the chat shows a countdown and a Continue button.
- Open Files to see everything the assistant wrote, and to download the project as a .zip.
- If an answer is wrong, say what is wrong. The assistant can read its own output and fix it."""

MANAGING = """# Preview while you build
Preview app in the sidebar opens the app the way your customers will see it, so you can try it before you publish.

# Publish and manage
Build app gives an app its own link, and can make installable Android and Windows versions. Manage app is where you look after it afterwards: enter the App ID and the management password you received when the app was created.

- Update: send new content, the app name or logo, or a new backend.
- Hosting: deploy, restart, stop, read the log, open the admin, and take or restore backups.
- Your keys: the secrets and settings your app needs (see Keys, data and hosting).

# Open admin
For a Python app that keeps its data in SQLite or JSON files and has no admin of its own, the platform builds one automatically. Every table gets browse, add, edit and delete. A table named users, members or customers is listed first as Users, where you can change a role or plan, give a free plan until a date, block or unblock someone, or delete them. Password, token and secret columns are never shown or changed.
If your app writes its own /admin pages, the platform leaves them alone. An app that uses a hosted database such as Postgres or MySQL does not get the automatic admin, and the assistant will tell you so.

# Changing a deployed app
When the assistant changes your backend, the live app does not change until you update it:
- Open Files and download the project folder as a .zip.
- In Manage app, under Change the app itself, choose the .zip and enter a higher version, then press Save details.
- Press Update at the top. It deploys the saved files and restarts the app.
- Press Open admin to check the result."""

KEYS = """# Your keys (environment variables)
Manage app > Hosting has a box for the settings your app reads from its environment. It lists what your project asks for (from .env.example and the code) marked needed, and what you already saved marked saved.
- Type a value next to a name, or press Add variable for a new one.
- Or upload a .env file. Its values fill the box so you can check and change them. The file is read in your browser and is not stored or deployed.
- Press Save and deploy. Everything is checked first, saved encrypted, and the app is deployed with the new values.
Saved values are never shown again. To change one, type a new value. Names use capital letters, digits and underscores, and system names such as PORT, DATA_DIR and PATH are refused. Saving needs the server to have its secret key set; if you see a message about it, ask your administrator.

# Database connection
By default the app keeps a database file on this server. You can instead connect your own online database: choose a provider (Supabase, Neon, PlanetScale, MongoDB Atlas, Upstash, Redis Cloud, Turso, Firebase, Amazon RDS, Cloud SQL or Aiven), paste the address, press Test, and save. It is stored as DATABASE_URL, or REDIS_URL or FIREBASE_SERVICE_ACCOUNT for those engines. Database addresses go through this screen, not the variables box, so they are tested first.

# Backups
Back up now saves a copy of your app's data. Restore replaces the current data with a copy and restarts the app, so make a new backup first if you may want what is there now. Backups need the app to be deployed.

# Good habits
- Never put keys in your project files or in the chat. Use Your keys.
- Keep your management password somewhere safe. It is the key to your app."""

MOBILE = """# Android and Windows versions
In Build app, a web app can become an installable Android app and a Windows program. They open your app's address, so when you update the app online, installed copies show the update. Your administrator must have turned on app building for this to work.

# Choosing permissions
Before you build, tick what the app needs: notifications, camera, location, microphone and photos. On Android the app explains each one the first time it opens and then asks. People can say no, so the app should still work without them. Windows apps do not ask.

# Name, logo and updates
Set the app name and logo in Manage app. Change them, press Update, and build again to get new installers.

# What to test
Open the finished app on a real phone before you share it. Check the first screen, signing in, and what happens when a permission is refused."""

SAFETY = """# Your data
Your chats, files, memories and apps are private to your account. Keys you save for an app are stored encrypted and are never sent to the browser or to the assistant.

# What the administrator can see
For safety, what you ask the assistant and any blocked commands are recorded and summarised for the administrator, who can act on misuse. Your chats and files are not browsable by other users.

# What the assistant will not build
It builds whatever you ask for that is legal. It refuses malware, phishing or look-alike sites, fake records or reviews, scams, weapons and illegal drug sales, sexual content involving minors, and anything that stalks or exposes a private person. It says so in one line and offers a legal alternative where one exists.

# Apps that have accounts
If your app has its own sign-in, store passwords hashed, never in plain text, and keep secrets in Your keys. You are responsible for the data of your own users, so collect only what you need.

# The assistant can be wrong
It tells you what it verified and what it did not. Test important flows yourself, such as payments and sign-in, before you share an app."""

ABOUT = """# About Crossplatai
Crossplatai is an AI app builder for people who want working software without wrestling with set-up. You describe what you need in plain words. An assistant plans it, writes the code, runs it, checks it, hosts it, and gives you an admin to look after it.

# What it does
- Builds web apps with a backend, a database and screens that work on phones, tablets and computers.
- Hosts the app for you, with backups, saved keys and a database you can connect to your own provider.
- Creates an admin for your app's data and users.
- Makes installable Android and Windows versions of the same app.

# What we hold to
- Honest results. The assistant reports what it checked and what it could not, instead of claiming everything works.
- Your data stays yours. Your chats, files and apps are private to your account, and your keys are encrypted.
- Legal use only. It builds what is lawful and refuses what is not.
- Your code is yours. You can download the whole project as a .zip at any time.

# What it is not
It is not a guarantee. The assistant makes mistakes, and an app that takes money or holds personal data deserves your own testing before it goes live.

# Questions
Questions about your account or your apps go to your administrator, who runs this Crossplatai site."""

DEFAULTS: Dict[str, Any] = {
    "brand": {"name": "Crossplatai", "tagline": "AI app builder"},
    "nav": [
        {"label": "Home", "to": "home"},
        {"label": "Product", "children": [{"label": "How it works", "to": "page:how-it-works"}, {"label": "What you can build", "to": "page:what-you-can-build"}]},
        {"label": "Docs", "children": [{"label": "Getting started", "to": "page:getting-started"}, {"label": "Building and managing apps", "to": "page:managing-your-app"},
                                       {"label": "Keys, data and hosting", "to": "page:keys-data-and-hosting"}, {"label": "Android and Windows apps", "to": "page:android-and-windows"},
                                       {"label": "Safety and privacy", "to": "page:safety-and-privacy"}]},
        {"label": "About", "to": "page:about"},
    ],
    "hero": {
        "headline": "Describe an app. Get it built, hosted and ready to manage.",
        "sub": "Crossplatai is an AI assistant that plans, writes and tests your app with you, puts it online, and gives you an admin to run it, for the web, Android and Windows.",
        "button": "Build",
    },
    "footer": {
        "about": "Crossplatai helps you turn an idea into a working app, and keeps the code and the data yours.",
        "columns": [
            {"title": "Product", "links": [{"label": "Build an app", "to": "build"}, {"label": "How it works", "to": "page:how-it-works"}]},
            {"title": "Docs", "links": [{"label": "Getting started", "to": "page:getting-started"}, {"label": "Safety and privacy", "to": "page:safety-and-privacy"}]},
            {"title": "Company", "links": [{"label": "About", "to": "page:about"}]},
        ],
        "copyright": "© {year} Crossplatai. All rights reserved.",
    },
    "pages": [
        {"slug": "how-it-works", "title": "How it works",
         "body": "# Tell it what you want\nOpen the workbench and describe your app in plain words. The assistant asks only what it needs, writes a short plan, then builds.\n\n# It checks its own work\nThe assistant runs the app, looks at the screens, and tells you honestly what it verified and what it could not.\n\n# Then you run it\nDeploy the app, open its admin to manage the content and the users, and build Android and Windows versions from the same project."},
        {"slug": "what-you-can-build", "title": "What you can build",
         "body": "# Anything legal\nShops, booking tools, dashboards, internal tools, marketplaces and more. The assistant writes the backend, the screens and the data model.\n\n# Not allowed\nMalware, phishing or look-alike sites, fake records or reviews, scams, and anything that targets a private person."},
        {"slug": "getting-started", "title": "Getting started", "body": GETTING_STARTED},
        {"slug": "managing-your-app", "title": "Building and managing apps", "body": MANAGING},
        {"slug": "keys-data-and-hosting", "title": "Keys, data and hosting", "body": KEYS},
        {"slug": "android-and-windows", "title": "Android and Windows apps", "body": MOBILE},
        {"slug": "safety-and-privacy", "title": "Safety and privacy", "body": SAFETY},
        {"slug": "about", "title": "About", "body": ABOUT},
    ],
}


class SiteError(Exception):
    def __init__(self, problems: List[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def _text(v: Any, field: str, limit: int, problems: List[str], required: bool = True, multiline: bool = False) -> str:
    if v is None:
        v = ""
    if not isinstance(v, str):
        problems.append(f"{field} must be text.")
        return ""
    v = v.replace("\r\n", "\n").strip() if multiline else " ".join(v.split())
    if required and not v:
        problems.append(f"{field} cannot be empty.")
    if len(v) > limit:
        problems.append(f"{field} is too long (at most {limit} characters).")
        v = v[:limit]
    return v


def _target(v: Any, field: str, slugs: set, problems: List[str]) -> str:
    to = _text(v, field + " link", 400, problems)
    if not to:
        return ""
    if to in ("home", "build"):
        return to
    if to.startswith("page:"):
        if to[5:] not in slugs:
            problems.append(f"{field} points to the page {to[5:]!r}, which does not exist. Add the page first or pick another target.")
        return to
    if URL.match(to):
        return to
    problems.append(f"{field}: the link {to!r} is not allowed. Use Home, Build, one of your pages, or an address starting with https://, http://, mailto: or tel:.")
    return ""


def clean(raw: Any) -> Dict[str, Any]:
    """Validate and normalise a whole site config. Raises SiteError listing every problem."""
    problems: List[str] = []
    if not isinstance(raw, dict):
        raise SiteError(["The site settings must be an object."])
    brand, hero, foot = raw.get("brand") or {}, raw.get("hero") or {}, raw.get("footer") or {}
    out: Dict[str, Any] = {
        "brand": {"name": _text(brand.get("name"), "Brand name", 40, problems), "tagline": _text(brand.get("tagline"), "Brand subtext", 80, problems, required=False)},
        "hero": {"headline": _text(hero.get("headline"), "Headline", 140, problems), "sub": _text(hero.get("sub"), "Headline subtext", 400, problems, required=False),
                 "button": _text(hero.get("button"), "Button text", 24, problems)},
    }
    pages_in = raw.get("pages") or []
    if not isinstance(pages_in, list):
        problems.append("Pages must be a list.")
        pages_in = []
    if len(pages_in) > MAX_PAGES:
        problems.append(f"At most {MAX_PAGES} pages.")
    pages, slugs = [], set()
    for i, p in enumerate(pages_in[:MAX_PAGES]):
        p = p if isinstance(p, dict) else {}
        label = f"Page {i + 1}"
        slug = _text(p.get("slug"), label + " address", 40, problems).lower()
        if slug and (not SLUG.match(slug) or slug in RESERVED_SLUGS):
            problems.append(f"{label}: the address {slug!r} must be lowercase letters, numbers and dashes, and not a name the app already uses.")
        elif slug in slugs:
            problems.append(f"{label}: the address {slug!r} is used twice.")
        slugs.add(slug)
        pages.append({"slug": slug, "title": _text(p.get("title"), label + " title", 80, problems), "body": _text(p.get("body"), label + " text", 8000, problems, required=False, multiline=True)})
    out["pages"] = pages

    def link(item: Any, field: str) -> Dict[str, str]:
        item = item if isinstance(item, dict) else {}
        return {"label": _text(item.get("label"), field + " name", 30, problems), "to": _target(item.get("to"), field, slugs, problems)}

    nav_in = raw.get("nav") or []
    if not isinstance(nav_in, list):
        problems.append("The menu must be a list.")
        nav_in = []
    if len(nav_in) > MAX_NAV:
        problems.append(f"At most {MAX_NAV} menu items.")
    nav = []
    for i, n in enumerate(nav_in[:MAX_NAV]):
        n = n if isinstance(n, dict) else {}
        field = f"Menu item {i + 1}"
        kids = n.get("children")
        if kids:
            if not isinstance(kids, list):
                problems.append(f"{field}: the dropdown must be a list.")
                kids = []
            if len(kids) > MAX_CHILDREN:
                problems.append(f"{field}: at most {MAX_CHILDREN} items in a dropdown.")
            nav.append({"label": _text(n.get("label"), field + " name", 30, problems), "children": [link(c, f"{field}, dropdown item {j + 1}") for j, c in enumerate(kids[:MAX_CHILDREN])]})
        else:
            nav.append(link(n, field))
    out["nav"] = nav

    cols_in = foot.get("columns") or []
    if not isinstance(cols_in, list):
        problems.append("Footer columns must be a list.")
        cols_in = []
    if len(cols_in) > MAX_COLUMNS:
        problems.append(f"At most {MAX_COLUMNS} footer columns.")
    cols = []
    for i, c in enumerate(cols_in[:MAX_COLUMNS]):
        c = c if isinstance(c, dict) else {}
        links = c.get("links") or []
        if not isinstance(links, list):
            problems.append(f"Footer column {i + 1}: links must be a list.")
            links = []
        if len(links) > MAX_LINKS:
            problems.append(f"Footer column {i + 1}: at most {MAX_LINKS} links.")
        cols.append({"title": _text(c.get("title"), f"Footer column {i + 1} title", 30, problems), "links": [link(x, f"Footer column {i + 1}, link {j + 1}") for j, x in enumerate(links[:MAX_LINKS])]})
    out["footer"] = {"about": _text(foot.get("about"), "Footer text", 240, problems, required=False), "columns": cols,
                     "copyright": _text(foot.get("copyright"), "Copyright line", 120, problems, required=False)}
    if problems:
        raise SiteError(problems)
    return out


class SiteStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._cache: Dict[str, Any] = {}

    def get(self) -> Dict[str, Any]:
        """The saved site, or the defaults when nothing is saved or the file is unreadable."""
        with self._lock:
            if self._cache:
                return copy.deepcopy(self._cache)
            try:
                data = clean(json.loads(self.path.read_text("utf-8")))
            except (OSError, ValueError, SiteError):
                data = clean(copy.deepcopy(DEFAULTS))
            self._cache = data
            return copy.deepcopy(data)

    def save(self, raw: Any) -> Dict[str, Any]:
        data = clean(raw)
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix=".site-", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
                os.replace(tmp, self.path)
            finally:
                if os.path.exists(tmp):
                    os.unlink(tmp)
            self._cache = data
            return copy.deepcopy(data)

    def reset(self) -> Dict[str, Any]:
        with self._lock:
            try:
                self.path.unlink()
            except OSError:
                pass
            self._cache = {}
        return self.get()

