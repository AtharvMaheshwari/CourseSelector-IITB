#!/usr/bin/env python3
"""Turn asc_courses.json files into the compact data files this site loads.

    python3 build.py                       # default inputs, see below
    python3 build.py a.json b.json         # merge these, by course code
    python3 build.py --out DIR a.json      # write to DIR instead of ./data

Default inputs: ../asc_data_all/asc_courses.json if it exists, otherwise the
Physics and Data Science files. Only the standard library is used, and nothing
is downloaded.
"""
import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ALL = HERE.parent / "asc_data_all" / "asc_courses.json"
SINGLE = [HERE.parent / "asc_data_PH" / "asc_courses.json", HERE.parent / "asc_data" / "asc_courses.json"]

POINTS = {"AP": 10, "AA": 10, "AB": 9, "BB": 8, "BC": 7, "CC": 6, "CD": 5, "DD": 4, "FR": 0, "FF": 0}
NOT_AVERAGED = {"PP", "NP", "II", "W", "AU", "DX"}
MIN_SECTION = 5  # sections smaller than this never reach the site, not even inside an average


def merge(files):
    """Merge exports by course code. Where files disagree, the one saved last wins."""
    loaded = []
    for path in files:
        try:
            loaded.append(json.loads(Path(path).read_text(encoding="utf-8")))
        except json.JSONDecodeError as e:
            sys.exit(f"{path} is not complete JSON ({e}). If a scrape is still writing it, try again later.")
    loaded.sort(key=lambda j: j.get("saved_at") or "")
    # Numeric order, so that 2026-10 could never sort before 2026-2.
    semester = max((j["semester"] for j in loaded), key=lambda s: [int(x) for x in s.split("-")])
    courses = {}
    for j in loaded:
        for c in j["courses"]:
            m = courses.setdefault(c["code"], {"code": c["code"], "name": "", "department": "", "details": None,
                                               "running": [], "rules": [], "offerings": {}, "grades": {}})
            for k in ("name", "department", "details", "rules"):
                m[k] = c.get(k) or m[k]
            if j["semester"] == semester:
                m["running"] = c.get("running") or m["running"]
            for o in c.get("offerings") or []:
                m["offerings"][o["year"], o["semester"]] = o
            for g in c.get("grades") or []:
                m["grades"][g["year"], g["semester"], g["section"]] = g
    notices = list(dict.fromkeys(j["notice"] for j in loaded if j.get("notice")))
    return courses, semester, " ".join(notices), [j.get("saved_at") or "" for j in loaded]


# One number per group in the index, in this order; app.js relies on it.
GROUPS = (("AP",), ("AA",), ("AB",), ("BB",), ("BC",), ("CC",), ("CD",), ("DD",), ("FR", "FF"))


def past_terms(semester, count=10):
    """The regular semesters before this one, newest first."""
    year, sem = (int(x) for x in semester.split("-"))
    terms = []
    while len(terms) < count:
        year, sem = (year - 1, 2) if sem == 1 else (year, sem - 1)
        terms.append((year, sem))
    return terms


def grades_by_term(grades, terms):
    """[position in terms, students in each of GROUPS] for every semester with letter grades."""
    pooled = defaultdict(Counter)
    for g in grades:
        if len(g) > 3 and (g[0], g[1]) in terms:
            pooled[terms.index((g[0], g[1]))].update(g[4])
    rows = [[t, *(sum(c[k] for k in ks) for ks in GROUPS)] for t, c in sorted(pooled.items())]
    return [r for r in rows if sum(r[1:])]


def lengths(offered, half):
    """Which of full, first, second a course is. Without a listed duration only
    details.half_semester is known, and "half" then means: which half is unknown."""
    listed = {"FullSemester": "full", "FirstHalf": "first", "SecondHalf": "second"}
    fallback = {True: "half", False: "full"}.get(half)
    found = {listed.get(r.get("duration"), fallback) for r in offered} if offered else {fallback}
    return sorted(found - {None})


def section_grades(g):
    """[year, semester, section, total, counts], or only the first three if too small to show."""
    counts = {k: v for k, v in (g.get("counts") or {}).items() if v}
    listed, total = sum(counts.values()), g.get("total")
    head = [g["year"], g["semester"], g["section"]]
    # When ASC's total and the counts disagree, the smaller one decides, to be safe.
    if min(listed, listed if total is None else total) < MIN_SECTION:
        return head
    return head + [listed if total is None else total, counts]


