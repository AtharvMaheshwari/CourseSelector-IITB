#!/usr/bin/env python3
"""
asc_scraper.py: save IIT Bombay course information from ASC as Excel, CSV and JSON.

A browser window opens and you sign in yourself, on IITB's own page. The script
then clicks through ASC's course menu, the way you would, and saves what it shows:

  running    sections in one semester: slot, timings, venue, instructors, seat
             limit, registration restrictions, division definition
  catalogue  every course on ASC's books: credits, and who taught it in which semester
  prereqs    prerequisite and equivalent-course rules
  details    L-T-P, half-semester flag, description, text references
  grades     grade counts per section for past semesters

Setup, once:
    pip install playwright beautifulsoup4 openpyxl
    (It uses your Chrome or Edge. If you have neither: playwright install chromium)

Examples:
    python asc_scraper.py --dept DS              one small department, a good first run
    python asc_scraper.py                        every department, coming semester
    python asc_scraper.py --dept CS EE --year 2025 --sem 1
    python asc_scraper.py --only running prereqs
    python asc_scraper.py --all-courses          details and grades for courses that
                                                 are not running too (takes hours)

Ctrl+C stops it. Run the same command again and it carries on where it left off.
Later runs read the lists again but keep old grades and unchanged course details.
UPDATING.md explains how to refresh the data and the site.

Good to know:
  * Your password never reaches this script, and it does not save cookies.
  * ASC refuses and logs pages that are opened by address ("Attempt Logged! Invalid
    Access."). So the script only uses ASC's own links and buttons, and stops at
    once if ASC refuses a page.
  * It opens course pages only, never registration, fees or personal details.
  * ASC's home page says its data belongs to IIT Bombay and cannot be republished
    without written permission from the Director. Keep the files for your own use.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

try:
    from bs4 import BeautifulSoup
    from bs4.element import NavigableString
    from playwright.sync_api import Error as BrowserError
    from playwright.sync_api import sync_playwright
except ImportError as missing:
    sys.exit(f"Missing package: {missing.name}\n"
             "Run: pip install playwright beautifulsoup4 openpyxl")

HOME = "https://asc.iitb.ac.in/"
STAGES = ("running", "catalogue", "prereqs", "details", "grades")
SEMESTERS = {1: "Autumn", 2: "Spring", 3: "Summer", 4: "Winter"}
LOAD_MS = 60_000            # how long one page may take
CLICK_MARGIN = 0.2          # clicks reach ASC with a varying lag; keeps gaps above the delay
SIGN_IN_MINUTES = 15
# Lists are read again when the saved copy is older than this many hours. Course details
# and grades are kept for good: see details_current() and grades_final().
KEEP_HOURS = {"running": 12, "catalogue": 7 * 24, "prereqs": 7 * 24}
RECHECK_GRADES_DAYS = 7     # how often to look again at grades that may still change
NOTICE = ("Source: asc.iitb.ac.in. ASC's home page states that this information is owned by "
          "IIT Bombay and cannot be republished without written permission from the "
          "Director, IIT Bombay.")

REFUSED = re.compile(r"attempt logged|invalid access", re.I)
SERVER_ERROR = re.compile(r"HTTP Status [45]\d\d|too many requests|service unavailable", re.I)


class SessionLost(Exception):
    """ASC refused a page or went back to the sign-in page."""


class LoadFailed(Exception):
    """A page did not load. Worth another try."""


class PageChanged(Exception):
    """A page loaded but does not hold the table this script knows."""


class Stop(Exception):
    """End the run, with a message for the user."""


def say(text=""):
    print(text, flush=True)


def alert(text):
    """A Windows popup, when running under WSL. Does not hold up the script."""
    shell = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
    if not os.path.exists(shell):
        return
    try:
        subprocess.Popen(
            [shell, "-NoProfile", "-NonInteractive", "-Command",
             '(New-Object -ComObject WScript.Shell).Popup($env:ASC_ALERT, 840, "ASC scraper", 48 + 4096)'],
            env={**os.environ, "ASC_ALERT": text, "WSLENV": "ASC_ALERT:" + os.environ.get("WSLENV", "")},
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


# ---------------------------------------------------------------- reading pages

def soup(html):
    return BeautifulSoup(html, "html.parser")


def clean(text):
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f\xa0\u200b\ufeff]", " ", text)).strip()


def lines(node):
    """The text of a cell, split where the page starts a new line."""
    out = []

    def walk(parent):
        for child in parent.children:
            if isinstance(child, NavigableString):
                if type(child) is NavigableString:      # skips comments and scripts
                    out.append(str(child).replace("\x0b", "\ue000"))
            elif child.name in ("br", "hr"):
                out.append("\ue000")
            elif child.name in ("p", "div", "li", "ul", "ol", "table", "tr"):
                out.append("\ue000")
                walk(child)
                out.append("\ue000")
            else:
                walk(child)

    walk(node)
    return [t for t in map(clean, "".join(out).split("\ue000")) if t]


def text_of(cell):
    return clean(cell.get_text(" "))


def label(cell):
    return re.sub(r"[^a-z0-9]+", " ", text_of(cell).lower()).strip()


def cells(row):
    return row.find_all(["td", "th"], recursive=False)


def own_rows(table):
    """Rows of this table only. ASC puts pop-up tables inside table cells."""
    return [tr for tr in table.find_all("tr") if tr.find_parent("table") is table]


def find_table(root, *wanted):
    """The first table whose header has all the wanted labels, as (labels, data rows)."""
    for table in root.find_all("table"):
        rows = own_rows(table)
        for i, tr in enumerate(rows[:5]):
            labels = [label(c) for c in cells(tr)]
            if all(any(have.startswith(want) for have in labels) for want in wanted):
                return labels, rows[i + 1:]
    return None


def column(labels, name):
    if name in labels:
        return labels.index(name)
    return next((i for i, have in enumerate(labels) if have.startswith(name)), None)


def norm_code(text):
    """'DS203', 'ds 203' and 'DS 203' all become 'DS 203'."""
    m = re.match(r"^([A-Z]{2,4})\s*-?\s*(\d{2,4}\w{0,3})$", clean(text).upper())
    return f"{m[1]} {m[2]}" if m else ""


def number(text, kind=float):
    try:
        return kind(clean(text).replace(",", ""))
    except ValueError:
        return None


def split_codes(text):
    return [c.strip().upper() for c in text.split(",") if c.strip()]


def parse_departments(html):
    """The department list on the Running Courses page."""
    found = find_table(soup(html), "course prefix", "name")
    if not found:
        raise PageChanged("the department list is missing")
    out = []
    for tr in found[1]:
        c = cells(tr)
        if len(c) >= 2 and c[0].find("a"):
            link = text_of(c[0])
            out.append({"codes": split_codes(link), "link": link, "name": text_of(c[1]),
                        "count": number(text_of(c[2]), int) if len(c) > 2 else None})
    return out


MEETING = re.compile(r"^(Mon|Tue|Wed|Thu|Fri|Sat|Sun)\w*-([^-]*)-(\d{1,2}:\d{2})(?::\d{2})?-"
                     r"(\d{1,2}:\d{2})(?::\d{2})?-?\s*(.*)$", re.I)
DURATION = re.compile(r"^(full|first|second|half|1st|2nd)[\s-]*(half|sem)\w*([\s-]*sem\w*)?$", re.I)
POPUP_TITLE = re.compile(r"^(section detail|restrictions) for course\b", re.I)


def parse_instructors(cell):
    out = []
    for line in lines(cell):
        m = re.match(r"^([A-Z]{1,2})\s*-[\s-]*(.+)$", line)
        out.append({"role": m[1], "name": m[2]} if m else {"role": "", "name": line})
    return out


def parse_restrictions(cell):
    found = find_table(cell, "batch year", "allowed")
    if not found:
        return []
    keys = [k.replace(" ", "_") for k in found[0]]
    out = []
    for tr in found[1]:
        values = [text_of(c) for c in cells(tr)]
        if len(values) == len(keys):
            out.append({k: v for k, v in zip(keys, values) if k != "course_code"})
    return out


def parse_popup(cell):
    """Text inside a 'View' box, without its title and close button."""
    out = []
    for tr in cell.find_all("tr"):
        if tr.find("table"):
            continue
        text = " | ".join(t for t in map(text_of, cells(tr)) if t)
        if text and text.lower() != "close" and not POPUP_TITLE.match(text):
            out.append(text)
    return "; ".join(out)


RUNNING_COLUMNS = {
    "code": "course code", "name": "course name", "listed_as": "type",
    "course_type": "course type", "category": "course content category",
    "instructors": "instructor", "venue": "venue", "slot": "slot", "division": "division",
    "seat_limit": "registration limit", "restrictions": "restrictions",
    "division_definition": "division definition",
}


def parse_running(html):
    """One dict per row of a department's running-courses table."""
    found = find_table(soup(html), "course code", "course name", "slot")
    if not found:
        raise PageChanged("the running-courses table is missing")
    labels, rows = found
    at = {field: column(labels, name) for field, name in RUNNING_COLUMNS.items()}
    known = set(at.values()) | {column(labels, "sr no")}
    out = []
    for tr in rows:
        c = cells(tr)

        def cell(field):
            i = at[field]
            return c[i] if i is not None and i < len(c) else None

        code_cell = cell("code")
        if code_cell is None:
            continue
        code = norm_code(text_of(code_cell))
        if not code and code_cell.find("a"):
            code = text_of(code_cell).upper()           # an unusual code, kept as ASC shows it
        if not code:
            continue
        row = {"code": code}
        for field in ("name", "listed_as", "course_type", "category", "division"):
            row[field] = text_of(cell(field)) if cell(field) is not None else ""
        row["category"] = row["category"].rstrip(".")
        row["instructors"] = parse_instructors(cell("instructors")) if cell("instructors") else []

        venue = lines(cell("venue")) if cell("venue") else []
        row["duration"] = " ".join(v for v in venue if DURATION.match(v))
        row["venue"] = ", ".join(v for v in venue if not DURATION.match(v))

        slot_lines = lines(cell("slot")) if cell("slot") else []
        row["slot"] = ", ".join(s for s in slot_lines if not MEETING.match(s))
        row["meetings"] = [
            {"day": m[1].title(), "slot": m[2], "start": m[3], "end": m[4], "venue": m[5]}
            for m in map(MEETING.match, slot_lines) if m]

        row["seat_limit"] = number(text_of(cell("seat_limit")), int) if cell("seat_limit") else None
        row["restrictions"] = parse_restrictions(cell("restrictions")) if cell("restrictions") else []
        row["division_definition"] = (parse_popup(cell("division_definition"))
                                      if cell("division_definition") else "")
        # Any column ASC adds later is kept under its own heading.
        for i, name in enumerate(labels):
            if i not in known and name and i < len(c):
                row[name.replace(" ", "_")] = text_of(c[i])
        out.append(row)
    return out


