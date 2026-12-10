<p align="center">
  <a href="https://www.sinnon.net"><img src=".github/logo.svg" width="84" height="84" alt="SINNON.NET AGI"></a>
</p>

<h1 align="center">Data Desk</h1>

<p align="center"><b>Your own data analyst: drop in a spreadsheet, CSV, JSON or SQLite file and get exact answers, profiles, clean tables, charts and exports, without a BI licence and without anything leaving your PC.</b></p>

<p align="center">
  <a href="../../actions/workflows/ci.yml"><img src="../../actions/workflows/ci.yml/badge.svg" alt="Tests"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT license"></a>
  <a href="https://www.sinnon.net"><img src="https://img.shields.io/badge/for-SINNON.NET%20AGI-1f5fbf?logo=data:image/svg%2bxml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyNiAyNiI+PGRlZnM+PHJhZGlhbEdyYWRpZW50IGlkPSJjb3JlIiBjeD0iNTAlIiBjeT0iNTAlIiByPSI1MCUiPjxzdG9wIG9mZnNldD0iMCIgc3RvcC1jb2xvcj0iI2ZmZmZmZiIvPjxzdG9wIG9mZnNldD0iLjM1IiBzdG9wLWNvbG9yPSIjOWZkMGZmIi8+PHN0b3Agb2Zmc2V0PSIxIiBzdG9wLWNvbG9yPSIjNGQ5ZmZmIiBzdG9wLW9wYWNpdHk9IjAiLz48L3JhZGlhbEdyYWRpZW50PjwvZGVmcz48cGF0aCBmaWxsPSIjZTlmMWZmIiBzdHJva2U9IiMwMDAwMDAzZCIgc3Ryb2tlLXdpZHRoPSIuMzUiIHN0cm9rZS1saW5lam9pbj0icm91bmQiIGQ9Ik0xMyAuMyAyNCA2LjY1IDEzIDEzIDIgNi42NVoiLz48cGF0aCBmaWxsPSIjMGExNDI2IiBkPSJNMiAxOS4zNSAxMyAyNS43IDEzIDEzIDIgNi42NVoiLz48cGF0aCBmaWxsPSIjMWY1ZmJmIiBkPSJNMjQgMTkuMzUgMTMgMjUuNyAxMyAxMyAyNCA2LjY1WiIvPjxwYXRoIGZpbGw9Im5vbmUiIHN0cm9rZT0iIzRkOWZmZiIgc3Ryb2tlLXdpZHRoPSIuNyIgZD0iTTQuMiA5LjZ2Ni44TTYuNiAxMXY2LjhNOC45IDEyLjR2Ni44TTE3LjEgMTIuNHY2LjhNMTkuNCAxMXY2LjhNMjEuOCA5LjZ2Ni44IiBvcGFjaXR5PSIuNTUiLz48Y2lyY2xlIGN4PSIxMyIgY3k9IjEzIiByPSI1IiBmaWxsPSJ1cmwoI2NvcmUpIi8+PGNpcmNsZSBjeD0iMTMiIGN5PSIxMyIgcj0iMS42IiBmaWxsPSIjZmZmIi8+PC9zdmc+Cg==" alt="For SINNON.NET AGI"></a>
</p>

<p align="center">
  <a href="https://www.sinnon.net"><b>sinnon.net</b></a> ·
  <a href="https://www.sinnon.net/support">Request a module or a feature</a> ·
  <a href="https://www.sinnon.net/support">Something does not work</a>
</p>

<p align="center">
  <img src="docs/screenshot.png" width="900" alt="Profile of 2,400 shop orders: every column at a glance, with the things worth a look flagged">
</p>

<p align="center">
  <img src="docs/sql.png" width="900" alt="A SQL question, its answer and its chart">
</p>

## What it does for you

- **Exact numbers, not guesses.** Your files become SQL tables on your PC, so
  "revenue by region last quarter" is computed over every row, not estimated
  from the part of a spreadsheet that fitted into a chat.
- **Messy files just load.** Semicolons or tabs, `1.234,50 €`, `12%`,
  `05.01.2024`, Windows-1252 text, title rows above the table, two-row merged
  Excel headers, nested JSON: Data Desk works them out. Values that do not fit
  a column are kept as they were and counted, never silently dropped.
- **See what is wrong before it bites.** A profile of every column: empty
  values, duplicates written two ways, stray spaces, outliers, mixed types.
