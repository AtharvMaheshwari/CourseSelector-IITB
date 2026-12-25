'use strict';
/* All data text reaches the page through h(), which only ever creates text nodes. */

const $ = id => document.getElementById(id);
function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'style') for (const [p, x] of Object.entries(v)) el.style.setProperty(p, x);
    else if (k === 'value') el.value = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  el.append(...kids.flat(Infinity).filter(x => x !== null && x !== undefined && x !== false && x !== ''));
  return el;
}

const POINTS = { AP: 10, AA: 10, AB: 9, BB: 8, BC: 7, CC: 6, CD: 5, DD: 4, FR: 0, FF: 0 };
const HOW = 'AP and AA count as 10, AB 9, BB 8, BC 7, CC 6, CD 5, DD 4, FR and FF 0. PP, NP, II, W, AU and DX are left out.';
const SMALL = 10, PAGE = 50, KEY = 'iitb-course-picker';
const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

let meta, courses, byCode, deptFiles = new Map();
const plural = (n, one, many = one + 's') => `${n.toLocaleString('en-IN')} ${n === 1 ? one : many}`;
const semName = (y, s) => `${{ 1: 'Autumn', 2: 'Spring', 3: 'Summer' }[s] || 'Semester ' + s} ${y}-${String(y + 1).slice(2)}`;
const mins = t => { const [a, b] = t.split(':').map(Number); return a * 60 + b; };
const plain = s => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
const squash = s => plain(s).replace(/[^a-z0-9]/g, '');
const courseUrl = code => '#/c/' + encodeURIComponent(code) + (filters.sems.length ? '?sem=' + filters.sems.join() : '');
const byDay = (a, b) => DAYS.indexOf(a) - DAYS.indexOf(b);

/* ---------- Data ---------- */

async function getJson(url) {
  const r = await fetch(url, { cache: url.includes('?v=') ? 'default' : 'no-cache' });
  if (!r.ok) throw new Error(`${url}: ${r.status}`);
  return r.json();
}

async function loadIndex() {
  meta = await getJson('data/index.json');
  courses = meta.courses.map(([code, name, dept, credits, len, running, slots, tutSlots, now, past, grades]) => {
    now = now.map(i => meta.names[i]); past = past.map(i => meta.names[i]);
    return { code, name, dept, credits, len, running, slots, tutSlots, now, past, grades,
      _code: squash(code), _name: ' ' + plain(name), _now: ' ' + plain(now.join(' ')), _past: ' ' + plain(past.join(' ')) };
  });
  byCode = new Map(courses.map(c => [c.code, c]));
  withGrades = meta.terms.filter(t => t[2]).map(t => `${t[0]}-${t[1]}`);
  applyTerms();
}

/* Details of one course; the department's file is fetched once and kept. */
async function detail(code) {
  const dept = byCode.get(code).dept;
  if (!deptFiles.has(dept)) {
    const wait = getJson(`data/d/${dept}.json?v=${meta.version}`);
    deptFiles.set(dept, wait);
    wait.catch(() => deptFiles.delete(dept));
  }
  const file = await deptFiles.get(dept);
  return { ...file.courses[code], lists: file.lists };
}

/* ---------- Shortlist storage: [{code, div, tut}] ---------- */

let shortlist = [];
function readShortlist() {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY));
    shortlist = saved.items.filter(x => x && typeof x.code === 'string');
  } catch { shortlist = []; }
}
function saveShortlist() {
  try { localStorage.setItem(KEY, JSON.stringify({ v: 1, items: shortlist })); }
  catch { /* storage blocked: the list still works until the page closes */ }
  showCount();
}
function showCount() {
  $('count').textContent = shortlist.length;
  $('count').classList.toggle('some', shortlist.length > 0);
}
const listed = code => shortlist.some(x => x.code === code);
function starButton(code, after) {
  const b = h('button', { type: 'button', class: 'star' });
  const paint = () => {
    const on = listed(code);
    b.setAttribute('aria-pressed', on);
    b.setAttribute('aria-label', `Shortlist ${code}`);
    b.textContent = on ? 'Shortlisted' : 'Shortlist';
  };
  b.addEventListener('click', () => {
    shortlist = listed(code) ? shortlist.filter(x => x.code !== code) : [...shortlist, { code }];
    saveShortlist(); paint(); if (after) after();
  });
  paint();
  return b;
}

/* ---------- Timetable ---------- */

/* blocks: {day, start, end, el}. Overlapping blocks share the width of the day. */
function timetable(blocks, hourPx) {
  const days = DAYS.filter((d, i) => i < 5 || blocks.some(b => b.day === d));
  const first = Math.min(8 * 60, ...blocks.map(b => mins(b.start))), last = Math.max(18 * 60, ...blocks.map(b => mins(b.end)));
  const from = Math.floor(first / 60), to = Math.ceil(last / 60), y = t => (mins(t) / 60 - from) * hourPx;
  const cols = days.map(day => {
    const todays = blocks.filter(b => b.day === day).sort((a, b) => mins(a.start) - mins(b.start) || mins(b.end) - mins(a.end));
    let group = [], groupEnd = 0;
    const place = () => {
      const lanes = [];
      for (const b of group) {
        let i = lanes.findIndex(end => end <= mins(b.start));
        if (i < 0) i = lanes.length;
        lanes[i] = mins(b.end); b.lane = i;
      }
      for (const b of group) {
        const w = 100 / lanes.length;
        for (const [k, v] of Object.entries({ top: y(b.start) + 'px', height: y(b.end) - y(b.start) + 'px', left: b.lane * w + '%', width: w + '%' }))
          b.el.style.setProperty(k, v);
      }
    };
    for (const b of todays) {
      if (group.length && mins(b.start) >= groupEnd) { place(); group = []; groupEnd = 0; }
      group.push(b); groupEnd = Math.max(groupEnd, mins(b.end));
    }
    place();
    return h('div', { class: 'tt-col' }, todays.map(b => b.el));
  });
  const hours = Array.from({ length: to - from + 1 }, (_, i) => h('span', { style: { top: i * hourPx + 'px' } }, String(from + i)));
  return h('div', { class: 'tt', style: { '--days': days.length, '--h': (to - from) * hourPx + 'px', '--hour': hourPx + 'px' } },
    h('div'), days.map(d => h('div', { class: 'tt-day' }, d)), h('div', { class: 'tt-times', 'aria-hidden': 'true' }, hours), cols);
}

/* "Mon, Thu 15:30–16:55" */
function whenText(meet) {
  const times = new Map();
  for (const [day, , start, end] of meet || []) {
    const t = `${start}–${end}`;
    times.set(t, [...(times.get(t) || []), day]);
  }
  return [...times].map(([t, days]) => `${[...new Set(days)].sort(byDay).join(', ')} ${t}`).join('; ');
}
const room = venue => venue.replace(/^Class ?Room ?: ?/i, '');
const partOf = dur => /first|1st/i.test(dur || '') ? 1 : /second|2nd/i.test(dur || '') ? 2 : 0;
const partText = dur => ['', 'First half of the semester', 'Second half of the semester'][partOf(dur)];

/* ---------- Sections and clashes ---------- */

const tutKey = r => [r.div || '', r.venue || '', whenText(r.meet)].join('|');

/* The sections a student chooses between, and the tutorials that go with the chosen one. */
function choices(d, item) {
  const run = d.run || [], offered = run.some(r => !r.tut) ? run.filter(r => !r.tut) : run;
  const divs = new Map();
  for (const r of offered) divs.set(r.div || '', [...(divs.get(r.div || '') || []), r]);
  const div = divs.has(item.div) ? item.div : [...divs.keys()][0];
  const tuts = offered === run ? [] : run.filter(r => r.tut && (!div || !r.div || r.div === div));
  const tut = tuts.find(r => tutKey(r) === item.tut) || (tuts.length === 1 ? tuts[0] : null);
  return { divs, div, tuts, tut };
}
function meetingsOf(code, rows, kind) {
  const seen = new Set(), fresh = m => { const k = [m.day, m.start, m.end, m.part].join(); return !seen.has(k) && seen.add(k); };
  return rows.flatMap(r => (r.meet || []).map(([day, slot, start, end, venue]) => ({ code, kind, day, slot, start, end, venue, part: partOf(r.dur) }))).filter(fresh);
}
function chosenMeetings(code, d, item) {
  const c = choices(d, item);
  return [...meetingsOf(code, c.divs.get(c.div) || [], ''), ...meetingsOf(code, c.tut ? [c.tut] : [], 'tutorial')];
}
const collide = (a, b) => a.day === b.day && Math.max(mins(a.start), mins(b.start)) < Math.min(mins(a.end), mins(b.end))
  && (!a.part || !b.part || a.part === b.part);
