# IIT Bombay course picker

A static page for choosing courses: search, slot and credit filters, past grades, and a shortlist with a timetable and clash check. Plain HTML, CSS and JavaScript, with no build tools, trackers or outside requests.

## Before you publish

**The data is not yours to publish without permission.** ASC's home page says its information is owned by IIT Bombay and cannot be republished without written permission from the Director. Pushing this folder to a public repository or to GitHub Pages republishes it (everything in `data/`). Get the permission first. GitHub Pages sites are usually public even when their repository is private.

## Rebuild the data

    python3 build.py                    # ../asc_data_all if present, else Physics and DS
    python3 build.py a.json b.json      # or merge the files you name

Run it again whenever the scraper has written a newer `asc_courses.json`. Until the scrape is finished, many courses have no details or grades yet, and the page says so. Sections with fewer than 5 students are left out of `data/` and out of every average.

## Preview

    python3 -m http.server 8000 --bind 127.0.0.1 -d .

Then open http://localhost:8000. Opening `index.html` directly does not work, because browsers do not let a file load other files.

## How the filters count

- Choices inside one filter are alternatives; different filters must all match. Filters live in the address, so a link keeps them.
- Grade shares use the same students as the average, pooled over the chosen semesters. AA means AA only; AP has its own share. Courses without grades in those semesters never pass a grade filter.
- First and second half come from this semester's timetable. For a course that is not running, ASC only says whether it is a half-semester course.
- Each L and X slot is its own choice, found from meeting times and including tutorials. Overlapping slots cannot be picked together.

## Files

- `build.py` makes `data/index.json` (loaded first) and `data/d/*.json` (one per department, loaded when a course is opened)
- `index.html`, `assets/app.js`, `assets/style.css` are the page
- `assets/fonts/` holds Anek Latin by Ek Type, under the SIL Open Font License 1.1