def base_slot(name):
    """The slot a timetable cell belongs to: 2A -> 2, L3 -> L, XB -> X."""
    m = re.match(r"\d+|[A-Za-z]", name or "")
    return m.group(0).upper() if m else ""


def lab_cells(row):
    """The L and X cells a section meets in. ASC's slot field only says "L" or "X" for these."""
    return {m["slot"] for m in row.get("meetings") or [] if re.fullmatch(r"[LX][0-9A-Z]", m["slot"] or "")}


def shown_slots(row):
    """A numbered slot is one choice; each L and X cell is a choice of its own."""
    number = base_slot(row.get("slot")) or base_slot((row.get("meetings") or [{}])[0].get("slot"))
    cells = lab_cells(row)
    return cells | ({number} - {""} if number.isdigit() or not cells else set())


def slot_order(slot):
    return (0, int(slot), "") if slot.isdigit() else (1, 0, slot)


def main_rows(running):
    """The rows that are offerings; attached tutorials only if there is nothing else."""
    return [r for r in running if r.get("listed_as") != "tutorial"] or running


def tidy(text):
    text = re.sub(r"[ \t]+", " ", (text or "").replace("\r", "")).strip()
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return "" if len(text) < 3 else text  # ASC has placeholders such as "x"


ROLL = re.compile(r"\b(?:\d{2}[A-Za-z]\w?\d{4,5}|\d{8,9})\b")


def public_definition(text):
    """ASC fills some divisions with a list of students. Never publish their roll numbers."""
    if not text or not ROLL.search(text):
        return text
    parts = []
    for part in text.split(";"):
        if ROLL.search(part):
            head, bar, _ = part.partition("|")
            part = f"{head.strip()} | by roll number" if bar and not ROLL.search(head) else "by roll number"
        if part.strip() and part.strip() not in parts:
            parts.append(part.strip())
    return "; ".join(parts)


def prune(d):
    """Drop what is unknown, so that the page can treat a missing key as unknown."""
    return {k: v for k, v in d.items() if v not in (None, "", [], {})}


class Table:
    """Repeated values are stored once and referred to by position."""
    def __init__(self):
        self.items, self.pos = [], {}

    def add(self, value):
        key = json.dumps(value)
        if key not in self.pos:
            self.pos[key] = len(self.items)
            self.items.append(value)
        return self.pos[key]


def detail(c, grades, lists):
    d = c["details"] or {}
    return prune({
        "has": 1 if c["details"] else None,
        "type": d.get("type"), "L": d.get("lecture"), "T": d.get("tutorial"), "P": d.get("practical"),
        "S": d.get("self_study"), "pre": tidy(d.get("prerequisite")),
        "desc": tidy(d.get("description")), "refs": tidy(d.get("references")),
        "upd": (d.get("last_update") or "")[:10],
        "run": [prune({
            "div": r.get("division"), "slot": r.get("slot"), "tut": 1 if r.get("listed_as") == "tutorial" else None,
            "meet": [[m["day"], m["slot"], m["start"], m["end"], m.get("venue") or r.get("venue") or ""]
                     for m in r.get("meetings") or []],
            "venue": r.get("venue"), "ins": [[i["name"], i.get("role") or ""] for i in r.get("instructors") or []],
            "seats": r.get("seat_limit"), "cat": r.get("category"), "def": public_definition(r.get("division_definition")),
            "dur": r.get("duration"),
            "res": lists.add([[x.get("allowed") or "", x.get("program") or "", x.get("department") or "",
                               x.get("batch_year") or "", x.get("overridable") or ""] for x in r["restrictions"]])
                   if r.get("restrictions") else None,
        }) for r in c["running"]],
        "rules": [prune({
            "rule": r.get("rule"), "courses": tidy(r.get("courses")), "dept": r.get("departments"),
            "prog": lists.add(r["programs"]) if r.get("programs") else None,
            "consent": r.get("instructor_consent"), "remark": tidy(r.get("remark")),
            "disc": tidy(r.get("qualifying_discipline")),
        }) for r in c["rules"]],
        "off": [[y, s, o.get("instructors") or []] for (y, s), o in sorted(c["offerings"].items(), reverse=True)],
        "grades": grades,
    })