const later = (a, b) => mins(a) > mins(b) ? a : b;
const label = m => m.code + (m.kind ? ' tutorial' : '');

/* Every clashing pair with the overlapping times, and marks the meetings themselves. */
function findClashes(meetings) {
  const pairs = new Map();
  meetings.forEach((a, i) => meetings.slice(i + 1).forEach(b => {
    if (!collide(a, b) || (a.code === b.code && a.kind === b.kind)) return;
    a.clash = b.clash = true;
    const key = `${label(a)} and ${label(b)}`, end = later(a.end, b.end) === a.end ? b.end : a.end;
    pairs.set(key, [...(pairs.get(key) || []), [a.day, '', later(a.start, b.start), end]]);
  }));
  return [...pairs].map(([names, meet]) => ({ names, when: whenText(meet) }));
}

/* ---------- Course list ---------- */

const LEN = { full: 'Full semester', first: 'First half', second: 'Second half', half: 'Half (which half not known)', none: 'Not listed' };
/* Shares are of the students behind the average, so AP is in the total but AA means AA only.
   A blank filter is off; 0 is a real limit. */
const SHARES = { aa: 'AA', ab: 'AA+AB', bb: 'AA+AB+BB', bc: 'AA+AB+BB+BC', ap: 'AP', low: 'DD+FR+FF' };
const LIMITS = [['avg', 'Average', 'at least', 10], ['aa', SHARES.aa, 'at least', 100], ['ab', SHARES.ab, 'at least', 100],
  ['bb', SHARES.bb, 'at least', 100], ['bc', SHARES.bc, 'at least', 100], ['ap', SHARES.ap, 'at least', 100], ['low', SHARES.low, 'at most', 100]];
const LISTS = ['dept', 'credits', 'len'];
const percent = (part, n) => `${+(100 * part / n).toFixed(1)}%`;
const limitText = ([k, name, how]) => `${name} ${how} ${filters[k]}${k === 'avg' ? '' : '%'}`;
const activeLimits = () => LIMITS.filter(([k]) => filters[k] !== '');
function passes(c, [k, , how]) {
  const limit = Number(filters[k]), [value, bound] = k === 'avg' ? [c.points, limit * c.n] : [100 * c.share[k], limit * c.n];
  return how === 'at least' ? value >= bound - 1e-9 : value <= bound + 1e-9;
}

const EMPTY = { q: '', run: true, dept: [], slots: [], credits: [], len: [], sems: [], avg: '', aa: '', ab: '', bb: '', bc: '', ap: '', low: '', sort: '' };
let filters = { ...EMPTY }, shown = PAGE, found = [];

function filtersToHash() {
  const p = new URLSearchParams();
  for (const k of ['q', 'sort', ...LIMITS.map(x => x[0])]) if (filters[k]) p.set(k, filters[k]);
  for (const k of LISTS) for (const v of filters[k]) p.append(k, v);
  if (filters.slots.length) p.set('slots', filters.slots.join(','));
  if (!filters.run) p.set('all', '1');
  if (filters.sems.length) p.set('sem', filters.sems.join());
  return '#/' + (p.size ? '?' + p : '');
}
/* ---------- Semesters counted ---------- */

/* filters.sems holds the chosen semesters as "2024-1", newest first; empty means all that have grades. */
let withGrades = [], applied = null, semsChangedOnCourse = false;
const chosenTerms = () => filters.sems.length ? filters.sems : withGrades;
const termName = key => semName(...key.split('-').map(Number));
function cleanTerms(text) {
  const asked = (text || '').split(','), keys = withGrades.filter(k => asked.includes(k));
  return keys.length === withGrades.length ? [] : keys;
}
function scopeText() {
  const keys = chosenTerms(), at = keys.map(k => withGrades.indexOf(k));
  if (!keys.length) return 'no semesters';
  if (keys.length === 1) return termName(keys[0]);
  const unbroken = at.at(-1) - at[0] === at.length - 1;
  return unbroken ? `${keys.length} semesters, ${termName(keys.at(-1))} to ${termName(keys[0])}`
    : keys.length < 4 ? keys.map(termName).reverse().join(', ') : `${keys.length} chosen semesters`;
}
/* Recounts every course for the chosen semesters. The order of the numbers is GROUPS in build.py. */
const GROUP_POINTS = [10, 10, 9, 8, 7, 6, 5, 4, 0];
function applyTerms() {
  const key = filters.sems.join();
  if (key === applied) return;
  applied = key;
  const chosen = new Set(chosenTerms()), on = meta.terms.map(([y, s]) => chosen.has(`${y}-${s}`));
  for (const c of courses) {
    const g = [0, 0, 0, 0, 0, 0, 0, 0, 0];
    for (const row of c.grades) if (on[row[0]]) for (let i = 0; i < 9; i++) g[i] += row[i + 1];
    c.n = g.reduce((a, b) => a + b, 0);
    c.points = g.reduce((a, b, i) => a + b * GROUP_POINTS[i], 0);
    c.avg = c.n ? c.points / c.n : null;
    c.share = { ap: g[0], aa: g[1], ab: g[1] + g[2], bb: g[1] + g[2] + g[3], bc: g[1] + g[2] + g[3] + g[4], low: g[7] + g[8] };
  }
}

/* The semester chooser, used in the filters and on the course page. */
function termControl(id, onpick) {
  const known = new Map(meta.terms.map(([y, s, has]) => [`${y}-${s}`, has]));
  const firstKnown = meta.terms.findLastIndex(t => t[2]);
  const status = h('p', { class: 'hint', role: 'status' });
  const boxes = new Map([...known].map(([key, has]) => [key, h('input', { type: 'checkbox', value: key, disabled: !has, onchange: e => {
    const keys = withGrades.filter(k => boxes.get(k).checked);
    if (!keys.length) { e.target.checked = true; status.textContent = 'At least one semester has to stay ticked.'; return; }
    pick(keys);
  } })]));
  const pick = keys => { status.textContent = ''; onpick(keys.length === withGrades.length ? [] : keys); sync(); };
  const latest = n => meta.terms.slice(0, n).filter(t => t[2]).map(t => `${t[0]}-${t[1]}`);
  const quick = [['All', withGrades], ['Last 1 year', latest(2)], ['Last 2 years', latest(4)], ['Last 3 years', latest(6)],
    ['Autumn only', withGrades.filter(k => k.endsWith('-1'))], ['Spring only', withGrades.filter(k => k.endsWith('-2'))]]
    .map(([text, keys]) => ({ keys, el: h('button', { type: 'button', disabled: !keys.length, onclick: () => pick(keys) }, text) }));
  const cell = (y, s) => {
    const key = `${y}-${s}`, at = meta.terms.findIndex(t => t[0] === y && t[1] === s);
    if (at < 0) return h('span');
    const why = known.get(key) ? '' : at > firstKnown ? 'no data on ASC' : 'no grades saved yet';
    return h('label', { class: 'check' }, boxes.get(key), h('span', {}, s === 1 ? 'Autumn' : 'Spring', h('span', { class: 'sr' }, ` ${semName(y, s).split(' ')[1]}`), why ? h('small', {}, why) : null));
  };
  const years = [...new Set(meta.terms.map(t => t[0]))];
  const panel = h('div', { class: 'picker-panel', id: id + '-panel', role: 'group', tabindex: -1, 'aria-label': 'Semesters counted in the grade figures', hidden: true },
    h('div', { class: 'quick' }, quick.map(q => q.el)), status,
    h('div', { class: 'terms' }, years.map(y => [h('span', { 'aria-hidden': 'true' }, `${y}-${String(y + 1).slice(2)}`), cell(y, 1), cell(y, 2)])));
  const button = h('button', { type: 'button', id: id + '-button', 'aria-expanded': 'false', 'aria-controls': id + '-panel', 'aria-labelledby': `${id}-name ${id}-button` });
  const root = h('div', { class: 'picker tall' }, h('span', { id: id + '-name' }, 'Semesters counted'), h('div', {}, button, panel));
  popover(root, button, panel, () => quick[0].el);
  function sync() {
    const on = new Set(chosenTerms());
    boxes.forEach((b, k) => { b.checked = on.has(k); });
    quick.forEach(q => q.el.setAttribute('aria-pressed', q.keys.length === on.size && q.keys.every(k => on.has(k))));
    button.textContent = filters.sems.length ? scopeText() : `All ${withGrades.length} with grades`;
    button.title = chosenTerms().map(termName).join(', ');
  }
  sync();
  return { root, sync };
}