OFFERING = re.compile(r"(?<!\d)(\d{4})-(\d{1,2})-(?!\d)")


def parse_offerings(text):
    """'2024-1-A B,C D, 2025-2-E F,' becomes a list of semesters with instructors."""
    parts = OFFERING.split(text)
    return [{"year": int(parts[i]), "semester": int(parts[i + 1]),
             "instructors": [n for n in map(clean, parts[i + 2].split(",")) if n]}
            for i in range(1, len(parts), 3)]


def parse_catalogue(html):
    """A department's list under Course Syllabus."""
    found = find_table(soup(html), "code", "name", "credit", "last offered")
    if not found:
        raise PageChanged("the course list is missing")
    labels, rows = found
    at = [column(labels, n) for n in ("code", "name", "credit", "last offered", "content last modified")]
    out = []
    for tr in rows:
        c = cells(tr)
        value = [text_of(c[i]) if i is not None and i < len(c) else "" for i in at]
        code = norm_code(value[0]) or (value[0].upper() if c and c[0].find("a") else "")
        if code:
            out.append({"code": code, "name": value[1], "credits": number(value[2]),
                        "offerings": parse_offerings(value[3]), "content_modified_on": value[4]})
    return out


DETAIL_KEYS = {"course name": "name", "total credits": "credits", "selfstudy": "self_study",
               "text reference": "references"}


