# Auto-Google-Form-Response-

# Google Form Auto-Filler — Generic Template

A reusable, generic Google Form auto-filler that works with **any** Google Form.
It reads data from a CSV or XLSX file and fills the form accordingly — one row
of the file becomes one form submission.

This is **NOT** tied to any specific form or the sample files in this
repository. Clone it, place your own CSV/XLSX data next to `main.py`, set
`FORM_URL`, and use it out of the box.

## Project structure

```
main.py            # the auto-filler (all settings are at the top)
data.csv           # sample data (replace with your own; headers must match your form)
data.xlsx          # the same sample data as Excel (sheet "Responses")
requirements.txt   # selenium, pandas, openpyxl
test_main.py       # unit tests for the matching / required-field / dry-run logic
```

---

## Setup

1. Install Python 3.10+ and Google Chrome.

2. Install the required Python packages:

   ```bash
   pip install -r requirements.txt
   # equivalent to: pip install selenium pandas openpyxl
   ```

   `openpyxl` is only needed for `.xlsx` files; `selenium` drives Chrome
   (Selenium Manager downloads the matching ChromeDriver automatically).

3. Edit the **settings** at the top of `main.py`:

   | Setting        | Meaning                                                                  |
   |----------------|--------------------------------------------------------------------------|
   | `FORM_URL`     | Your Google Form's shareable URL (required)                              |
   | `EXCEL_FILE`   | Your CSV or XLSX file name/path (default `"data.csv"`)                 |
   | `SHEET_NAME`   | Worksheet name for `.xlsx`; `None` = first sheet (ignored for CSV)   |
   | `HEADLESS`     | `True` to run without showing a browser window                       |
   | `PAUSE`        | Seconds to wait after page turns                                     |
   | `MAX_PAGES`    | Safety cap on pages filled per row (default 10)                      |

---

## CSV / XLSX Format

The data file should have **one row per respondent**, with column headers
matching Google Form question titles (or close enough to match after
normalization).

### Column headers (first row)

- Each header should be the **question text** as it appears on your Google
  Form. The script normalizes headers (lowercase, remove `*`, strip special
  characters) before matching, so `Age Group`, `age group?` and `Age group *`
  all match the same question. A fuzzy match (85% similarity) is tried if
  there is no exact normalized match.
- If a header genuinely cannot match, add an entry to `MANUAL_MAP` in
  `main.py`: `{form question text: CSV column header}`.
- An `S.No` / `Sno` first column is ignored automatically.

Example header row:

```
Name of the respondent,Age Group,Do you own a two-wheeler,Preferred model
```

### Data values per row

| Value type                  | How to write it                                                                 |
|-----------------------------|---------------------------------------------------------------------------------|
| Normal text answer          | Type the exact answer as it should appear on the form                          |
| Multiple-choice / radio     | Type the **label text** of the option (e.g. `"Yes"`, `"Motorcycle(Bike)"`)     |
| Checkbox (one)              | Type the label text of the desired option                                      |
| Checkboxes (several)        | Join labels with `;` — e.g. `"Bike; Scooter"` (commas are CSV delimiters)     |
| "Other:" write-in           | Prepend with `"Other: "` (e.g. `"Other: Ather"`)                               |
| **Optional – no data**      | Write exactly `"N/A"`, `"no"`, or leave the cell **empty**                     |
| **Required – no data**      | Must **not** be `"N/A"`, `"no"`, or empty — otherwise the row is skipped       |

### The `"N/A"` / `"no"` convention for optional columns

If a column is **not required** and a respondent has no data for it, write:

```
N/A     or     no
```

(case-insensitive; empty cells count the same way). The script skips that
question gracefully, leaving the field blank/unselected.

One nuance: on a **choice** question (radio/checkbox), `"no"` is matched
against the form's options **first**. If the form has a `No` option (e.g.
*"Do you own a two-wheeler?" → Yes/No*), `"no"` selects it — it is treated
as "no data" only when no option matches. On **text** questions, `"no"`
always means "no data" (write a longer answer such as `"No comments"` —
which is not equal to `"no"` — if you meant it as literal text).