function cleanLimit(text, max) {
  const n = parseFloat(text);
  return Number.isFinite(n) ? String(Math.min(max, Math.max(0, n))) : '';
}
function filtersFromHash(query) {
  const p = new URLSearchParams(query), f = { ...EMPTY, slots: [], run: !p.has('all') };
  f.q = p.get('q') || '';
  if ([...$('sort').options].some(o => o.value === p.get('sort'))) f.sort = p.get('sort');
  f.sems = cleanTerms(p.get('sem'));
  for (const [k, , , max] of LIMITS) f[k] = cleanLimit(p.get(k), max);
  for (const k of LISTS) f[k] = [...new Set(p.getAll(k))].filter(v => choicesFor[k].some(o => o[0] === v));
  /* Older links had one "L" and one "X" for all of them. Of overlapping slots the first one stays. */
  const wanted = (p.get('slots') || '').split(',').flatMap(s => s === 'L' || s === 'X' ? [...cellsOf.keys()].filter(x => x[0] === s) : s);
  for (const s of new Set(wanted)) if (cellsOf.has(s) && !f.slots.some(x => overlaps.get(x)?.has(s))) f.slots.push(s);
  filters = f; applyTerms();
  /* Show a measure the address uses, unless the one on the slider already is. */
  const inUse = [SORT_MEASURE[f.sort], ...activeLimits().map(l => l[0])].filter(k => k in MEASURES);
  if (inUse.length && !inUse.includes(measure)) measure = inUse[0];
}

/* 0 means no match. Code beats name, name beats instructor, current beats past. */
function score(c, whole, words) {
  if (!whole && !words.length) return 1;
  if (whole && c._code === whole) return 1000;
  let s = whole && c._code.startsWith(whole) ? 500 : 0, all = true;
  for (const w of words) {
    const x = c._name.includes(' ' + w) ? 20 : c._now.includes(' ' + w) ? 12 : c._name.includes(w) ? 8
      : c._code.includes(w) ? 6 : c._now.includes(w) ? 4 : c._past.includes(' ' + w) ? 2 : c._past.includes(w) ? 1 : 0;
    if (!x) { all = false; break; }
    s += x;
  }
  return all || s >= 500 ? s : 0;
}

function search() {
  const words = plain(filters.q).split(/[\s,]+/).filter(Boolean), whole = squash(filters.q), hits = [];
  if (words.length && !whole) return { hits, resting: 0, ungraded: 0, levels: [] };
  const limits = activeLimits(), levels = [];
  let resting = 0, ungraded = 0;
  for (const c of courses) {
    if (filters.dept.length && !filters.dept.includes(meta.depts[c.dept])) continue;
    if (filters.slots.length && !filters.slots.some(s => c.slots.includes(s) || c.tutSlots.includes(s))) continue;
    if (filters.credits.length && !filters.credits.includes(String(c.credits ?? 'none'))) continue;
    if (filters.len.length && !(c.len.length ? c.len : ['none']).some(x => filters.len.includes(x))) continue;
    const s = score(c, whole, words);
    if (!s) continue;
    const out = filters.run && !c.running;
    if (limits.length && !c.n) { if (!out) ungraded++; continue; }
    if (!out && c.n) levels.push(measure === 'avg' ? c.avg * 10 : 100 * c.share[measure] / c.n);
    if (!limits.every(l => passes(c, l))) continue;
    if (out) { resting++; continue; }
    hits.push([s, c]);
  }
  const code = (a, b) => a[1].code.localeCompare(b[1].code, 'en', { numeric: true });
  const rank = c => c.avg === null ? 2 : c.n < SMALL ? 1 : 0;
  const grade = dir => (a, b) => rank(a[1]) - rank(b[1]) || dir * (a[1].avg - b[1].avg) || code(a, b);
  const share = k => (a, b) => rank(a[1]) - rank(b[1]) || (b[1].n && a[1].n ? b[1].share[k] / b[1].n - a[1].share[k] / a[1].n : 0) || code(a, b);
  hits.sort({
    code, name: (a, b) => a[1].name.localeCompare(b[1].name) || code(a, b), high: grade(-1), low: grade(1), aa: share('aa'), ab: share('ab'), bb: share('bb'), bc: share('bc'), ap: share('ap'),
    credits: (a, b) => (b[1].credits ?? -1) - (a[1].credits ?? -1) || code(a, b),
  }[filters.sort] || ((a, b) => b[0] - a[0] || code(a, b)));
  return { hits: hits.map(x => x[1]), resting, ungraded, levels };
}

function averageLine({ avg, n, share }) {
  const shown = Object.keys(SHARES).filter(k => filters[k] !== '' || filters.sort === k && k !== 'low');
  if (avg === null) return h('div', { class: 'avg' }, h('span', {}, 'No average'));
  return h('div', { class: 'avg' }, h('b', { title: HOW }, avg.toFixed(2)),
    h('span', { class: n < SMALL ? 'few' : null }, n < SMALL ? `only ${n} graded` : `${n.toLocaleString('en-IN')} graded`),
    shown.map(k => h('span', { class: 'share' }, `${SHARES[k]} `, h('strong', {}, percent(share[k], n)))));
}

function courseRow(c) {
  const words = plain(filters.q).split(/[\s,]+/).filter(Boolean);
  const pastHit = words.length ? c.past.filter(p => words.some(w => w.length > 2 && plain(p).includes(w))) : [];
  const facts = [c.credits === null ? null : plural(c.credits, 'credit'), c.len.some(x => x !== 'full') ? c.len.map(x => LEN[x].toLowerCase()).join(' or ') : null, c.running ? null : 'not running this semester'].filter(Boolean).join(', ');
  return h('li', {}, h('span', { class: 'code' }, c.code),
    h('div', { class: 'name' }, h('a', { href: courseUrl(c.code) }, c.name || c.code),
      h('span', { class: 'who' }, facts),
      c.now.length ? h('span', { class: 'who' }, c.now.length > 4 ? c.now.slice(0, 3).join(', ') + ` and ${c.now.length - 3} more` : c.now.join(', ')) : null,
      pastHit.length ? h('span', { class: 'who' }, 'Taught before by ' + pastHit.slice(0, 3).join(', ')) : null),
    h('div', { class: 'slots' }, [...c.slots, ...c.tutSlots.filter(s => filters.slots.includes(s))].map(s =>
      h('span', { class: filters.slots.includes(s) ? 'slot on' : 'slot' }, h('span', { class: 'sr' }, 'Slot '), s, c.slots.includes(s) ? null : ' tutorial'))),
    averageLine(c), starButton(c.code));
}

function renderResults(reset = true) {
  if (reset) { shown = PAGE; const r = search(); found = r.hits; found.resting = r.resting; found.ungraded = r.ungraded; found.levels = r.levels; syncGradePanel(); }
  $('results').replaceChildren(...found.slice(0, shown).map(courseRow));
  $('results').hidden = !found.length;
  $('result-count').textContent = found.length ? plural(found.length, 'course') + (filters.run ? ' running this semester' : '') : 'No courses match these filters.';
  $('more').hidden = shown >= found.length;
  const few = activeLimits().length ? found.filter(c => c.n < SMALL).length : 0;
  $('grade-note').hidden = !few && !found.ungraded;
  $('grade-note').replaceChildren(...[
    few ? h('strong', { class: 'warn' }, `${plural(few, 'result rests', 'results rest')} on fewer than ${SMALL} graded students. `) : '',
    found.ungraded ? `${plural(found.ungraded, 'other matching course has', 'other matching courses have')} no grade data${filters.sems.length ? ' in the chosen semesters' : ''} and ${found.ungraded === 1 ? 'is' : 'are'} hidden by the grade filters.` : ''].filter(Boolean));
  $('sort-note').textContent = `Grade figures cover ${scopeText()}.` + (filters.sort in SORT_MEASURE
    ? ` Courses with fewer than ${SMALL} graded students come after the rest.` + (SORT_MEASURE[filters.sort] === 'avg' ? ' ' + HOW : '') : '');
  const rest = $('other-matches');
  rest.hidden = !found.resting;
  if (found.resting) rest.replaceChildren(`${plural(found.resting, 'matching course is', 'matching courses are')} not running this semester. `,
    h('button', { type: 'button', class: 'plain', onclick: () => change({ run: false }) }, 'Show them too'));
}