def parse_details(html):
    """The Fields / Content table behind a course code."""
    found = find_table(soup(html), "fields", "content")
    if not found:
        raise PageChanged("the course details table is missing")
    out = {}
    for tr in found[1]:
        c = cells(tr)
        if len(c) >= 2 and label(c[0]):
            key = DETAIL_KEYS.get(label(c[0]), label(c[0]).replace(" ", "_"))
            out[key] = "\n".join(lines(c[1]))
    if not out.get("name") and not out.get("credits"):
        raise PageChanged("the course details are empty")
    for key in ("credits", "lecture", "tutorial", "practical", "self_study"):
        if key in out:
            out[key] = number(out[key])
    if "half_semester" in out:
        out["half_semester"] = {"Y": True, "N": False}.get(out["half_semester"].upper()[:1])
    return out


def parse_prereqs(html):
    found = find_table(soup(html), "course code", "type", "courses", "instructor consent")
    if not found:
        raise PageChanged("the prerequisite table is missing")
    labels, rows = found
    fields = {"code": "course code", "name": "course name", "credits": "course credit",
              "rule": "type", "courses": "courses", "departments": "applicable for department",
              "programs": "applicable for program", "instructor_consent": "instructor consent",
              "remark": "remark", "qualifying_discipline": "qualifying discipline"}
    at = {field: column(labels, name) for field, name in fields.items()}
    out = []
    for tr in rows:
        c = cells(tr)
        row = {f: text_of(c[i]) if i is not None and i < len(c) else "" for f, i in at.items()}
        row["code"] = norm_code(row["code"]) or row["code"].upper()
        if not row["code"]:
            continue
        i = at["programs"]
        row["programs"] = ([re.sub(r"^-\s*", "", p) for p in lines(c[i])]
                           if i is not None and i < len(c) else [])
        row["credits"] = number(row["credits"])
        if row["rule"].lower().startswith("prereq"):    # ASC spells it "prerequiste"
            row["rule"] = "prerequisite"
        out.append(row)
    return out


GRADE_HEAD = re.compile(r"^Total Grades Given(?:\s+for)?(?:\s+section)?\s*(.*?)\s*are$", re.I)


def parse_grades(html):
    page = soup(html)
    text = clean(page.get_text(" "))
    term = re.search(r"Academic Year\s*(\d{4})\s*&\s*Semester\s*(\w+)", text)
    if not term:
        raise PageChanged("the grading statistics are missing")
    code, sections = "", []
    for tr in page.find_all("tr"):
        c = [] if tr.find("table") else [text_of(x) for x in cells(tr)]
        if len(c) < 2:
            continue
        head = GRADE_HEAD.match(c[0])
        if c[0].lower() == "course code":
            code = norm_code(c[1]) or c[1].upper()
        elif head:
            sections.append({"section": head[1] or "ALL", "total": number(c[1], int), "counts": {}})
        elif sections and re.fullmatch(r"[A-Z]{1,3}", c[0]) and c[1].isdigit():
            sections[-1]["counts"][c[0]] = int(c[1])
    status = "graded" if sections else "not offered" if "NOT offered" in text else "no grades"
    return {"code": code, "year": int(term[1]), "semester": term[2],
            "status": status, "sections": sections}


# ---------------------------------------------------------------- driving the browser