Examples:

```
Do you prefer an electric two-wheeler?   N/A     (optional, no data → skipped)
Do you currently own a two-wheeler?      no      (Yes/No question → clicks "No")
Comments                                 no      (optional text → left blank)
```

### Required questions must have a value

If a question is **required** (marked `*` on the Google Form, or listed in
`REQUIRED_QUESTIONS` — see below), its CSV cell must contain a real answer
(anything other than `"N/A"`, `"no"`, or empty, and for choice questions a
label that exists on the form). If it doesn't, **that row is skipped once,
with a logged reason, and execution moves to the next row.** The script
never clicks Next/Submit for such a row, so it can never get stuck looping
on Google's validation — see [Error Handling](#error-handling-safe-no-infinite-loops).

### Full example CSV (two respondents)

```
Name of the respondent,Age Group,Do you own a two-wheeler,Preferred model,Comments
Kavitha Devi,20-30,Yes,Motorcycle(Bike),Likes speed
Priya Lakshmi,Above 50 years,no,N/A,No comments
```

Row 2 explained:

- `no` for *"Do you own a two-wheeler?"* clicks the **No** radio option.
- `N/A` for the optional *Preferred model* is treated as "no data" and skipped.
- `No comments` is a real free-text entry (it is not equal to `"no"`).

### Full example XLSX

`data.xlsx` in this repo contains exactly the table above, on a sheet named
`"Responses"`. To use your own `.xlsx`, set:

```python
EXCEL_FILE = "data.xlsx"
SHEET_NAME = "Responses"   # or None for the first sheet
```

---

## Error Handling (Safe, No Infinite Loops)

The script makes **at most one attempt per row and at most `MAX_PAGES`
page-turns per row**. Every failure path logs the reason, marks the row as
not submitted, and moves on:

| Situation                                    | Script Behavior                                                                                  |
|----------------------------------------------|--------------------------------------------------------------------------------------------------|
| **Missing required field in CSV**            | Logs the question, marks the row not submitted, **does not click Next/Submit**, moves to the next row |
| **Optional field has "N/A", "no", or empty** | Skips that question gracefully; the field stays blank/unselected                                 |
| **Bad/missing file, bad sheet, wrong extension** | Exits immediately with a clear message (no browser is opened)                                |
| **No CSV column matches a form question**    | Logs `"no column for question: …"` and skips the question; if that question is required, the row is skipped |
| **Option label not found on the form**       | Logs the value and the form's actual options; if required, the row is skipped                    |
| **Stale element reference**                  | Caught per-question, logged, and that question is skipped                                        |
| **Next/Submit button missing**               | Logs it and abandons the row (no looping)                                                        |
| **Page doesn't advance after Next**          | Logs `"stuck after Next"` and abandons the row                                                   |
| **Submit clicked but no confirmation**       | Logs `"Submit clicked but no confirmation (a required question is probably empty)"` and moves on |
| **More than `MAX_PAGES` pages**              | Logs it and abandons the row                                                                     |
| **Dry run**                                  | Fills every page but never clicks Submit; prints what happened per row                           |

**Key guarantee:** the script will **never** enter an infinite loop when a
required field is missing. A row with missing required data is attempted
once, logged, and skipped.

Exit codes: `0` = everything submitted (or dry-run OK), `1` = at least one
row failed / bad data file, `2` = bad command-line arguments or `FORM_URL`
not set.

---

## Usage

### Dry run (safe check, no submission)

Fills the form for N rows but does **not** press Submit. Use this first to
verify your CSV/XLSX data and the form-filling behaviour:

```bash
python main.py --dry 1    # fill 1 row, don't submit
python main.py --dry      # dry-run all rows
```

### Live submission

```bash
python main.py 1          # submit the first row
python main.py 2          # submit the first 2 rows
python main.py            # submit all rows
```

Start with `--dry 1`, then live `1`, then increase the count as confidence
grows. After any test submissions, delete them in Google Forms:
`Responses → ⋮ More actions → Delete all responses`.