function change(update) {
  Object.assign(filters, update); applyTerms();
  history.replaceState(null, '', filtersToHash());
  syncControls(); renderResults();
}
function toggleSlot(s) {
  const rest = filters.slots.filter(x => x !== s && !overlaps.get(s).has(x));
  change({ slots: filters.slots.includes(s) ? rest : [...rest, s] });
}
function syncControls() {
  if ($('q').value !== filters.q) $('q').value = filters.q;
  $('f-run').checked = filters.run;
  $('sort').value = filters.sort;
  for (const p of pickers) p.sync();
  let anyBlocked = false;
  document.querySelectorAll('[data-slot]').forEach(b => {
    const s = b.dataset.slot, on = filters.slots.includes(s), by = filters.slots.filter(x => overlaps.get(s).has(x)).join(', ');
    b.setAttribute('aria-pressed', on);
    b.classList.toggle('blocked', !!by);
    b.title = b.dataset.when + (by ? `. Overlaps ${by}, click to switch` : '');
    b.setAttribute('aria-label', b.dataset.when + (by ? `. Overlaps ${by}, selecting it replaces ${by}` : ''));
    if (by) anyBlocked = true;
  });
  $('slot-hint').textContent = anyBlocked ? 'Hatched slots overlap one you picked. Pick one to switch to it.' : 'Mark one or more slots to see only the courses in them.';
  const n = renderChips();
  $('toggle-filters').textContent = n ? `Filters (${n})` : 'Filters';
}

/* ---------- Active filters and pickers ---------- */

function renderChips() {
  const chips = [];
  const without = (k, v) => () => ({ [k]: filters[k].filter(x => x !== v) });
  for (const s of filters.slots) chips.push([`Slot ${s}`, without('slots', s)]);
  for (const v of filters.dept) chips.push([v, without('dept', v)]);
  for (const v of filters.credits) chips.push([v === 'none' ? 'Credits not listed' : plural(Number(v), 'credit'), without('credits', v)]);
  for (const v of filters.len) chips.push([v === 'none' ? 'Length not listed' : LEN[v], without('len', v)]);
  for (const l of activeLimits()) chips.push([limitText(l), () => ({ [l[0]]: '' })]);
  if (filters.sems.length) chips.push([`Grades from ${scopeText()}`, () => ({ sems: [] })]);
  if (!filters.run) chips.push(['Including courses not running', () => ({ run: true })]);
  const box = $('chips');
  box.hidden = !chips.length;
  const list = h('ul', { 'aria-label': 'Active filters' }, chips.map(([text, update], i) => h('li', {},
    h('button', { type: 'button', 'aria-label': `Remove filter: ${text}`, onclick: () => {
      change(update());
      const left = box.querySelectorAll('li button');
      (left[Math.min(i, left.length - 1)] || $('result-count')).focus();
    } }, text, h('span', { 'aria-hidden': 'true' }, '×')))));
  box.replaceChildren(...chips.length ? [list, h('button', { type: 'button', id: 'clear', class: 'plain', onclick: () => {
    change({ ...EMPTY, q: filters.q, sort: filters.sort }); $('result-count').focus();
  } }, 'Clear all')] : []);
  return chips.length;
}

/* Opens and closes a panel under its button: Escape, a click outside or leaving it closes it, arrows move inside. */
let openPopover = null;
function popover(root, button, panel, first, onclose) {
  const close = () => { panel.hidden = true; button.setAttribute('aria-expanded', false); openPopover = null; if (onclose) onclose(); };
  button.addEventListener('click', () => {
    if (!panel.hidden) return close();
    if (openPopover) openPopover.close();
    panel.hidden = false; button.setAttribute('aria-expanded', true); openPopover = { root, close };
    panel.scrollIntoView({ block: 'nearest' }); first().focus();
  });
  root.addEventListener('keydown', e => {
    if (panel.hidden) return;
    if (e.key === 'Escape') { e.preventDefault(); close(); button.focus(); }
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      const seen = [...panel.querySelectorAll('input, button')].filter(x => !x.disabled && x.offsetParent), at = seen.indexOf(document.activeElement);
      e.preventDefault(); seen[Math.max(0, Math.min(seen.length - 1, at + (e.key === 'ArrowDown' ? 1 : -1)))].focus();
    }
  });
  root.addEventListener('focusout', e => { if (!panel.hidden && e.relatedTarget && !root.contains(e.relatedTarget)) close(); });
}
document.addEventListener('pointerdown', e => { if (openPopover && !openPopover.root.contains(e.target)) openPopover.close(); });

/* A button that opens a list of real checkboxes, so names and states come from the browser. */
let choicesFor = {}, pickers = [];
function picker(key, name, any, options, searchable) {
  const id = `pick-${key}`, boxes = options.map(([v, text]) => h('input', { type: 'checkbox', value: v, onchange: () =>
    change({ [key]: boxes.filter(b => b.checked).map(b => b.value) }) }));
  const rows = options.map(([, text], i) => h('label', { class: 'check' }, boxes[i], h('span', {}, text)));
  const none = h('p', { class: 'hint', role: 'status' });
  const find = searchable ? h('input', { type: 'search', placeholder: `Find a ${name.toLowerCase()}`, 'aria-label': `Find a ${name.toLowerCase()}`, autocomplete: 'off', oninput: () => {
    const words = plain(find.value).split(/\s+/).filter(Boolean);
    let n = 0;
    options.forEach(([, text], i) => { const hit = words.every(w => plain(text).includes(w)); rows[i].hidden = !hit; n += hit; });
    none.textContent = !words.length ? '' : n ? `${n} found` : 'None found. Try fewer letters.';
  } }) : null;
  const panel = h('div', { class: 'picker-panel', id: id + '-panel', role: 'group', tabindex: -1, 'aria-label': `${name}, choose any number`, hidden: true },
    find, searchable ? none : null, h('div', { class: 'picker-options' }, rows));
  const button = h('button', { type: 'button', id: id + '-button', 'aria-expanded': 'false', 'aria-controls': id + '-panel', 'aria-labelledby': `${id}-name ${id}-button` });
  const root = $(id);
  root.className = 'picker';
  root.replaceChildren(h('span', { id: id + '-name' }, name), h('div', {}, button, panel));
  popover(root, button, panel, () => find || boxes[0], () => { if (find && find.value) { find.value = ''; find.dispatchEvent(new Event('input')); } });
  choicesFor[key] = options;
  pickers.push({ sync() {
    boxes.forEach(b => { b.checked = filters[key].includes(b.value); });
    const on = options.filter(([v]) => filters[key].includes(v));
    button.textContent = !on.length ? any : on.length === 1 ? on[0][1] : `${on.length} chosen`;
  } });
}

/* A choice is a whole numbered slot (1A, 1B and 1C together) or a single L or X cell. */
const cellsOf = new Map(), overlaps = new Map();
function setUpSlots() {
  const used = new Set(courses.flatMap(c => [...c.slots, ...c.tutSlots]));
  for (const [cell, slot, day, start, end] of meta.grid) {
    const id = /\d/.test(slot) ? slot : cell;
    if (used.has(id)) cellsOf.set(id, [...(cellsOf.get(id) || []), { cell, day, start, end }]);
  }
  for (const s of used) if (/^\d+$/.test(s) && !cellsOf.has(s)) cellsOf.set(s, []);
  for (const [a, mine] of cellsOf) overlaps.set(a, new Set([...cellsOf].filter(([b, theirs]) => a !== b && mine.some(m => theirs.some(t => collide(m, t)))).map(x => x[0])));

  const button = (id, when, props, ...kids) => h('button', { type: 'button', 'data-slot': id, 'data-when': `Slot ${id}${when}`, onclick: () => toggleSlot(id), ...props }, kids);
  /* One tab stop per choice: the cells of a numbered slot belong together. */
  $('slot-grid').replaceChildren(timetable([...cellsOf].flatMap(([id, cells]) => cells.map(({ cell, day, start, end }, i) => ({ day, start, end,
    el: button(id, id === cell ? `, ${day} ${start} to ${end}` : ` (${cell}, ${day} ${start} to ${end})`, { class: 'tt-block', tabindex: i ? -1 : null }, cell) }))), 42));
  $('slot-extra').replaceChildren(...[...cellsOf].filter(([, cells]) => !cells.length).map(([id]) => button(id, ', no times listed', { class: 'cell' }, id)));
}