class Asc:
    """A visible browser that moves around ASC by its own menu, links and buttons."""

    def __init__(self, playwright, delay):
        self.delay = delay
        self.opened = 0
        self.last_page = 0.0                            # when the latest page was asked for
        self.started = time.monotonic()
        self.browser = self._launch(playwright)
        self.context = self.browser.new_context(no_viewport=True)
        self.page = self.context.new_page()

    @staticmethod
    def _launch(playwright):
        for channel, sandbox in (("chrome", True), ("msedge", True), (None, True), (None, False)):
            try:
                return playwright.chromium.launch(channel=channel, headless=False,
                                                  chromium_sandbox=sandbox)
            except BrowserError:
                continue
        raise Stop("Could not open a browser. Install Google Chrome, or run:\n"
                   "    playwright install chromium")

    def is_open(self):
        return self.browser.is_connected() and not self.page.is_closed()

    def seconds_per_page(self):
        if self.opened < 10:
            return self.delay + 1
        return (time.monotonic() - self.started) / self.opened

    # -- signing in

    def sign_in(self):
        """Open ASC and wait until its menu shows that somebody is signed in."""
        for tab in self.context.pages:
            if tab != self.page:
                tab.close()
        self.last_page = time.monotonic()
        try:
            self.page.goto(HOME, wait_until="domcontentloaded", timeout=LOAD_MS)
        except BrowserError:
            raise Stop("Could not open ASC. Check your internet connection and try again.")
        asked = False
        deadline = time.monotonic() + SIGN_IN_MINUTES * 60
        while time.monotonic() < deadline:
            if not self.is_open():
                raise Stop("The browser window was closed.")
            if self._menu():
                if asked:
                    say("Signed in.\n")
                self.opened, self.started = 0, time.monotonic()
                return
            if not asked and time.monotonic() > deadline - SIGN_IN_MINUTES * 60 + 3:
                say("Sign in to ASC in the browser window that opened. "
                    "The script starts by itself once you are in.")
                asked = True
            self.page.wait_for_timeout(1000)
        raise Stop(f"Nobody signed in within {SIGN_IN_MINUTES} minutes.")

    def wait_for_sign_out(self, minutes=30):
        """Leave the window open so the user can sign out of ASC."""
        say(f"\nDone with ASC. Sign out in the browser window, or close it. "
            f"It closes by itself in {minutes} minutes.")
        gone, deadline = 0, time.monotonic() + minutes * 60
        try:
            while gone < 3 and self.is_open() and time.monotonic() < deadline:
                gone = 0 if self._menu() else gone + 1
                self.page.wait_for_timeout(1000)
        except (BrowserError, KeyboardInterrupt):
            pass                                        # the window was closed

    def _menu(self):
        """The frame with ASC's menu, if somebody is signed in."""
        for page in self.context.pages:
            for frame in page.frames:
                if urlparse(frame.url).hostname != urlparse(HOME).hostname:
                    continue
                try:
                    if self._link(frame, "Sign out").count() and self._link(frame, "Academic").count():
                        self.page = page
                        return frame
                except BrowserError:
                    continue                            # the frame was still loading
        return None

    @staticmethod
    def _link(frame, text):
        return frame.locator("a[href]").filter(
            has_text=re.compile(rf"^\s*{re.escape(text)}\s*$", re.I)).first

    # -- moving around

    def open_menu(self, name):
        """Click an entry of ASC's course menu. Returns the frame that shows the page."""
        menu = self._menu()
        if not menu:
            raise SessionLost("The ASC menu is gone.")
        link = self._link(menu, name)
        for branch, child in (("Academic", "All About Courses"), ("All About Courses", name)):
            if link.count():
                break
            if not self._link(menu, child).count():     # this branch of the menu is folded
                self._link(menu, branch).evaluate("a => a.click()")
                self._link(menu, child).wait_for(state="attached", timeout=10_000)
        main = self.page.main_frame
        self._pause()
        with self.page.expect_event("framenavigated", timeout=LOAD_MS,
                                    predicate=lambda f: f != menu and f.parent_frame == main) as event:
            link.evaluate("a => a.click()")
        return self._ready(event.value)

    def open_tab(self, link):
        """Follow one of ASC's links in a new tab, so the list it is on stays open."""
        self._pause()
        with self.context.expect_page(timeout=LOAD_MS) as event:
            link.evaluate("a => { a.target = '_blank'; a.click(); }")
        tab = event.value
        try:
            self._ready(tab.main_frame)
        except Exception:
            tab.close()
            raise
        return tab

    def act(self, frame, element):
        """Click something that loads the next page in the same frame."""
        self._pause()
        with self.page.expect_event("framenavigated", timeout=LOAD_MS,
                                    predicate=lambda f: f == frame):
            element.evaluate("e => e.click()")
        return self._ready(frame)

    def _pause(self):
        """Keep page requests at least the delay apart, counted from start to start."""
        self.opened += 1
        while (left := self.last_page + self.delay + CLICK_MARGIN - time.monotonic()) > 0:
            self.page.wait_for_timeout(left * 1000)
        self.last_page = time.monotonic()

    @staticmethod
    def _ready(frame):
        frame.wait_for_load_state("load", timeout=LOAD_MS)
        address = urlparse(frame.url)
        if address.scheme not in ("http", "https"):
            raise LoadFailed("the page did not load")
        start = clean(frame.evaluate("() => document.body ? document.body.textContent.trim().slice(0, 400) : ''"))
        if REFUSED.search(start):
            raise Stop(f"Stopped, because ASC refused a page and answered: {start[:80]}")
        if address.hostname != urlparse(HOME).hostname:
            raise SessionLost("ASC went back to the sign-in page.")
        if SERVER_ERROR.search(start):
            raise LoadFailed(start[:80])
        return frame

    # -- bits of ASC pages that need a click before they show everything

    def show_all_rows(self, frame):
        """Switch a paged table to 'All' and wait for its rows."""
        info = frame.locator(".dataTables_info, .dt-info").first
        try:
            info.wait_for(state="attached", timeout=10_000)
        except BrowserError:
            return                                      # a plain table: all rows are there
        chooser = frame.locator(".dataTables_length select, .dt-length select").first
        if chooser.count():
            chosen = chooser.evaluate("s => s.selectedIndex < 0 ? '' : s.options[s.selectedIndex].text")
            options = [clean(t) for t in chooser.locator("option").all_text_contents()]
            if clean(chosen) != "All" and "All" in options:
                chooser.select_option(index=options.index("All"))
        for _ in range(120):
            m = re.search(r"([\d,]+)\s+to\s+([\d,]+)\s+of\s+([\d,]+)", info.text_content() or "")
            if not m or m[2] == m[3]:
                return
            self.page.wait_for_timeout(500)
        raise PageChanged("the table would not show all its rows")

    def open_view_boxes(self, tab):
        """Fill any 'View' box that ASC only loads when it is clicked."""
        empty = tab.evaluate("""() => {
            const links = [...document.querySelectorAll('a[href^="javascript:show"]')];
            const noise = /View|close|(Restrictions|Section Detail) for Course\\s+[A-Z]+\\s*\\d+\\w*/g;
            return links.map((a, i) => {
                const cell = a.closest('td');
                return cell && !cell.textContent.replace(noise, '').trim() ? i : -1;
            }).filter(i => i >= 0);
        }""")
        for i in empty:
            link = tab.locator('a[href^="javascript:show"]').nth(i)
            self._pause()
            link.evaluate("a => a.click()")
            try:
                link.locator("xpath=ancestor::td[1]//table").first.wait_for(state="attached", timeout=5_000)
            except BrowserError:
                pass                                    # nothing behind this one


# ---------------------------------------------------------------- saved pages

