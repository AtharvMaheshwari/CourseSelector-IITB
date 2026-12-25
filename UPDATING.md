# Updating the course data by hand

You need this computer, your ASC login and a terminal (Ubuntu in WSL). No AI is needed.

Start every time with:

    cd ~/academics/iitb_misc

## Which command?

| What happened | Run |
|---|---|
| Venues, timings, seats or instructors changed | `python3 update.py venues` |
| A new semester's timetable is on ASC | `python3 update.py semester` |
| Last semester's grades came out | `python3 update.py semester` |
| You want to see the site on this computer | `python3 update.py preview` |
| You want the live site to change | `python3 update.py publish` |

## The steps

**1. Collect.** Run `python3 update.py venues` or `python3 update.py semester`.

- A browser window opens. Sign in to ASC there yourself, within 15 minutes.
- Leave that window alone while it works, and keep the computer awake.
- If ASC signs you out, a popup tells you. Sign in again in the same window and it carries on.
- When it prints `Done with ASC`, click **Sign out** in that window, or close it. **The next step waits for this** (30 minutes at most).

**2. Read the summary.** It shows how many venues, timings, instructors and seats changed, and then rebuilds the site on this computer. If the log lists "pages had problems", run the same command again before you publish.

**3. Look.** Run `python3 update.py preview`, open <http://localhost:8000> and press Ctrl+Shift+R. Compare two or three courses with ASC. Press Ctrl+C in the terminal to stop the preview.

**4. Publish.** Run `python3 update.py publish`. Click **Yes** in the popup within 100 seconds. The live site changes a few minutes later: <https://atharvmaheshwari.github.io/CourseSelector-IITB/>

Nothing is public until step 4.

## What is read again, and what is kept

| Data | `venues` | `semester` |
|---|---|---|
| Slots, venues, seats, instructors, restrictions | Read again | Read again if older than 12 hours |
| Course list and past offerings | Kept | Read again if older than 7 days |
| Prerequisites | Kept | Read again if older than 7 days |
| Course details | Kept | Only new courses, and ones ASC has modified since |
| Grades | Kept | Only ones not read yet, and recent ones that may still change |

Grades count as final once they were read 3 months or more after the semester ended. Until then `semester` looks at them again, at most once a week.

Everything read so far is in `asc_data_all/cache`. **Do not delete that folder:** without it, everything has to be collected again, which takes hours. It is not on GitHub, so copy `asc_data_all` to a drive now and then.

## When a new semester comes

1. Wait until ASC's Running Courses page shows the new timetable.
2. Run `python3 update.py semester`. It picks the semester by date: autumn from May to October, spring from November to April.
3. To choose it yourself, give the year in which the academic year starts:

       python3 update.py semester --year 2027 --sem 1      Autumn 2027-28
       python3 update.py semester --year 2027 --sem 2      Spring 2027-28

   1 is autumn, 2 spring, 3 summer, 4 winter.
4. Expect it to take an hour or more, mostly for the previous semester's grades and courses that did not run last time. You can stop with Ctrl+C and run the same command again later: it carries on.
5. The site moves to the new semester by itself, and so does its list of the past 10 semesters.

After that, `venues` stays on whichever semester you collected last.

## If something goes wrong

| Message or problem | What to do |
|---|---|
| `Invalid Access` | Stop. Wait an hour or so, then run the same command once. Do not keep retrying. |
| `ASC does not list ...` | The timetable is not out yet, or `--year`/`--sem` is wrong. Try again in a few days. Your old data is kept. |
| `Nobody signed in within 15 minutes` | Run the command again and sign in. |
| `The scraper is already running` | Finish or close the other scraper window first. |
| `Far fewer sections than before` | ASC may have only part of the timetable. Check there. If the number is right: `python3 update.py build --force` |
| `... table is missing`, for many pages | ASC has probably changed its pages, and `asc_scraper.py` needs fixing. The live site keeps working with the old data. |
| `Could not open a browser` | `~/asc/bin/python -m playwright install chromium` |
| `Address already in use` in the preview | A preview is already running. Just open <http://localhost:8000>. |
| `Push refused` | You clicked No or the popup timed out. Run `python3 update.py publish` again. |
| GitHub asks for a login or says `403` | `gh auth login`, then publish again. If no browser opens, go to <https://github.com/login/device> and type the code. |
| You published something wrong | `git revert --no-edit HEAD`, then `python3 update.py publish`. The site goes back; the old version stays in GitHub's history. |

## Setting up a computer

Only for a new computer or if `~/asc` is gone:

    sudo apt install python3-venv git gh
    python3 -m venv ~/asc
    ~/asc/bin/python -m pip install playwright beautifulsoup4 openpyxl
    ~/asc/bin/python -m playwright install chromium
    gh auth login
    git clone https://github.com/AtharvMaheshwari/CourseSelector-IITB ~/academics/iitb_misc

If Chromium does not start, run `sudo ~/asc/bin/python -m playwright install-deps chromium`. Then copy your saved `asc_data_all` folder into `~/academics/iitb_misc`. The push approval popup is a setting of the old computer (`~/.config/git/hooks`) and does not come with the clone.

## Rules to keep

- Never open ASC's inner pages by typing their address. ASC logs that as invalid access.
- One run at a time, and leave the 1 second delay as it is.
- Never put `asc_data` folders on GitHub. They include grades of very small sections, which the site leaves out.