/* ---------- Grade panel ---------- */

/* One measure at a time is on the slider; every measure keeps its own minimum. */
const MEASURES = { aa: 'AA', ab: '+AB', bb: '+BB', bc: '+BC', ap: 'AP', avg: 'Average' };
const SORT_MEASURE = { high: 'avg', low: 'avg', aa: 'aa', ab: 'ab', bb: 'bb', bc: 'bc', ap: 'ap' };
const measureName = k => k === 'avg' ? 'Average grade' : SHARES[k] + ' share';
let measure = 'aa', termPicker;

function setUpGradePanel() {
  termPicker = termControl('terms', sems => change({ sems }));
  let timer;
  const later = (key, el, max) => { clearTimeout(timer); timer = setTimeout(() => change({ [key()]: cleanLimit(el.value, max()) }), 100); };
  const top = () => measure === 'avg' ? 10 : 100;
  const range = h('input', { type: 'range', id: 'f-range', min: 0, oninput: () => {
    $('f-min').value = range.value === '0' ? '' : range.value;
    const k = measure; later(() => k, { value: range.value === '0' ? '' : range.value }, top);
  } });
  const number = h('input', { type: 'number', id: 'f-min', min: 0, inputmode: 'decimal', placeholder: '0', oninput: () => { const k = measure; later(() => k, number, top); }, onblur: syncGradePanel });
  const low = h('input', { type: 'number', id: 'f-low', min: 0, max: 100, step: 1, inputmode: 'decimal', placeholder: 'any', oninput: () => later(() => 'low', low, () => 100), onblur: syncGradePanel });
  $('grade-panel').replaceChildren(
    h('h2', {}, 'Past grades'), termPicker.root,
    h('div', { class: 'ladder', role: 'radiogroup', 'aria-label': 'Grade measure' }, Object.entries(MEASURES).map(([k, text]) =>
      h('label', { 'data-measure': k }, h('input', { type: 'radio', name: 'measure', value: k, onchange: () => { clearTimeout(timer); measure = k; renderResults(); } }), h('span', {}, text)))),
    h('div', { class: 'minimum' }, h('label', { for: 'f-min', id: 'min-name' }), number, h('span', { id: 'min-unit' })),
    h('div', { id: 'levels', 'aria-hidden': 'true' }), range,
    h('div', { class: 'under' }, h('p', { id: 'pass-count', class: 'hint' }), h('button', { type: 'button', id: 'sort-this', onclick: () => {
      const key = measure === 'avg' ? 'high' : measure;
      change({ sort: filters.sort === key ? '' : key });
    } }, 'Sort by this')),
    h('details', { id: 'more-grades' }, h('summary', {}, 'More'),
      h('label', { class: 'limit' }, h('span', {}, 'DD+FR+FF at most'), low, h('span', {}, '%')),
      h('p', { class: 'hint' }, 'Minimums add up: set one, pick another measure and set that too. AA means AA only. AP is a share of its own, and every share is out of all students with a letter grade.')));
}

function syncGradePanel() {
  const avg = measure === 'avg', max = avg ? 10 : 100, limit = filters[measure], name = measureName(measure);
  termPicker.sync();
  const steps = ['aa', 'ab', 'bb', 'bc'];
  document.querySelectorAll('[data-measure]').forEach(el => {
    const k = el.dataset.measure, input = el.firstChild, set = filters[k] !== '';
    input.checked = k === measure;
    el.classList.toggle('marked', k === measure || steps.includes(measure) && steps.includes(k) && steps.indexOf(k) < steps.indexOf(measure));
    el.classList.toggle('limited', set);
    input.setAttribute('aria-label', measureName(k) + (set ? `, minimum ${filters[k]}${k === 'avg' ? '' : '%'}` : ''));
    el.title = measureName(k);
  });
  $('min-name').textContent = `${name}, at least`;
  $('min-unit').textContent = avg ? 'of 10' : '%';
  const range = $('f-range');
  for (const el of [range, $('f-min')]) { el.max = max; el.step = avg ? .1 : 1; }
  $('f-min').step = 'any';
  if (range.value !== limit) range.value = limit || 0;
  range.setAttribute('aria-label', `Minimum ${name}`);
  range.setAttribute('aria-valuetext', limit === '' ? 'no minimum' : limit + (avg ? ' of 10' : '%'));
  range.style.setProperty('--at', 100 * (limit || 0) / max + '%');
  /* Rewrite a field only when its number differs, so that typing "7.0" on the way to "7.05" is left alone. */
  for (const [el, value] of [[$('f-min'), limit], [$('f-low'), filters.low]]) {
    const same = el.value === '' || value === '' ? el.value === value : Number(el.value) === Number(value);
    if (!same) el.value = value;
  }
  if (filters.low !== '') $('more-grades').open = true;
  const sorting = SORT_MEASURE[filters.sort] === measure && filters.sort !== 'low';
  $('sort-this').setAttribute('aria-pressed', sorting);
  $('sort-this').textContent = sorting ? 'Sorted by this' : 'Sort by this';

  /* How the courses that match everything but the grade limits are spread over this measure. */
  const levels = found.levels || [], at = limit === '' ? 0 : Number(limit) * 100 / max, bins = Array(20).fill(0);
  for (const v of levels) bins[Math.min(19, Math.floor(v / 5 + 1e-9))]++;
  const high = Math.max(1, ...bins);
  $('levels').replaceChildren(...bins.map((n, i) => h('span', { class: i * 5 >= at - 1e-9 ? 'in' : null,
    'data-tip': `${avg ? `${i / 2} to ${(i + 1) / 2}` : `${i * 5} to ${i * 5 + 5}%`}: ${plural(n, 'course')}` }, h('i', { style: { height: n ? Math.max(4, 100 * n / high) + '%' : '0' } }))));
  const pass = levels.filter(v => v >= at - 1e-9).length;
  $('pass-count').textContent = levels.length ? (limit === '' ? `${plural(levels.length, 'course')} with grades` : `${pass.toLocaleString('en-IN')} of ${plural(levels.length, 'course')} reach this`) : 'No courses with grades here';
}

function setUpList() {
  const credits = [...new Set(courses.map(c => c.credits))].filter(x => x !== null).sort((a, b) => a - b).map(x => [String(x), String(x)]);
  picker('dept', 'Department', 'All departments', [...meta.depts].sort().map(d => [d, d]), true);
  picker('credits', 'Credits', 'Any credits', courses.some(c => c.credits === null) ? [...credits, ['none', LEN.none]] : credits);
  picker('len', 'Length', 'Any length', Object.entries(LEN));
  setUpGradePanel();
  setUpSlots();

  let timer;
  $('q').addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(() => change({ q: $('q').value }), 60); });
  $('f-run').addEventListener('change', e => change({ run: e.target.checked }));
  $('sort').addEventListener('change', e => change({ sort: e.target.value }));
  const panel = on => { $('filters').classList.toggle('open', on); $('toggle-filters').setAttribute('aria-expanded', on); };
  $('close-filters').addEventListener('click', () => { panel(false); scrollTo(0, 0); $('toggle-filters').focus(); });
  $('more').addEventListener('click', () => {
    const from = shown; shown += PAGE; renderResults(false);
    $('results').children[from]?.querySelector('a').focus();
  });
  $('toggle-filters').addEventListener('click', () => panel(!$('filters').classList.contains('open')));
  document.addEventListener('keydown', e => {
    if (e.key === '/' && !$('view-list').hidden && !/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) { e.preventDefault(); $('q').focus(); }
  });
}

/* ---------- Grades ---------- */