def slot_grid(courses):
    """When each slot cell meets, by majority: [cell, slot, day, start, end]."""
    seen = defaultdict(Counter)
    for c in courses:
        for r in c["running"]:
            for m in r.get("meetings") or []:
                if re.fullmatch(r"\d{1,2}[A-Z]|L[\dX]|X[\dA-Z]", m["slot"] or ""):
                    seen[m["slot"]][m["day"], m["start"], m["end"]] += 1
    return [[cell, base_slot(cell), *times.most_common(1)[0][0]] for cell, times in sorted(seen.items())]


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def build(files, out):
    merged, semester, notice, saved = merge(files)
    courses = [merged[k] for k in sorted(merged)]
    names, depts, unknown, hidden = Table(), Table(), Counter(), 0
    rows, by_dept, lists = [], defaultdict(dict), defaultdict(Table)
    terms, outside = past_terms(semester), 0

    for c in courses:
        grades = [section_grades(g) for _, g in sorted(c["grades"].items(), key=lambda x: str(x[0]), reverse=True)]
        pooled = Counter()
        for g in grades:
            if len(g) == 3:
                hidden += 1
            else:
                pooled.update(g[4])
                outside += (g[0], g[1]) not in terms
        unknown.update({k: v for k, v in pooled.items() if k not in POINTS and k not in NOT_AVERAGED})

        offered = main_rows(c["running"])
        slots = sorted({x for r in offered for x in shown_slots(r)}, key=slot_order)
        tutorials = sorted({x for r in c["running"] for x in lab_cells(r)} - set(slots), key=slot_order)
        now = list(dict.fromkeys(i["name"] for r in offered for i in r.get("instructors") or []))
        past = list(dict.fromkeys(p for _, o in sorted(c["offerings"].items(), reverse=True)
                                  for p in o.get("instructors") or [] if p not in now))
        d = c["details"] or {}
        dept = depts.add(c["department"] or "Department not listed")
        rows.append([c["code"], c["name"], dept, d.get("credits"), lengths(offered, d.get("half_semester")),
                     int(bool(c["running"])), slots, tutorials, [names.add(x) for x in now], [names.add(x) for x in past],
                     grades_by_term(grades, terms)])
        by_dept[dept][c["code"]] = detail(c, grades, lists[dept])

    folder = out / "d"
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.json"):
        old.unlink()
    digest = hashlib.sha1()
    for dept, found in sorted(by_dept.items()):
        value = {"lists": lists[dept].items, "courses": found}
        digest.update(json.dumps(value, sort_keys=True).encode())
        write(folder / f"{dept}.json", value)
    digest.update(json.dumps(rows).encode())

    year, sem = (int(x) for x in semester.split("-"))
    graded = {t[0] for r in rows for t in r[-1]}
    write(out / "index.json", {
        "terms": [[y, s, int(i in graded)] for i, (y, s) in enumerate(terms)],
        "version": digest.hexdigest()[:10], "year": year, "semester": sem, "notice": notice,
        "saved_from": min(saved), "saved_to": max(saved), "min_section": MIN_SECTION,
        "depts": depts.items, "names": names.items, "grid": slot_grid(courses), "courses": rows})

    size = sum(p.stat().st_size for p in folder.glob("*.json"))
    print(f"{len(rows)} courses in {len(depts.items)} departments, {sum(r[5] for r in rows)} running in {semester}")
    print(f"index {(out / 'index.json').stat().st_size / 1024:.0f} KB, details {size / 1024:.0f} KB, "
          f"{hidden} grade sections under {MIN_SECTION} students left out")
    if outside:
        print(f"{outside} grade sections are outside the last {len(terms)} regular semesters and are not shown")
    if unknown:
        print("Grades not in the averages because their points are unknown:", dict(unknown))
    return merged


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="*", type=Path)
    ap.add_argument("--out", type=Path, default=HERE / "data")
    args = ap.parse_args()
    files = args.inputs or ([ALL] if ALL.exists() else [p for p in SINGLE if p.exists()])
    missing = [str(p) for p in files if not p.exists()]
    if not files or missing:
        sys.exit("Input not found: " + (", ".join(missing) or "no asc_courses.json files"))
    print("Reading", ", ".join(str(p) for p in files))
    merged = build(files, args.out)
    if files == [ALL]:
        for p in SINGLE:
            if p.exists() and any(c["code"] not in merged for c in json.loads(p.read_text())["courses"]):
                print(f"Note: {p} has courses that {ALL.name} lacks. To include them: "
                      f"python3 build.py {ALL} {p}")


if __name__ == "__main__":
    main()