class Store:
    """What was read from each page. Holds course data only: no HTML, no cookies."""

    def __init__(self, folder, refresh=False):
        self.folder = Path(folder) / "cache"
        self.not_before = time.time() if refresh else 0

    def _path(self, kind, name):
        return self.folder / kind / (re.sub(r"\W+", "_", name).strip("_") + ".json")

    def save(self, kind, name, data):
        path = self._path(kind, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        part.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        part.replace(path)

    def saved_at(self, kind, name):
        path = self._path(kind, name)
        return path.stat().st_mtime if path.exists() else 0

    def load(self, kind, name):
        path = self._path(kind, name)
        if not path.exists():
            return None
        saved = path.stat().st_mtime
        if saved < self.not_before or time.time() - saved > KEEP_HOURS.get(kind, float("inf")) * 3600:
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def all(self, kind):
        return [json.loads(p.read_text(encoding="utf-8"))
                for p in sorted((self.folder / kind).glob("*.json"))]


def details_current(saved, modified_on):
    """Whether saved course details are still what ASC has, going by the catalogue's date."""
    return bool(saved) and not (modified_on and modified_on > (saved.get("last_update") or "")[:10])


def grades_final(year, sem, saved_at):
    """Whether grades were read long enough after the semester (3 months) to be final."""
    end = {1: dt.date(year, 12, 15), 2: dt.date(year + 1, 5, 15)}.get(sem, dt.date(year + 1, 7, 31))
    return dt.date.fromtimestamp(saved_at) > end + dt.timedelta(days=90)


# ---------------------------------------------------------------- collecting

def pick_departments(depts, prefixes):
    """The departments to read. Skips lists that a bigger list already covers."""
    if not prefixes:
        return [d for d in depts if not any(set(d["codes"]) < set(o["codes"]) for o in depts)]
    picked = []
    for prefix in prefixes:
        having = sorted((d for d in depts if prefix in d["codes"]), key=lambda d: len(d["codes"]))
        if having and having[0] not in picked:
            picked.append(having[0])
    return picked


def duration(pages, seconds):
    minutes = pages * seconds / 60
    if minutes < 1:
        return "under a minute"
    return f"about {minutes:.0f} min" if minutes < 90 else f"about {minutes / 60:.1f} hours"


class Scraper:
    def __init__(self, asc, store, args):
        self.asc, self.store, self.args = asc, store, args
        self.term = f"{args.year}-{args.sem}"
        self.failed = []
        self.failures_in_a_row = 0

    def attempt(self, what, work, reset=lambda: None):
        """Do one piece of work. Signs in again or retries when that can help."""
        refused = missed = 0
        while True:
            try:
                result = work()
                self.failures_in_a_row = 0
                return result
            except SessionLost as problem:
                reset()
                refused += 1
                if refused > 1:
                    raise Stop(f"Stopped, because ASC refused the same page twice ({what}).\n{problem}")
                say(f"\n{problem} Your session has probably timed out.")
                alert("ASC signed you out. Sign in again in the scraper's browser window "
                      f"within {SIGN_IN_MINUTES} minutes.")
                self.asc.sign_in()
            except PageChanged as problem:
                reset()
                return self._give_up(what, problem)
            except (BrowserError, LoadFailed) as problem:
                reset()
                if not self.asc.is_open():
                    raise Stop("The browser window was closed.")
                missed += 1
                if missed > 2:
                    return self._give_up(what, str(problem).splitlines()[0])
                time.sleep(5 * missed)

    def _give_up(self, what, problem):
        self.failed.append(f"{what}: {problem}")
        self.failures_in_a_row += 1
        if self.failures_in_a_row >= 5:
            raise Stop("Stopped after 5 pages in a row went wrong. ASC may be down or may have "
                       "changed.\nLast problem: " + self.failed[-1])
        return None

    # -- running courses

    def _running_page(self):
        """Running Courses, set to the chosen semester."""
        year, sem = self.args.year, self.args.sem
        heading = re.compile(rf"year\s*{year}-{year + 1}\s*and\s*semester\s*{sem}(?!\d)", re.I)
        frame = self.asc.open_menu("Running Courses")
        if heading.search(frame.locator("body").text_content()):
            return frame
        chosen = 0
        for chooser in frame.locator("select").all():
            options = [clean(t) for t in chooser.locator("option").all_text_contents()]
            for i, option in enumerate(options):
                if option == f"{year}-{year + 1}" or re.match(rf"{sem}\s*-", option):
                    chooser.select_option(index=i)
                    chosen += 1
                    break
        if chosen < 2:
            raise Stop(f"ASC does not list {SEMESTERS[sem]} {year}-{(year + 1) % 100:02d}.")
        frame = self.asc.act(frame, frame.get_by_role("button", name="GO", exact=True))
        if not heading.search(frame.locator("body").text_content()):
            raise PageChanged("ASC did not switch to the chosen semester")
        return frame

    def running(self):
        frame = self.attempt("list of departments", self._running_page)
        if not frame:
            return
        depts = parse_departments(frame.content())
        if self.args.dept:
            known = {c for d in depts for c in d["codes"]}
            unknown = [p for p in self.args.dept if p not in known]
            if unknown:
                say(f"Not running this semester: {', '.join(unknown)}. "
                    f"ASC lists: {' '.join(sorted(known))}")
        state = {"frame": frame}

        for dept in pick_departments(depts, self.args.dept):
            name = f"{self.term} {dept['link']}"
            record = self.store.load("running", name)
            if not record:
                def work():
                    state["frame"] = state["frame"] or self._running_page()
                    tab = self._open_department(state["frame"], dept)
                    try:
                        self.asc.show_all_rows(tab.main_frame)
                        self.asc.open_view_boxes(tab)
                        return parse_running(tab.content())
                    finally:
                        tab.close()

                rows = self.attempt(f"running courses, {dept['link']}", work,
                                    lambda: state.update(frame=None))
                if rows is None:
                    continue
                record = {"year": self.args.year, "semester": self.args.sem, "dept": dept, "rows": rows}
                self.store.save("running", name, record)
            courses = {r["code"] for r in record["rows"]}
            say(f"  {dept['link']:<24} {len(courses):>4} courses, {len(record['rows']):>4} sections  "
                f"{dept['name']}")
            if dept["count"] and len(courses) < dept["count"]:
                self.failed.append(f"running courses, {dept['link']}: ASC counts {dept['count']} "
                                   f"courses but its table shows {len(courses)}")

    def _open_department(self, frame, dept):
        return self.asc.open_tab(frame.get_by_role("link", name=dept["link"], exact=True).first)

    # -- catalogue

    def _syllabus_departments(self, frame):
        """Entries such as 'Computer Science and Engineering (CS,CSS,)'."""
        out = []
        for text in frame.locator("td").all_text_contents():
            m = re.match(r"^(.*?)\s*\(([A-Z][A-Z, ]*)\)$", clean(text))
            if m:
                out.append({"codes": split_codes(m[2]), "link": f"({m[2]})", "name": m[1]})
        if not out:
            raise PageChanged("the Course Syllabus page lists no departments")
        return out

    def _open_syllabus(self, dept):
        frame = self.asc.open_menu("Course Syllabus")
        entry = frame.get_by_text(f"{dept['name']} {dept['link']}").last
        return self.asc.act(frame, entry)

    def catalogue(self):
        depts = self.attempt("list of departments",
                             lambda: self._syllabus_departments(self.asc.open_menu("Course Syllabus")))
        for dept in pick_departments(depts or [], self.args.dept):
            record = self.store.load("catalogue", dept["link"])
            if not record:
                courses = self.attempt(f"catalogue, {dept['link']}",
                                       lambda: parse_catalogue(self._open_syllabus(dept).content()))
                if courses is None:
                    continue
                record = {"dept": dept, "courses": courses}
                self.store.save("catalogue", dept["link"], record)
            say(f"  {','.join(dept['codes']):<24} {len(record['courses']):>4} courses  {dept['name']}")

    # -- prerequisites

    def prereqs(self):
        rules = self.store.load("prereqs", "all")
        if rules is None:
            def work():
                frame = self.asc.open_menu("Course Prerequisites")
                self.asc.show_all_rows(frame)
                return parse_prereqs(frame.content())

            rules = self.attempt("prerequisites", work)
            if rules is None:
                return
            self.store.save("prereqs", "all", rules)
        say(f"  {len(rules)} rules")

    # -- course details

    def details(self):
        lists = [("running", r) for r in in_scope(self.store.all("running"), self.args, self.term)]
        if self.args.all_courses:
            lists += [("catalogue", r) for r in in_scope(self.store.all("catalogue"), self.args)]
        todo = {c["code"] for _, r in lists for c in r.get("rows", r.get("courses", []))}
        total = len(todo)
        modified = {c["code"]: c["content_modified_on"] for r in self.store.all("catalogue") for c in r["courses"]}
        todo = {code for code in todo
                if not details_current(self.store.load("details", code), modified.get(code))}
        say(f"  {len(todo)} of {total} course pages to open, "
            f"{duration(len(todo), self.asc.seconds_per_page())}")
        done, lists_page = 0, {"frame": None}

        for kind, record in lists:
            dept = record["dept"]
            mine = sorted(todo & {c["code"] for c in record.get("rows", record.get("courses", []))})
            state = {"tab": None, "source": None}

            def close():
                if state["tab"] and not state["tab"].is_closed():
                    state["tab"].close()
                state.update(tab=None, source=None)

            def reset():
                close()
                lists_page["frame"] = None

            for code in mine:
                def work():
                    if not state["source"]:
                        if kind == "running":
                            lists_page["frame"] = lists_page["frame"] or self._running_page()
                            state["tab"] = self._open_department(lists_page["frame"], dept)
                            state["source"] = state["tab"].main_frame
                        else:
                            lists_page["frame"] = None
                            state["source"] = self._open_syllabus(dept)
                    self._one_detail(state["source"], code)
                    return True

                self.attempt(f"details of {code}", work, reset)
                todo.discard(code)
                done += 1
                if done % 25 == 0:
                    say(f"  {done} done, {len(todo)} to go, "
                        f"{duration(len(todo), self.asc.seconds_per_page())}")
            close()

    def _one_detail(self, source, code):
        pattern = re.compile(rf"^\s*{re.escape(code).replace(chr(92) + ' ', ' ?')}\s*$", re.I)
        link = source.locator('a[href*="crsedetail"]').filter(has_text=pattern).first
        if not link.count():
            raise PageChanged("its link is not in the list any more")
        tab = self.asc.open_tab(link)
        try:
            self.store.save("details", code, {"code": code, **parse_details(tab.content())})
        finally:
            tab.close()

    # -- grading statistics

    def _past_semesters(self):
        """The semesters before the chosen one, newest first."""
        out, year, sem = [], self.args.year, min(self.args.sem, 3)
        while len(out) < self.args.grade_sems:
            year, sem = (year, sem - 1) if sem > 1 else (year - 1, 2)
            out.append((year, sem))
        # Summer terms come along with the spring before them.
        now = (self.args.year, self.args.sem)
        return out + [(y, 3) for y, s in out if s == 2 and (y, 3) < now]

    def _have_grades(self, code, year, sem):
        name = f"{code} {year}-{sem}"
        if not self.store.load("grades", name):
            return False
        saved = self.store.saved_at("grades", name)
        return grades_final(year, sem, saved) or time.time() - saved < RECHECK_GRADES_DAYS * 86400

    def grades(self):
        past = set(self._past_semesters())
        running = {r["code"] for rec in in_scope(self.store.all("running"), self.args, self.term)
                   for r in rec["rows"]}
        jobs = []
        for record in in_scope(self.store.all("catalogue"), self.args):
            for course in record["courses"]:
                if self.args.all_courses or course["code"] in running:
                    jobs += [(course["code"], o["year"], o["semester"]) for o in course["offerings"]
                             if (o["year"], o["semester"]) in past]
        jobs = sorted(set(jobs), key=lambda j: (-j[1], -j[2], j[0]))
        total = len(jobs)
        jobs = [j for j in jobs if not self._have_grades(*j)]
        # Each lookup is two steps: submit the form, then ASC's Back button.
        say(f"  {len(jobs)} of {total} lookups to do, "
            f"{duration(2 * len(jobs), self.asc.seconds_per_page())}")
        state = {"form": None}

        for n, (code, year, sem) in enumerate(jobs, 1):
            def work():
                form = state["form"] or self.asc.open_menu("Grading Statistics")
                state["form"] = None
                choosers = form.locator("select")
                years = [clean(t) for t in choosers.nth(0).locator("option").all_text_contents()]
                sems = [clean(t) for t in choosers.nth(1).locator("option").all_text_contents()]
                if str(year) not in years or str(sem) not in sems:
                    state["form"] = form
                    return {"code": code, "year": year, "semester": str(sem),
                            "status": "not on ASC's form", "sections": []}
                choosers.nth(0).select_option(label=str(year))
                choosers.nth(1).select_option(label=str(sem))
                form.locator("input[type=text], input:not([type])").first.fill(code.replace(" ", ""))
                result = self.asc.act(form, form.get_by_role("button", name="SUBMIT", exact=True))
                found = parse_grades(result.content())
                if (found["code"], found["year"], found["semester"]) != (code, year, str(sem)):
                    raise PageChanged(f"ASC answered for {found['code']} {found['year']}-{found['semester']}")
                state["form"] = self.asc.act(result, result.get_by_role("button", name="Back", exact=True))
                return found

            found = self.attempt(f"grades of {code}, {year}-{sem}", work, lambda: state.update(form=None))
            if found:
                self.store.save("grades", f"{code} {year}-{sem}", found)
            if n % 25 == 0:
                say(f"  {n} done, {len(jobs) - n} to go, "
                    f"{duration(2 * (len(jobs) - n), self.asc.seconds_per_page())}")


# ---------------------------------------------------------------- writing the files

def in_scope(records, args, term=None):
    """The saved department lists that belong to this command."""
    if term:
        records = [r for r in records if f"{r['year']}-{r['semester']}" == term]
    picked = pick_departments([r["dept"] for r in records], args.dept)
    return [r for r in records if r["dept"] in picked]


GRADE_ORDER = ["AP", "AA", "AB", "BB", "BC", "CC", "CD", "DD", "FR", "FF", "DX", "PP", "NP", "II", "W", "AU"]


def names(people):
    return "; ".join(p["name"] if isinstance(p, dict) else p for p in people)


def export(store, args, out):
    """Turn everything saved so far for this command into JSON, CSV and Excel."""
    term = f"{args.year}-{args.sem}"
    courses = {}

    def course(code, name=""):
        entry = courses.setdefault(code, {"code": code, "name": "", "department": "", "details": None,
                                          "offerings": [], "running": [], "rules": [], "grades": []})
        entry["name"] = entry["name"] or name
        return entry

    sheets = {k: [] for k in ("running", "restrictions", "catalogue", "offerings",
                              "details", "prerequisites", "grades")}

    for record in in_scope(store.all("running"), args, term):
        for r in record["rows"]:
            entry = course(r["code"], r["name"])
            entry["department"] = entry["department"] or record["dept"]["name"]
            entry["running"].append({"year": args.year, "semester": args.sem,
                                     **{k: v for k, v in r.items() if k not in ("code", "name")}})
            flat = {k: v for k, v in r.items() if k not in ("instructors", "meetings", "restrictions")}
            sheets["running"].append({
                "code": flat.pop("code"), "name": flat.pop("name"),
                "department": record["dept"]["name"], "year": args.year, "semester": args.sem,
                "division": flat.pop("division"), "slot": flat.pop("slot"),
                "timings": "; ".join(f"{m['day']} {m['start']}-{m['end']} ({m['slot']})"
                                     for m in r["meetings"]),
                "venue": flat.pop("venue"), "instructors": names(r["instructors"]),
                "seat_limit": flat.pop("seat_limit"), "restricted": "yes" if r["restrictions"] else "", **flat})
            sheets["restrictions"] += [{"code": r["code"], "name": r["name"], "division": r["division"], **x}
                                       for x in r["restrictions"]]

    for record in in_scope(store.all("catalogue"), args):
        for c in record["courses"]:
            entry = course(c["code"], c["name"])
            entry["department"] = entry["department"] or record["dept"]["name"]
            entry["offerings"] = c["offerings"]
            last = max(((o["year"], o["semester"]) for o in c["offerings"]), default=None)
            sheets["catalogue"].append({
                "code": c["code"], "name": c["name"], "credits": c["credits"],
                "department": record["dept"]["name"],
                "last_offered": f"{last[0]}-{last[1]}" if last else "",
                "times_offered": len(c["offerings"]), "content_modified_on": c["content_modified_on"]})
            sheets["offerings"] += [{"code": c["code"], "name": c["name"], "year": o["year"],
                                     "semester": o["semester"], "instructors": names(o["instructors"])}
                                    for o in c["offerings"]]

    first = ["code", "name", "credits", "type", "lecture", "tutorial", "practical", "self_study",
             "half_semester", "prerequisite", "description", "references", "last_update"]
    for d in store.all("details"):
        if d["code"] in courses:
            course(d["code"], d.get("name", ""))["details"] = {k: v for k, v in d.items() if k != "code"}
            sheets["details"].append({**{k: d.get(k) for k in first},
                                      **{k: v for k, v in d.items() if k not in first}})

    for rules in store.all("prereqs"):
        for rule in rules:
            if rule["code"] in courses:
                courses[rule["code"]]["rules"].append(
                    {k: v for k, v in rule.items() if k not in ("code", "name", "credits")})
                sheets["prerequisites"].append({**rule, "programs": "; ".join(rule["programs"])})

    for g in store.all("grades"):
        if g["code"] in courses:
            entry = courses[g["code"]]
            for s in g["sections"]:
                entry["grades"].append({"year": g["year"], "semester": int(g["semester"]), **s})
                sheets["grades"].append({"code": g["code"], "name": entry["name"], "year": g["year"],
                                         "semester": int(g["semester"]), "section": s["section"],
                                         "total": s["total"], **s["counts"]})
    seen = {k for row in sheets["grades"] for k in row}
    order = ["code", "name", "year", "semester", "section", "total"]
    order += [g for g in GRADE_ORDER if g in seen]
    order += sorted(seen - set(order))
    sheets["grades"] = [{k: row.get(k) for k in order} for row in sheets["grades"]]

    out.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    (out / "asc_courses.json").write_text(json.dumps(
        {"notice": NOTICE, "saved_at": stamp, "semester": term,
         "courses": [courses[c] for c in sorted(courses)]}, ensure_ascii=False, indent=1), encoding="utf-8")
    for title, rows in sheets.items():
        write_csv(out / f"{title}.csv", rows)
    write_excel(out / "asc_courses.xlsx", sheets, stamp)
    return {title: len(rows) for title, rows in sheets.items()}, len(courses)


def headings(rows):
    return list(dict.fromkeys(key for row in rows for key in row))


def write_csv(path, rows):
    if not rows:
        path.unlink(missing_ok=True)
        return
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=headings(rows))
        writer.writeheader()
        writer.writerows(rows)