function average(counts) {
  let n = 0, sum = 0;
  for (const [g, v] of Object.entries(counts)) if (g in POINTS) { n += v; sum += POINTS[g] * v; }
  return { avg: n ? sum / n : null, n };
}
/* The same shares as the filters, for any set of counts. */
function sharesOf(counts) {
  const sum = (...names) => names.reduce((a, g) => a + (counts[g] || 0), 0), aa = sum('AA'), ab = aa + sum('AB');
  return [[SHARES.ap, sum('AP')], [SHARES.aa, aa], [SHARES.ab, ab], [SHARES.bb, ab + sum('BB')], [SHARES.bc, ab + sum('BB', 'BC')], [SHARES.low, sum('DD', 'FR', 'FF')]];
}
function pool(sections) {
  const all = {};
  for (const s of sections) for (const [g, v] of Object.entries(s[4])) all[g] = (all[g] || 0) + v;
  return all;
}
function gradeBars(counts, names, top, height) {
  const { n } = average(counts), others = Object.entries(counts).filter(([g]) => !(g in POINTS));
  const left = others.length ? h('p', { class: 'hint' }, 'Not in the average: ' + others.map(([g, v]) => `${v} ${g}`).join(', ')) : null;
  if (!n) return [left];
  return [h('div', { role: 'img', 'aria-label': 'Students per grade: ' + names.map(g => `${g} ${counts[g] || 0}`).join(', '), style: { '--bar': height + 'px' } },
    h('div', { class: 'bars' }, names.map(g => {
      const v = counts[g] || 0;
      return h('div', { class: 'bar', 'data-tip': `${g}: ${v} of ${plural(n, 'graded student')} (${Math.round(100 * v / n)}%)` },
        v ? [String(v), h('i', { style: { height: Math.max(2, v / n / top * height) + 'px' } })] : null);
    })), h('div', { class: 'bar-names' }, names.map(g => h('span', {}, g)))), left];
}
function averageText(counts) {
  const { avg, n } = average(counts);
  return avg === null ? 'No grades that count towards an average.'
    : [`Average ${avg.toFixed(2)}, ${plural(n, 'student')} graded`, n < SMALL ? h('strong', { class: 'warn' }, '. Small sample, read with care.') : '.'];
}

function gradesSection(d, code) {
  const grades = d.grades || [];
  if (!grades.length) return h('section', {}, h('h2', {}, 'Past grades'), h('p', {}, 'No grades for this course in the saved data. Grades are collected from Autumn 2022-23 on, for regular semesters only.'));
  const teachers = new Map((d.off || []).map(([y, s, who]) => [`${y}-${s}`, who]));
  const people = [...new Set(grades.flatMap(g => teachers.get(`${g[0]}-${g[1]}`) || []))].sort();
  const seen = grades.filter(g => g.length > 3);
  const names = Object.keys(POINTS).filter(g => !['AP', 'FR', 'FF'].includes(g) || seen.some(s => s[4][g]));
  const body = h('div', { class: 'course-grades' });

  let who = '';
  const draw = () => {
    const on = new Set(chosenTerms());
    const mine = grades.filter(g => on.has(`${g[0]}-${g[1]}`)).filter(g => !who || (teachers.get(`${g[0]}-${g[1]}`) || []).includes(who));
    const visible = mine.filter(g => g.length > 3), all = pool(visible), { avg, n } = average(all);
    const terms = new Map();
    for (const g of mine) terms.set(`${g[0]}-${g[1]}`, [...(terms.get(`${g[0]}-${g[1]}`) || []), g]);
    const share = c => { const m = average(c).n; return m ? Math.max(...names.map(g => (c[g] || 0) / m)) : 0; };
    const top = Math.max(.01, ...[...terms.values()].map(t => share(pool(t.filter(g => g.length > 3)))), ...visible.map(g => share(g[4])));

    const cards = [...terms.values()].map(list => {
      const [y, s] = list[0], ok = list.filter(g => g.length > 3), few = list.length - ok.length, sum = pool(ok);
      const odd = ok.filter(g => Object.values(g[4]).reduce((a, b) => a + b, 0) !== g[3]);
      return h('div', { class: 'panel' }, h('h3', {}, semName(y, s)),
        ok.length ? [h('p', { class: 'num' }, averageText(sum)), gradeBars(sum, names, top, 90)] : null,
        h('p', { class: 'hint' }, 'Taught by ' + ((teachers.get(`${y}-${s}`) || []).join(', ') || 'someone ASC does not list')),
        few ? h('p', { class: 'hint' }, list.length === 1 ? `Fewer than ${meta.min_section} students, too few to show.`
          : `${plural(few, 'section has', 'sections have')} fewer than ${meta.min_section} students, too few to show or to count here.`) : null,
        odd.length ? h('p', { class: 'hint' }, `ASC's counts do not add up to its total (${odd.map(g => g[3]).join(', ')}) here.`) : null,
        ok.length > 1 ? h('details', {}, h('summary', {}, `${ok.length} sections separately`),
          ok.map(g => h('div', {}, h('p', { class: 'num' }, h('strong', {}, g[2] === 'ALL' ? 'Undivided section' : `Section ${g[2]}`), '. ', averageText(g[4])), gradeBars(g[4], names, top, 60)))) : null);
    });
    const other = [...new Set(grades.filter(g => !mine.includes(g)).map(g => `${g[0]}-${g[1]}`))].filter(k => !on.has(k));
    body.replaceChildren(...[
      !mine.length ? h('p', { class: 'panel' }, `No grades ${who ? 'for semesters ' + who + ' taught ' : ''}in the semesters you chose (${scopeText()}).`)
        : !visible.length ? h('p', { class: 'panel' }, `Every section had fewer than ${meta.min_section} students, too few to show.`)
        : avg === null ? h('div', { class: 'panel' }, h('p', {}, 'No grades that count towards an average.'), gradeBars(all, names, 1, 120))
        : h('div', { class: 'panel overall' },
          h('div', {}, h('p', { class: 'big num' }, avg.toFixed(2)), h('p', {}, 'average out of 10'),
            h('p', {}, h('strong', {}, plural(n, 'student')), ' graded'), h('p', { class: 'hint' }, scopeText() + (who ? `, only those ${who} taught` : '') + (terms.size < on.size ? `. This course has grades in ${terms.size} of them.` : '')),
            n < SMALL ? h('p', { class: 'warn' }, h('strong', {}, 'Small sample, read with care.')) : null),
          h('div', {}, h('h3', {}, 'Students per grade'), gradeBars(all, names, share(all) || 1, 130)),
          h('div', {}, h('h3', {}, 'Share of graded students'), h('table', { class: 'shares num' }, h('tbody', {}, sharesOf(all).map(([name, v]) =>
            h('tr', { 'data-tip': `${name}: ${v} of ${plural(n, 'graded student')}` }, h('th', { scope: 'row' }, name),
              h('td', { 'aria-hidden': 'true' }, h('span', { class: 'track' }, h('i', { style: { width: 100 * v / n + '%' } }))), h('td', {}, percent(v, n)))))))),
      other.length ? h('p', { class: 'hint' }, `${plural(other.length, 'more semester has', 'more semesters have')} grades for this course but ${other.length === 1 ? 'is' : 'are'} not counted here.`) : null,
      cards.length ? h('div', { class: 'charts' }, cards) : null,
      h('p', { class: 'hint prose' }, HOW + ` In the shares AA means AA only, and AP has its own line. Sections with fewer than ${meta.min_section} students are left out.`)].filter(Boolean));
  };
  const terms = termControl('course-terms', sems => {
    filters.sems = sems; semsChangedOnCourse = true; applyTerms();
    history.replaceState(null, '', courseUrl(code)); draw();
  });
  draw();
  return h('section', { class: 'past' }, h('h2', {}, 'Past grades'),
    h('div', { class: 'scope' }, terms.root,
      people.length > 1 ? h('label', { class: 'pick' }, 'Taught by', h('select', { id: 'taught-by', onchange: e => { who = e.target.value; draw(); } },
        h('option', { value: '' }, 'Anyone'), people.map(p => h('option', { value: p }, p)))) : null),
    people.length > 1 ? h('p', { class: 'hint prose' }, 'ASC lists instructors per semester, not per section, so a semester taught by several people counts for each of them.') : null,
    body);
}

/* ---------- Course view ---------- */