- **Clean without fear.** Trim, dedupe, fill gaps, rename, cast, split,
  standardise dates into a new table. Your file is never changed.
- **Pivots, charts, exports.** Pivot tables in one call, clean SVG charts
  (bar, line, scatter, pie, histogram), and CSV/Excel/JSON files of any result.
- **A page to work in.** Drag files in, browse and sort a fast grid, read the
  profile with mini histograms, write SQL and press **Chart this**.

## Try it

Ask your AGI:

- "Load `C:\Users\me\Downloads\orders.xlsx` and tell me the top 5 products by revenue per month."
- "Profile the orders table and clean what looks wrong."
- "Make a line chart of weekly sign-ups from signups.csv and export the numbers to Excel."

## Tools

| Tool | What it does |
|---|---|
| `load_file` | Loads a file or a folder (CSV/TSV, XLSX, JSON, NDJSON, SQLite) into tables, with types; big files run as a job with progress. |
| `list_tables` | The tables with row and column counts, sources and column types. |
| `profile_table` | Per column: type, empty, distinct, min/max/mean/median, top values, and what looks suspicious. |
| `query_data` | One read-only SQL query; a compact table with "showing N of M" and how to page. |
| `make_pivot` | Rows × columns pivot of one value (sum, avg, count, min, max, median, count_distinct), optionally saved as a table. |
| `clean_table` | Trim, dedupe, fill/drop empty values, rename, cast, split, standardise dates, drop columns, into a new table. |
| `create_chart` | A bar, line, scatter, pie or histogram chart as an SVG file. |
| `export_table` | A table or query result to CSV, XLSX or JSON in your work folder. |
| `forget_table` | Removes tables from the workspace (your files stay). |
| `get_job`, `cancel_job` | Follow or stop a long load or export. |

SQL extras: `median`, `percentile(x, p)`, `stdev`, `variance`, `mode`,
`REGEXP`, `regexp_replace`, `year`/`month`/`day`/`quarter`/`week`/`weekday`/`month_start`,
`date_diff(a, b, unit)`, `to_date(text, format)`.

## Settings

| Setting | Default | What it changes |
|---|---|---|
| Rows per answer | 50 | Rows a query answer shows before it says how to see more. |
| Query time limit | 20 s | A longer query is stopped. |
| Decimal mark | auto | `dot` (1,234.56), `comma` (1.234,56) or detect per column. |
| Date order | auto | How `03/04/2025` is read when the data does not say. |

## Events

| Event | When |
|---|---|
| `dataset_loaded` | A table was loaded (key: the table, name: the file, text: its size). Automations start on `agi.data_desk.dataset_loaded`. |

## Privacy

Everything stays on your PC. The workspace is one SQLite file in the module's
data folder; files dropped on the page are kept there too (under `uploads`).
Charts and exports go to your work folder. Your source files are only read.
Nothing is sent anywhere except the `dataset_loaded` event to your own AGI.
Queries are read-only: the workspace refuses writes, `ATTACH` and settings
changes from `query_data`.

## Layout

```
main.py              composition root: build(cfg) wires workspace, tools, jobs and page
module.json          id, run, ui, settings, events
kit/                 the module kit (a copy; not edited)
app/
  values.py          numbers, booleans and dates as people write them
  infer.py           column types and conversion (keeps and counts what does not parse)
  sources.py         CSV/TSV, JSON, NDJSON and XLSX sheets as row streams
  xlsx.py            .xlsx reading with zipfile + XML (shared strings, styles, merges)
  loader.py          staging, header/title detection, typed tables; SQLite copy
  workspace.py       the SQLite workspace, its read-only authorizer and time limit
  sqlfuncs.py        median, percentile, stdev, regexp, date helpers
  query.py           read-only queries with paging and totals
  profile.py         column profiles and flags
  pivot.py           pivot tables in SQL
  clean.py           cleaning operations into a new table
  charts.py          SVG charts written by hand
  export.py          CSV, JSON and XLSX writers
  desk.py            what tools and the page share
  routes.py          the page's JSON routes
  tools/             one file per tool
ui/app.js, app.css   the page
tests/               unittest, fixtures built on the fly (incl. a multi-sheet XLSX)
```

## Tests

```
python -m unittest -v
agi module check .
```

Standard library only; no network.

## License

MIT, see `LICENSE`.
