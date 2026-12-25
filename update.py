#!/usr/bin/env python3
"""
update.py: refresh the course data and the site. UPDATING.md explains each step.

    python3 update.py venues      slots, venues, seats and instructors of the semester (short)
    python3 update.py semester    everything new, such as at the start of a semester (longer)
    python3 update.py build       rebuild the site from the saved data, without opening ASC
    python3 update.py preview     look at the site on this computer
    python3 update.py publish     put the rebuilt data on GitHub, after your approval
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PYTHON = Path.home() / "asc/bin/python"
DATA = HERE / "asc_data_all"
COURSES = DATA / "asc_courses.json"
SITE_DATA = "docs/data"


def stop(text):
    sys.exit("\n" + text)


def git(*args, check=True):
    done = subprocess.run(["git", *args], cwd=HERE, text=True, capture_output=True)
    if check and done.returncode:
        stop(f"git {args[0]} failed:\n{done.stderr.strip()}")
    return done.stdout.strip()


def scraper_running():
    for entry in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            words = entry.read_bytes().split(b"\0")
        except OSError:
            continue
        if b"python" in words[0] and any(Path(w.decode(errors="ignore")).name == "asc_scraper.py" for w in words[1:3]):
            return True
    return False


def summary(path):
    """What the saved data holds, for comparing before and after."""
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = {}
    for c in data["courses"]:
        for r in c["running"]:
            meets = sorted((m["day"], m["start"], m["end"]) for m in r["meetings"])
            who = sorted(i["name"] for i in r["instructors"])
            key = (c["code"], r["division"], r["listed_as"])
            rows.setdefault(key, []).append({"venue": r["venue"], "timing": (r["slot"], meets),
                                             "instructors": who, "seats": r["seat_limit"]})
    return {"semester": data["semester"], "rows": rows, "sections": sum(map(len, rows.values())),
            "venues": sum(bool(x["venue"]) for v in rows.values() for x in v),
            "grades": sum(len(c["grades"]) for c in data["courses"])}


def compare(old, new):
    print(f"\nSemester {new['semester']}: {new['sections']} sections, {new['venues']} with a venue, "
          f"{new['grades']} grade records")
    if not old:
        return
    print(f"Before, {old['semester']}: {old['sections']} sections, {old['venues']} with a venue, "
          f"{old['grades']} grade records")
    if old["semester"] == new["semester"]:
        both = old["rows"].keys() & new["rows"].keys()
        for what in ("venue", "timing", "instructors", "seats"):
            changed = sorted({k[0] for k in both
                              if sorted(str(x[what]) for x in old["rows"][k])
                              != sorted(str(x[what]) for x in new["rows"][k])})
            print(f"  {what} changed: {len(changed)} courses  {', '.join(changed[:8])}"
                  f"{' ...' if len(changed) > 8 else ''}")
        for what, some in (("added", new["rows"].keys() - old["rows"].keys()),
                           ("removed", old["rows"].keys() - new["rows"].keys())):
            print(f"  sections {what}: {len(some)}  {', '.join(sorted({k[0] for k in some})[:8])}")


def build(old, force):
    new = summary(COURSES)
    if not new or not new["sections"]:
        stop("There is no running course in the saved data, so the site was not rebuilt.")
    compare(old, new)
    if old and new["sections"] < old["sections"] * 0.6 and not force:
        stop("Far fewer sections than before, so the site was NOT rebuilt. ASC may not have the full\n"
             "timetable yet, or some departments failed: read the messages above. If the number is\n"
             "right, run: python3 update.py build --force")
    print(flush=True)
    if subprocess.run([sys.executable, "docs/build.py", str(COURSES)], cwd=HERE).returncode:
        stop("The site could not be rebuilt. The message above says why.")
    print("\nThe site is rebuilt on this computer. Next:\n"
          "    python3 update.py preview\n    python3 update.py publish")


def scrape(extra, force):
    if not PYTHON.exists():
        stop(f"{PYTHON} is missing. See 'Setting up a computer' in UPDATING.md.")
    if scraper_running():
        stop("The scraper is already running. Finish that run first: only one at a time.")
    old = summary(COURSES)
    before = COURSES.read_bytes() if old and old["sections"] else None
    command = [str(PYTHON), "asc_scraper.py", "--out", str(DATA), *extra]
    print("Running:", " ".join(command), "\n", flush=True)
    try:
        code = subprocess.run(command, cwd=HERE).returncode
    except KeyboardInterrupt:
        code = 130
    new = summary(COURSES)
    if before and not (new and new["sections"]):    # nothing was read for the new semester
        COURSES.write_bytes(before)
    if code:
        stop("The scraper did not finish, so the site was not rebuilt. What it read is saved.\n"
             "Run the same command again to carry on. If ASC said 'Invalid Access', wait a while first.")
    build(old, force)


def publish():
    if git("branch", "--show-current") != "main":
        stop("You are not on the main branch. Run: git switch main")
    git("add", "--", SITE_DATA)
    if git("diff", "--cached", "--name-only", "--", SITE_DATA):
        index = json.loads((HERE / SITE_DATA / "index.json").read_text(encoding="utf-8"))
        git("commit", "-m", f"Update course data ({index['year']}-{index['semester']}, saved {index['saved_to']})",
            "--", SITE_DATA)
    git("fetch", "origin")
    if git("rev-list", "HEAD..origin/main"):
        stop("GitHub has commits that this computer lacks. Run: git pull --rebase\nThen publish again.")
    waiting = git("log", "--oneline", "origin/main..HEAD")
    if not waiting:
        stop("Nothing new to publish.")
    print("These commits will be public:\n" + waiting)
    print("\nA window now asks for your approval. Click Yes within 100 seconds.", flush=True)
    if subprocess.run(["git", "push", "origin", "main"], cwd=HERE).returncode:
        stop("Not published. Run python3 update.py publish to try again.")
    print("\nPublished. The site updates in a few minutes:\n"
          "    https://atharvmaheshwari.github.io/CourseSelector-IITB/")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", choices=["venues", "semester", "build", "preview", "publish"])
    p.add_argument("--year", type=int, help="academic year by its first half: 2027 for 2027-28")
    p.add_argument("--sem", type=int, choices=[1, 2, 3, 4], help="1 autumn, 2 spring, 3 summer, 4 winter")
    p.add_argument("--force", action="store_true", help="rebuild even if there are far fewer sections")
    args = p.parse_args()
    if bool(args.year) != bool(args.sem):
        stop("Give --year and --sem together.")
    term = ["--year", str(args.year), "--sem", str(args.sem)] if args.year else []
    if args.what == "venues":
        if not term and COURSES.exists():       # stay on the semester the site shows
            year, sem = summary(COURSES)["semester"].split("-")
            term = ["--year", year, "--sem", sem]
        scrape(["--only", "running", "--refresh", *term], args.force)
    elif args.what == "semester":
        scrape(term, args.force)
    elif args.what == "build":
        build(None, args.force)
    elif args.what == "preview":
        print("Open http://localhost:8000 and press Ctrl+Shift+R. Ctrl+C here stops it.", flush=True)
        try:
            subprocess.run([sys.executable, "-m", "http.server", "8000", "--bind", "127.0.0.1", "-d", "docs"], cwd=HERE)
        except KeyboardInterrupt:
            pass
    else:
        publish()


if __name__ == "__main__":
    main()