/* Codes that exist here become links; everything stays text. */
function linkCodes(text, self) {
  return text.split(/(\b[A-Z]{2,6} ?\d{1,4}[A-Z]?\b)/).map(part => {
    const code = part.replace(/^([A-Z]+) ?(\d)/, '$1 $2');
    return byCode.has(code) && code !== self ? h('a', { href: courseUrl(code) }, part) : part;
  });
}
function facts(pairs) {
  return h('dl', { class: 'facts' }, pairs.filter(p => p[1] !== null && p[1] !== undefined && p[1] !== '')
    .map(([k, v]) => h('div', {}, h('dt', {}, k), h('dd', {}, v))));
}

function runCard(r, d) {
  const rooms = [...new Set([r.venue, ...(r.meet || []).map(m => m[4])].filter(Boolean).map(room))];
  const res = r.res === undefined ? null : d.lists[r.res];
  return h('div', { class: 'panel' },
    h('h3', {}, [r.tut ? 'Tutorial' : r.div ? 'Section' : 'Class', r.div].filter(Boolean).join(' ')),
    h('p', { class: 'num' }, whenText(r.meet) || 'No timings listed'),
    partText(r.dur) ? h('p', {}, partText(r.dur)) : null,
    facts([['Slot', r.slot || 'not listed'], ['Venue', rooms.join(', ') || 'not listed'],
      r.tut ? ['', ''] : ['Seat limit', r.seats === undefined ? 'not listed' : r.seats === 0 ? '0 on ASC, ask the department' : r.seats],
      ['Category', r.cat]]),
    (r.ins || []).length ? h('p', {}, r.ins.map(([n, role]) => role && role !== 'I' ? `${n} (${role})` : n).join(', ')) : h('p', { class: 'hint' }, 'Instructor not listed'),
    r.def ? h('p', { class: 'hint' }, r.def) : null,
    r.tut ? null : res ? h('details', {}, h('summary', {}, `Who can register: ${plural(res.length, 'rule')}`), h('div', { class: 'scroll' }, h('table', {},
      h('thead', {}, h('tr', {}, ['Rule', 'Programme', 'Department', 'Batch', 'Override'].map(x => h('th', { scope: 'col' }, x)))),
      h('tbody', {}, res.map(x => h('tr', {}, x.map(y => h('td', {}, y))))))))
      : h('p', { class: 'hint' }, 'Registration restrictions are not listed here. There may still be some, so check ASC.'));
}

function ruleCard(r, d, code) {
  const kind = r.rule || 'rule', programmes = r.prog === undefined ? null : d.lists[r.prog];
  return h('div', { class: 'panel' }, h('h3', {}, kind[0].toUpperCase() + kind.slice(1)),
    h('p', {}, r.courses ? linkCodes(r.courses, code) : 'No course named'),
    facts([['Applies to', r.dept], ['Instructor consent', r.consent], ['Discipline', r.disc]]),
    r.remark ? h('p', {}, linkCodes(r.remark, code)) : null,
    programmes ? h('details', {}, h('summary', {}, plural(programmes.length, 'programme')), h('p', {}, programmes.join(', '))) : null);
}

async function clashNote(code, d, box) {
  const others = shortlist.filter(x => x.code !== code && byCode.has(x.code));
  if (!(d.run || []).length || !others.length) return box.replaceChildren();
  const theirs = (await Promise.all(others.map(async x => chosenMeetings(x.code, await detail(x.code), x)))).flat();
  const { divs } = choices(d, {}), lines = [];
  for (const [div, rows] of divs) {
    const mine = meetingsOf(code, rows, ''), hits = [...new Set(theirs.filter(t => mine.some(m => collide(m, t))).map(label))];
    const name = divs.size > 1 && div ? `Section ${div}` : 'This course';
    if (!mine.length) lines.push(`${name} has no timings listed, so clashes cannot be checked.`);
    else if (hits.length) lines.push(`${name} clashes with ${hits.join(', ')} in your shortlist.`);
  }
  box.replaceChildren(lines.length ? h('div', { class: 'clashes' }, lines.map(l => h('p', {}, l))) : h('p', { class: 'hint' }, 'No clash with the timings in your shortlist.'));
}

async function showCourse(code) {
  const view = $('view-course'), c = byCode.get(code);
  const back = h('a', { class: 'back', href: filtersToHash() }, 'Back to courses');
  if (!c) return view.replaceChildren(back, h('h1', { tabindex: -1 }, code), h('p', {}, 'This course is not in the saved data. Check the code, or look it up on ASC.'));
  document.title = `${c.code} ${c.name}`;
  view.replaceChildren(back, h('h1', { tabindex: -1 }, c.name || c.code), h('p', { role: 'status' }, 'Loading details…'));
  let d;
  try { d = await detail(code); }
  catch { if (current === code) view.lastChild.replaceWith(failed(() => showCourse(code))); return; }
  if (current !== code) return;

  const note = h('div', { role: 'status' }), refresh = () => clashNote(code, d, note).catch(() => {});
  const run = d.run || [], main = run.filter(r => !r.tut), tuts = run.filter(r => r.tut), past = d.off || [];
  const ltp = [['L', d.L], ['T', d.T], ['P', d.P]].filter(x => x[1] !== undefined).map(x => x.join(' ')).join(', ') || 'not listed';
  const tutCards = h('div', { class: 'sections' }, tuts.map(r => runCard(r, d)));
  view.lastChild.remove();
  view.append(
    facts([['Code', c.code], ['Credits', c.credits ?? 'not listed'], ['L-T-P hours', ltp], ['Type', d.type],
      ['Length', c.len.map(x => LEN[x].toLowerCase()).join(' or ') || 'not listed'], ['Department', meta.depts[c.dept]]]),
    starButton(code, refresh), note,
    h('section', {}, h('h2', {}, semName(meta.year, meta.semester)),
      run.length ? null : h('p', {}, 'Not running this semester, according to the saved data.'),
      main.length ? h('div', { class: 'sections' }, main.map(r => runCard(r, d))) : null,
      !tuts.length ? null : main.length ? h('details', {}, h('summary', {}, plural(tuts.length, 'tutorial')), tutCards) : tutCards),
    h('section', {}, h('h2', {}, 'About'),
      h('p', { class: 'prose' }, d.desc || (d.has ? 'ASC has no description for this course.' : 'Details for this course were not collected.')),
      d.refs ? h('details', {}, h('summary', {}, 'References'), h('p', { class: 'prose' }, d.refs)) : null,
      d.upd ? h('p', { class: 'hint' }, `ASC's entry was last updated on ${d.upd}.`) : null),
    h('section', {}, h('h2', {}, 'Prerequisites and equivalents'),
      d.pre ? h('p', { class: 'prose' }, linkCodes(d.pre, code)) : null,
      d.rules ? h('div', { class: 'sections' }, d.rules.map(r => ruleCard(r, d, code)))
        : d.pre ? null : h('p', {}, 'None listed in the saved data. Check with the instructor if you are unsure.')),
    gradesSection(d, code),
    h('section', {}, h('h2', {}, 'Offerings by semester'),
      past.length ? h('table', {}, h('thead', {}, h('tr', {}, h('th', { scope: 'col' }, 'Semester'), h('th', { scope: 'col' }, 'Taught by'))),
        h('tbody', {}, past.map(([y, s, who]) => h('tr', {}, h('td', {}, semName(y, s)), h('td', {}, who.join(', ') || 'not listed')))))
        : h('p', {}, 'None listed.')));
  refresh();
}

/* ---------- Shortlist view ---------- */