def write_excel(path, sheets, stamp):
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font
        from openpyxl.utils import get_column_letter
    except ImportError:
        say("openpyxl is not installed, so there is no Excel file. The CSV files have the same data.")
        return
    book = Workbook()
    about = book.active
    about.title = "about"
    about.append([NOTICE])
    about.append([f"Saved {stamp} by asc_scraper.py"])
    about.column_dimensions["A"].width = 110
    about["A1"].alignment = Alignment(wrap_text=True, vertical="top")
    for title, rows in sheets.items():
        if not rows:
            continue
        sheet = book.create_sheet(title)
        keys = headings(rows)
        sheet.append(keys)
        for row in rows:
            sheet.append([row.get(k)[:32_000] if isinstance(row.get(k), str) else row.get(k) for k in keys])
        for line in sheet.iter_rows(min_row=2):
            for c in line:
                if c.data_type == "f":                  # text that starts with "=" is not a formula
                    c.data_type = "s"
        for c in sheet[1]:
            c.font = Font(bold=True)
        for i, key in enumerate(keys, 1):
            longest = max(len(str(r.get(key) or "")) for r in rows[:200])
            sheet.column_dimensions[get_column_letter(i)].width = min(max(len(key), longest) + 2, 45)
        sheet.freeze_panes = "C2"
        sheet.auto_filter.ref = sheet.dimensions
    try:
        book.save(path)
    except PermissionError:
        say(f"Could not write {path.name}. Close it in Excel and run the command again.")