---

## Configuring Required vs Optional Questions

By default the script detects required questions from the Google Form
itself: Google Forms append `*` to required question titles, and those
questions are treated as required.

For fine-grained control, list **normalized** question titles (lowercase,
punctuation/`*` removed) at the top of `main.py`:

```python
REQUIRED_QUESTIONS = {
    "name of the respondent",
    "email address",
}

OPTIONAL_QUESTIONS = {
    "preferred model",
    "comments",
}
```

Resolution order for each question:

1. In `REQUIRED_QUESTIONS` → **required** (wins over everything, including
   `OPTIONAL_QUESTIONS`).
2. Else in `OPTIONAL_QUESTIONS` → **optional** (wins over the form's `*` —
   use this to make a `*` question optional for rows that legitimately
   have no data).
3. Else → fall back to the form: `*` means required, no `*` means optional.
   (With both sets empty — the default — every question is decided this way.)

---

## Cloning & Using from GitHub

1. **Clone the repository:**

   ```bash
   git clone <repository-url>
   cd Auto-Google-Form-Response-
   pip install -r requirements.txt
   ```

2. **Place your data file** (CSV or XLSX) in the same folder as `main.py`.
   - Headers must match your form's question titles (after normalization).
   - Use `"N/A"` / `"no"` / empty for optional columns with no data.
   - Required columns must have real values on every row you submit.
   - Don't commit real respondent data to Git — consider a `.gitignore`
     entry for your personal data file.

3. **Edit `main.py`** (as needed): set `FORM_URL`, `EXCEL_FILE`,
   `SHEET_NAME`, `HEADLESS`, `PAUSE`; optionally fill `REQUIRED_QUESTIONS`
   / `OPTIONAL_QUESTIONS` / `MANUAL_MAP`.

4. **Test with a dry run:**

   ```bash
   python main.py --dry 1
   ```

   Check the per-row log lines: questions matched, `N/A`/`no` handling,
   required fields present, and (in dry mode) that the final page is
   reached without Submit being pressed.

5. **Submit live:** `python main.py 1`, then `python main.py` when confident.

---

## Tests

The matching/required/dry-run logic is covered by unit tests that use fake
form elements (no browser, no network):

```bash
python -m unittest test_main -v
```

## Troubleshooting

- **`Data file not found`** — check `EXCEL_FILE` spelling and that the file
  sits next to `main.py` (paths relative to where you run the command work too).
- **`Could not start Chrome`** — install Google Chrome; on first run
  Selenium Manager downloads the matching ChromeDriver (needs internet once).
- **Many `"no column for question"` warnings** — your headers don't match
  the form's question text. Copy the exact question titles, or use
  `MANUAL_MAP`. Run `--dry 1` and compare warning titles against your header row.
- **`option not found`** warnings — the cell value isn't one of the form's
  option labels. The log prints the form's actual options; copy them exactly
  (for checkboxes with several answers, separate labels with `;`).
- **Rows stuck after Next / Submit with no confirmation** — a required
  question is empty or invalid for that row; the log names it. Fix the CSV
  cell (or mark the question optional via `OPTIONAL_QUESTIONS` if `N/A` is
  legitimate for it).

## Notes & Limitations

- Supported question types: multiple choice (radio, incl. scales with radio
  options), checkboxes (single or `;`-separated multiples), short-answer and
  paragraph text, and the "Other:" write-in.
- Not supported: dropdowns, date/time pickers, file uploads, linear-scale
  widgets rendered differently, email-verification/CAPTCHA flows, and
  branching logic beyond page navigation. Forms with custom HTML may need
  `MANUAL_MAP` or selector tweaks.
- Forms longer than `MAX_PAGES` (default 10) pages are aborted per row with
  a clear log line — raise `MAX_PAGES` if your form is longer.
- Always test with `--dry` first, especially on a new form or data file.
- Filling forms programmatically may violate a form owner's expectations —
  only submit responses you are authorised to submit.