async function showShortlist() {
  const view = $('view-shortlist'), title = h('h1', { tabindex: -1 }, 'Your shortlist');
  document.title = 'Your shortlist';
  if (!shortlist.length) return view.replaceChildren(title, h('p', {}, 'Nothing here yet. Press Shortlist beside a course and it appears on a weekly timetable, with any clashes marked.'), h('p', {}, h('a', { href: filtersToHash() }, 'Find courses')));
  let rows;
  try {
    rows = await Promise.all(shortlist.map(async item => {
      const c = byCode.get(item.code);
      return { item, c, d: c && await detail(item.code) };
    }));
  } catch { return view.replaceChildren(title, failed(showShortlist)); }
  if (current !== 'shortlist') return;

  const update = (item, set) => { Object.assign(item, set); saveShortlist(); return showShortlist(); };
  const meetings = rows.flatMap(({ item, c, d }) => c ? chosenMeetings(item.code, d, item) : []);
  const clashes = findClashes(meetings), unknown = [], open = [];
  const items = rows.map(({ item, c, d }) => {
    const remove = h('button', { type: 'button', class: 'plain', 'aria-label': `Remove ${item.code}`, onclick: async () => {
      shortlist = shortlist.filter(x => x !== item); saveShortlist(); await showShortlist(); view.querySelector('h1').focus();
    } }, 'Remove');
    const head = h('div', { class: 'row' }, h('strong', {}, c ? h('a', { href: courseUrl(item.code) }, `${item.code} ${c.name}`) : item.code), remove);
    if (!c) return h('li', { class: 'panel' }, head, h('p', { class: 'hint' }, 'No longer in the saved data.'));
    if (!d.run) return h('li', { class: 'panel' }, head, h('p', { class: 'hint' }, 'Not running this semester.'));
    const { divs, div, tuts, tut } = choices(d, item), chosen = divs.get(div);
    if (!chosen.some(r => (r.meet || []).length)) unknown.push(item.code);
    if (tuts.length && !tut) open.push(item.code);
    const id = 'pick-' + squash(item.code);
    const pick = (what, value, options, set) => h('label', {}, what, h('select', { id: `${id}-${what}`, onchange: async e => {
      const key = e.target.id; await update(item, set(e.target.value)); $(key)?.focus();
    } }, options.map(([v, text]) => h('option', { value: v, selected: v === value }, text))));
    return h('li', { class: 'panel' }, head,
      h('p', { class: 'hint' }, [c.credits === null ? 'credits not listed' : plural(c.credits, 'credit'), ...new Set(chosen.map(r => r.slot).filter(Boolean).map(s => 'slot ' + s)), partText(chosen[0].dur).toLowerCase()].filter(Boolean).join(', ')),
      divs.size > 1 ? pick('Section', div, [...divs].map(([k, r]) => [k, `${k || 'Unnamed'}: ${whenText(r.flatMap(x => x.meet || [])) || 'no timings listed'}`]), v => ({ div: v, tut: undefined }))
        : h('p', { class: 'num' }, whenText(chosen.flatMap(r => r.meet || [])) || 'No timings listed'),
      chosen.length > 1 ? h('p', { class: 'hint' }, `ASC lists ${chosen.length} timetable rows for this ${div ? 'section' : 'course'} without saying how they differ. All are shown, but you may need only one, so some clashes may not apply.`) : null,
      tuts.length > 1 ? pick('Tutorial', tut ? tutKey(tut) : '', [['', 'Not chosen yet'], ...tuts.map(r => [tutKey(r), `${whenText(r.meet) || 'no timings listed'}${r.venue ? ', ' + room(r.venue) : ''}`])], v => ({ tut: v }))
        : tut ? h('p', { class: 'num' }, `Tutorial: ${whenText(tut.meet) || 'no timings listed'}`) : null);
  });

  const running = rows.filter(r => r.d && r.d.run), credits = running.reduce((a, r) => a + (r.c.credits || 0), 0), blank = running.filter(r => r.c.credits === null).length;
  const caveats = [unknown.length ? `No timings are listed for ${unknown.join(', ')}, so clashes with ${unknown.length > 1 ? 'them' : 'it'} cannot be checked.` : null,
    open.length ? `Choose a tutorial for ${open.join(', ')} to check it too.` : null].filter(Boolean).map(t => h('p', {}, t));
  const blocks = meetings.map(m => ({ day: m.day, start: m.start, end: m.end, el: h('a', { class: m.clash ? 'tt-block clash' : 'tt-block', href: courseUrl(m.code), title: `${label(m)}, ${m.day} ${m.start}–${m.end}${m.venue ? ', ' + m.venue : ''}${m.clash ? ', clashes' : ''}` },
    m.code, m.kind ? h('small', {}, 'Tutorial') : null, m.part ? h('small', {}, m.part === 1 ? '1st half' : '2nd half') : null, m.clash ? h('small', {}, 'Clash') : null) }));
  const y = scrollY;
  view.replaceChildren(title,
    h('p', {}, `${plural(shortlist.length, 'course')}, ${plural(credits, 'credit')} running in ${semName(meta.year, meta.semester)}${blank ? ` (${blank} without listed credits)` : ''}.`),
    h('div', { role: 'status', class: clashes.length ? 'clashes' : 'clear-ok' },
      clashes.length ? [h('h2', {}, plural(clashes.length, 'clash', 'clashes')), h('ul', {}, clashes.map(c => h('li', {}, `${c.names}: ${c.when}`)))]
        : meetings.length ? h('p', {}, h('strong', {}, 'No clashes'), ' between the listed timings.') : h('p', {}, 'There are no listed timings to compare.'), caveats),
    h('div', { class: 'two' }, h('ul', { class: 'items' }, items), h('div', {}, timetable(blocks, 54))));
  scrollTo(0, y);
}

/* ---------- Start and routing ---------- */

function failed(retry) {
  return h('p', { class: 'message', role: 'alert' }, 'The course data did not load. Check your connection, then ',
    h('button', { type: 'button', class: 'plain', onclick: retry }, 'try again'), '.');
}

let current = null, listScroll = 0;
async function route(first) {
  const hash = location.hash, course = hash.match(/^#\/c\/([^?]+)(?:\?(.*))?$/);
  if (hash === '#main') return $('main').focus();
  const wasList = current === 'list';
  let code = '';
  if (course) try { code = decodeURIComponent(course[1]); } catch { code = course[1]; }
  current = course ? code : hash.startsWith('#/shortlist') ? 'shortlist' : 'list';
  $('view-list').hidden = current !== 'list'; $('view-course').hidden = !course; $('view-shortlist').hidden = current !== 'shortlist';
  for (const [id, on] of [['nav-courses', current === 'list'], ['nav-shortlist', current === 'shortlist']])
    on ? $(id).setAttribute('aria-current', 'page') : $(id).removeAttribute('aria-current');
  hideTip();
  if (current === 'list') {
    document.title = 'IIT Bombay course picker';
    const sems = filters.sems;
    filtersFromHash(hash.split('?')[1] || '');
    if (semsChangedOnCourse) { filters.sems = sems; history.replaceState(null, '', filtersToHash()); applyTerms(); semsChangedOnCourse = false; }
    const keep = shown; syncControls(); renderResults();
    if (!wasList && keep > PAGE) { shown = keep; renderResults(false); }
    if (!wasList && !first) scrollTo(0, listScroll);
    return;
  }
  if (course) {
    /* Semesters changed on a course page stay in force until the list has taken them over. */
    if (!semsChangedOnCourse) filters.sems = cleanTerms(new URLSearchParams(course[2]).get('sem'));
    history.replaceState(null, '', courseUrl(code)); applyTerms();
  }
  scrollTo(0, 0);
  await (course ? showCourse(code) : showShortlist());
  if (!first) (course ? $('view-course') : $('view-shortlist')).querySelector('h1')?.focus({ preventScroll: true });
}

function hideTip() { $('tip').hidden = true; }
function showTip(e) {
  const bar = e.target.closest?.('[data-tip]');
  if (!bar) return hideTip();
  const tip = $('tip'); tip.textContent = bar.dataset.tip; tip.hidden = false;
  tip.style.left = Math.max(8, Math.min(e.clientX + 12, innerWidth - tip.offsetWidth - 8)) + 'px';
  tip.style.top = Math.max(8, e.clientY - tip.offsetHeight - 10) + 'px';
}

async function start() {
  history.scrollRestoration = 'manual';
  $('loading').hidden = false;
  try { await loadIndex(); }
  catch { $('loading').replaceChildren(failed(() => { $('loading').textContent = 'Loading courses…'; start(); })); return; }
  $('loading').hidden = true;
  readShortlist(); showCount(); setUpList();
  $('term').textContent = semName(meta.year, meta.semester);
  $('notice').textContent = meta.notice;
  $('data-date').textContent = 'Data saved from ASC ' + (meta.saved_from.slice(0, 10) === meta.saved_to.slice(0, 10) ? `on ${meta.saved_to}.` : `between ${meta.saved_from} and ${meta.saved_to}.`);
  addEventListener('hashchange', () => route());
  addEventListener('scroll', () => { if (current === 'list') listScroll = scrollY; }, { passive: true });
  addEventListener('storage', e => { if (e.key === KEY) { readShortlist(); showCount(); route(true); } });
  document.addEventListener('pointermove', showTip);
  document.addEventListener('pointerdown', showTip);
  await route(true);
}
start();