# ---------------------------------------------------------------- command line

def coming_semester(today):
    """ASC names a year by its first half: Spring 2027 is year 2026, semester 2."""
    if today.month >= 11:
        return today.year, 2
    return (today.year - 1, 2) if today.month <= 4 else (today.year, 1)


def read_args(argv=None):
    year, sem = coming_semester(dt.date.today())
    p = argparse.ArgumentParser(description="Save IIT Bombay course information from ASC.",
                                epilog="Read the top of this file for setup and examples.")
    p.add_argument("--dept", nargs="+", default=[], metavar="CODE",
                   help="course prefixes such as CS EE HS (default: every department)")
    p.add_argument("--year", type=int, default=year,
                   help=f"academic year by its first half, 2026 for 2026-27 (default {year})")
    p.add_argument("--sem", type=int, default=sem, choices=SEMESTERS,
                   help=f"1 autumn, 2 spring, 3 summer, 4 winter (default {sem})")
    p.add_argument("--only", nargs="+", choices=STAGES, default=list(STAGES), metavar="PART",
                   help="collect only these: " + ", ".join(STAGES))
    p.add_argument("--grade-sems", type=int, default=10, metavar="N",
                   help="past semesters to get grades for, plus the summers between (default 10, 5 years)")
    p.add_argument("--all-courses", action="store_true",
                   help="details and grades for every course, not only the running ones")
    p.add_argument("--delay", type=float, default=1.0, metavar="SECONDS",
                   help="least time from one page to the next (default 1, at least 1)")
    p.add_argument("--refresh", action="store_true", help="read pages again even if they are saved")
    p.add_argument("--out", type=Path, default=Path("asc_data"), metavar="FOLDER",
                   help="where the files go (default asc_data)")
    args = p.parse_args(argv)
    args.dept = [c for part in args.dept for c in split_codes(part)]
    args.delay = max(args.delay, 1.0)
    return args


