# Auto-Google-Form-Response-Generator

A generic, reusable Google Form auto-filler. It reads responses from a CSV
or XLSX file and submits them to any Google Form — one file row becomes one
form submission.

It is not tied to any specific form. Clone the repository, add your own
data file, set `FORM_URL`, and run it.

## Contents

- [Requirements](#requirements)
- [Quick Start](#quick-start)
- [Configuration](#configuration)
- [Data Format](#data-format)
- [Usage](#usage)
- [Required and Optional Questions](#required-and-optional-questions)
- [Error Handling](#error-handling)
- [Project Structure](#project-structure)
- [Development](#development)
- [Troubleshooting](#troubleshooting)
- [Limitations](#limitations)

## Requirements

- Python 3.10 or later
- Google Chrome
- Python packages listed in `requirements.txt`
  (Selenium, pandas, openpyxl)

## Quick Start

1. Clone the repository and enter the project folder:

   ```bash
   git clone <repository-url>
   cd Auto-Google-Form-Response-
   ```

2. Install the dependencies:

   ```bash
   pip install -r requirements.txt
   ```

3. Add your data file (CSV or XLSX) next to `main.py`. See
   [Data Format](#data-format) for the required layout.

4. Open `main.py` and set `FORM_URL` to your form's shareable URL.
   Adjust the other settings as needed — see
   [Configuration](#configuration).

5. Verify the setup with a dry run (nothing is submitted):

   ```bash
   python main.py --dry 1
   ```

6. Submit for real, starting with one row:

   ```bash
   python main.py 1
   ```

   Then run without a number to process all rows.

## Configuration

All settings are at the top of `main.py`:

| Setting      | Default     | Description                                      |
|--------------|-------------|--------------------------------------------------|
| `FORM_URL`   | —           | Shareable URL of your Google Form (required)     |
| `EXCEL_FILE` | `data.csv`  | CSV or XLSX data file                            |
| `SHEET_NAME` | `None`      | Worksheet for `.xlsx`; `None` = first sheet      |
| `HEADLESS`   | `False`     | `True` hides the browser window                  |
| `PAUSE`      | `0.8`       | Seconds to wait after each page turn             |
| `MAX_PAGES`  | `10`        | Maximum pages filled per row (safety limit)     |

## Data Format

One row per respondent. The first row contains the column headers; every
following row is one submission.

### Headers

Use your form's exact question text as each header. Matching is
forgiving — headers and questions are normalized (lowercase, `*` and
punctuation removed) before comparison, with a fuzzy match as a fallback.
If a header still cannot be matched, map it explicitly:

```python
MANUAL_MAP = {"Age": "Age Group"}   # form question -> CSV column
```

An `S.No` / `Sno` first column is ignored automatically.

### Values

| Field type             | Value to write                                              |
|------------------------|-------------------------------------------------------------|
| Text                   | The answer exactly as it should appear                     |
| Multiple choice        | The option label, e.g. `Yes`, `Motorcycle(Bike)`           |
| Checkboxes (several)   | Labels joined with `;`, e.g. `Bike; Scooter`               |
| "Other:" write-in      | `Other: ` plus the text, e.g. `Other: Ather`               |
| Optional, no data      | `N/A`, `no`, or an empty cell                              |
| Required, no data      | Not allowed — the row is skipped (see below)               |

> **Note on `no`:** on choice questions, `no` first matches a real `No`
> option if the form has one (e.g. Yes/No questions). It only means
> "no data" when no option matches. On text questions, `no` always
> means "no data" — write `No comments` for a literal text answer.

### Example

`data.csv` (also provided as `data.xlsx`, sheet `Responses`):

```csv
Name of the respondent,Age Group,Do you own a two-wheeler,Preferred model,Comments
Kavitha Devi,20-30,Yes,Motorcycle(Bike),Likes speed
Priya Lakshmi,Above 50 years,no,N/A,No comments
```

In row 2, `no` selects the **No** option, `N/A` leaves the optional
*Preferred model* blank, and `No comments` is entered as text.

For XLSX, set `EXCEL_FILE = "data.xlsx"` and `SHEET_NAME = "Responses"`.

## Usage

```bash
python main.py --dry 1   # fill 1 row, do not submit
python main.py --dry     # dry-run all rows
python main.py 1         # submit 1 row
python main.py           # submit all rows
```

Always dry-run first with a new form or data file. Delete any test
submissions afterwards in Google Forms under
`Responses → ⋮ More actions → Delete all responses`.

## Required and Optional Questions

Required questions are detected from the form itself: Google Forms marks
them with `*`. To override this per question, list normalized titles
(lowercase, punctuation removed) in `main.py`:

```python
REQUIRED_QUESTIONS = {"name of the respondent", "email address"}
OPTIONAL_QUESTIONS = {"preferred model", "comments"}
```

Precedence, in order:

1. Listed in `REQUIRED_QUESTIONS` → required.
2. Listed in `OPTIONAL_QUESTIONS` → optional (even if the form shows `*`).
3. Listed in neither → the form decides (`*` = required).

If a required question has no value (`N/A` / `no` / empty / no matching
column or option), that row is logged with the reason and skipped. The
script never clicks Next or Submit for such a row, so it cannot stall or
loop on form validation.

## Error Handling

Each row gets exactly one attempt:

- **Missing required data** — row logged and skipped; the next row runs.
- **Optional `N/A` / `no` / empty** — question left blank, processing continues.
- **Missing or unreadable data file** — exits immediately with a clear
  message; no browser is opened.
- **No matching column or option** — logged with the form's actual options.
- **Page does not advance, button missing, or no confirmation after
  Submit** — logged; the row is abandoned.

Exit codes: `0` success, `1` at least one row failed or bad data file,
`2` invalid arguments or missing `FORM_URL`.

## Project Structure

```
main.py            Auto-filler (configuration at the top of the file)
data.csv           Sample data — replace with your own
data.xlsx          Same sample data in Excel (sheet "Responses")
requirements.txt   Python dependencies
test_main.py       Unit tests (no browser required)
```

## Development

Run the unit tests with:

```bash
python -m unittest test_main -v
```

The tests cover header matching, required/optional resolution, the
`N/A`/`no` convention, "Other:" write-ins, multi-select checkboxes,
dry-run behaviour, and missing-required row abandonment.

## Troubleshooting

- **"Data file not found"** — check `EXCEL_FILE` and that the file sits
  next to `main.py`.
- **"Could not start Chrome"** — install Google Chrome. Selenium Manager
  downloads the matching driver on first run (internet required once).
- **Repeated "no column for question" warnings** — headers do not match
  the form's question text. Copy the exact titles, or use `MANUAL_MAP`.
- **"option not found" warnings** — the cell value is not one of the
  form's option labels. The log prints the valid options; copy them
  exactly (separate multiple checkbox labels with `;`).
- **Row stuck after Next / no confirmation after Submit** — a required
  question is empty or invalid for that row; the log names it. Fix the
  cell, or mark the question optional if `N/A` is legitimate for it.

## Limitations

- Supported: multiple choice, checkboxes, short and paragraph text, and
  "Other:" write-ins.
- Not supported: dropdowns, date/time pickers, file uploads, CAPTCHA or
  email-verification flows, and branching beyond page navigation.
- Forms with more than `MAX_PAGES` pages are aborted per row; raise
  `MAX_PAGES` if your form is longer.
- Only submit responses you are authorised to submit.