def main(argv=None):
    args = read_args(argv)
    store = Store(args.out, args.refresh)
    say(f"{SEMESTERS[args.sem]} semester of {args.year}-{(args.year + 1) % 100:02d}, "
        f"{'departments ' + ' '.join(args.dept) if args.dept else 'all departments'}")
    scraper, ended, code = None, "Finished.", 0
    try:
        with sync_playwright() as playwright:
            asc = Asc(playwright, args.delay)
            asc.sign_in()
            scraper = Scraper(asc, store, args)
            try:
                for stage in STAGES:
                    if stage in args.only:
                        say(f"\n{stage}")
                        getattr(scraper, stage)()
                        export(store, args, args.out)   # so there is something to open early on
            except Stop as reason:
                ended, code = str(reason), 1
                say(f"\n{ended}")
                alert(f"The scraper has stopped.\n\n{ended}")
            if asc.is_open():
                asc.wait_for_sign_out()
    except Stop as reason:
        ended, code = str(reason), 1
    except KeyboardInterrupt:
        ended, code = "Stopped. Run the same command again to carry on.", 130
    except BrowserError as problem:
        ended, code = f"The browser stopped working: {str(problem).splitlines()[0]}", 1

    counts, total = export(store, args, args.out)
    say(f"\n{ended}")
    if scraper and scraper.failed:
        say(f"\n{len(scraper.failed)} pages had problems (run again to retry them):")
        for problem in scraper.failed[:15]:
            say(f"  - {problem}")
        if len(scraper.failed) > 15:
            say(f"  ... and {len(scraper.failed) - 15} more")
    if total:
        say(f"\n{total} courses saved in {args.out.resolve()}")
        say("  " + ", ".join(f"{n} {title}" for title, n in counts.items() if n))
        say("  Open asc_courses.xlsx, or use the CSV and JSON files.")
    return code


if __name__ == "__main__":
    sys.exit(main())
