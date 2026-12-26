"""
Google Form Auto-Filler - Generic Template

A reusable, generic Google Form auto-filler that works with ANY Google Form.
Reads data from a CSV or XLSX file and fills the form accordingly.

This is NOT tied to any specific form or data file in this repository.
Clone it from GitHub, drop in your own CSV/XLSX data, set FORM_URL, and go.

Setup:
    pip install -r requirements.txt
    # or: pip install selenium pandas openpyxl

CSV/XLSX format (documented in full in README.md):
    - First row = column headers matching the Google Form question titles
      (matched after normalization: lowercase, '*' and punctuation removed).
    - Each subsequent row = one respondent's answers.
    - Text answers        -> type the answer as-is.
    - Radio / checkbox    -> type the option's label text (e.g. "Yes").
    - Checkboxes (multi)  -> join labels with ";"  e.g. "Bike; Scooter".
    - "Other:" write-in   -> "Other: Ather".
    - Optional, no data   -> "N/A", "no", or an empty cell.
    - Required, no data   -> not allowed: the row is skipped (never loops).

Usage:
    python main.py --dry 1     fill 1 row through all pages, DON'T submit
    python main.py --dry       dry-run all rows
    python main.py 2           submit the first 2 rows
    python main.py             submit all rows

Error handling (safe, no infinite loops):
    - At most ONE attempt per row, and at most MAX_PAGES page turns per row.
    - If a required question has no column / no value / no matching option,
      the row is logged, marked not submitted, and abandoned immediately -
      Next/Submit is never clicked for that row, so it cannot get stuck.
    - Optional questions with "N/A" / "no" / empty are skipped gracefully.
    - A missing/bad data file exits at once with a clear message.
"""

import difflib
import re
import sys
import time
from pathlib import Path

import pandas as pd
from selenium import webdriver
from selenium.common.exceptions import StaleElementReferenceException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

# ---------------- Settings ----------------
# Google Form to fill. Replace the URL below with your form's shareable URL.
FORM_URL = "https://docs.google.com/forms/d/e/1FAIpQLSf1el8vte1Jq4eN0PNdy6SXNL7E-0geWKxIl_oPFvSnCcQR_A/viewform"

EXCEL_FILE = "data.csv"   # CSV or XLSX data file, located next to main.py
SHEET_NAME = None         # Worksheet for .xlsx (None = first sheet, or CSV)
HEADLESS = False          # True = run without showing the browser window
PAUSE = 0.8               # Seconds to wait after each page turn
MAX_PAGES = 10            # Maximum pages filled per row (safety limit)

# Optional explicit required/optional control, using normalized question
# titles (lowercase, punctuation removed; see norm() below):
#   * in REQUIRED_QUESTIONS  -> always required
#   * in OPTIONAL_QUESTIONS  -> always optional (even if the form has '*')
#   * in neither             -> fall back to the form itself ('*' = required)
#   * in both                -> REQUIRED wins
# Leave both empty (default) to rely entirely on the form's '*' markers.
REQUIRED_QUESTIONS = set()
OPTIONAL_QUESTIONS = set()

# Optional escape hatch when a CSV header cannot be matched to a form
# question by text:  {form question text: CSV column header}
# Example: MANUAL_MAP = {"Age": "Age Group"}
MANUAL_MAP = {}

# "No data" markers, in normalized form (norm("N/A") == "n a").
# A cell whose normalized value is in this set counts as "no data".
NA_VALUES = {"n a", "na", "", "no"}
# ------------------------------------------

DRY = False  # set from --dry in main(); module-level so helpers can read it


# ---------------- helpers ----------------

def norm(s):
    """Normalize text: lowercase, drop '*', replace punctuation with spaces."""
    if s is None:
        return ""
    return re.sub(r"[^a-z0-9]+", " ", str(s).lower().replace("*", "")).strip()


def is_no_data(value):
    """True if a cell means 'no data': empty, 'N/A', 'NA' or 'no'."""
    return value is None or norm(value) in NA_VALUES


def _normalized_set(values):
    return {norm(v) for v in (values or set())}


def is_question_required(raw_title, required_questions=None, optional_questions=None):
    """
    Is this form question required?

    `raw_title` must be the title AS SHOWN on the form (with any '*'),
    because the '*' is how Google Forms marks required questions.
    Explicit sets win over the form marker; REQUIRED wins over OPTIONAL.
    """
    if required_questions is None:
        required_questions = REQUIRED_QUESTIONS
    if optional_questions is None:
        optional_questions = OPTIONAL_QUESTIONS
    n = norm(raw_title)
    if n in _normalized_set(required_questions):
        return True
    if n in _normalized_set(optional_questions):
        return False
    return "*" in str(raw_title)


def strip_required_marker(text):
    """Remove the '*' required marker from a form question title."""
    return str(text).replace("*", "").strip()


# ---------------- data loading ----------------

def load_rows():
    """
    Load EXCEL_FILE (CSV or XLSX).
    Returns (rows, columns): a list of dicts (column -> value, empty cells
    omitted) and the list of column headers. Fully-empty rows are skipped.
    Raises FileNotFoundError / ValueError with a clear message on bad input.
    """
    path = Path(EXCEL_FILE)
    if not path.is_file():
        raise FileNotFoundError(
            f"Data file not found: {EXCEL_FILE!r}. Put your CSV/XLSX next to "
            f"main.py and set EXCEL_FILE accordingly."
        )

    suffix = path.suffix.lower()
    try:
        if suffix == ".xlsx":
            df = pd.read_excel(path, sheet_name=SHEET_NAME, dtype=str,
                               keep_default_na=False)
        elif suffix == ".csv":
            df = pd.read_csv(path, dtype=str, keep_default_na=False,
                             encoding="utf-8-sig")
        else:
            raise ValueError(
                f"Unsupported data file type {suffix or '(none)'!r}. "
                f"Use a .csv or .xlsx file (convert .xls/ods first)."
            )
    except ValueError:
        raise
    except Exception as exc:  # e.g. missing sheet name in an .xlsx
        raise ValueError(f"Could not read {EXCEL_FILE!r}: {exc}") from exc

    df.columns = [str(c).strip() for c in df.columns]
    df = df.drop(columns=[c for c in df.columns if norm(c) in ("s no", "sno")],
                 errors="ignore")

    rows = []
    for _, record in df.iterrows():
        row = {}
        for col, val in record.items():
            if col is None:
                continue
            if val is None or (not isinstance(val, str) and pd.isna(val)):
                continue
            v = str(val).strip()
            if v == "":
                continue
            if re.fullmatch(r"\d+\.0", v):  # "70000.0" -> "70000"
                v = v[:-2]
            row[str(col)] = v
        if row:  # skip fully-empty rows (trailing blank lines, S.No-only rows)
            rows.append(row)
    return rows, list(df.columns)


# ---------------- form matching ----------------

def find_column(question, columns):
    """
    Find the CSV column for a form question title.
    Order: MANUAL_MAP, exact normalized match, fuzzy match (cutoff 0.85).
    Returns the column header, or None.
    """
    by_norm = {norm(c): c for c in columns}

    if MANUAL_MAP:
        manual = {norm(k): v for k, v in MANUAL_MAP.items()}
        target = manual.get(norm(question))
        if target is not None:
            if target in columns:
                return target
            if norm(target) in by_norm:
                return by_norm[norm(target)]

    if norm(question) in by_norm:
        return by_norm[norm(question)]

    matches = difflib.get_close_matches(norm(question), list(by_norm),
                                        n=1, cutoff=0.85)
    return by_norm[matches[0]] if matches else None


def option_label(el):
    """Best-effort label text for a radio/checkbox element."""
    for attr in ("aria-label", "data-answer-value", "data-value"):
        try:
            value = el.get_attribute(attr)
        except Exception:
            value = None
        if not value:
            continue
        value = str(value).strip()
        if not value or value == "__other_option__":
            continue
        if attr == "data-value" and value.isdigit():
            continue  # some forms put a numeric index here, not the label
        return value
    try:
        text = (el.text or "").strip()
    except Exception:
        text = ""
    return text.splitlines()[0].strip() if text else ""


def is_other(el):
    """True if this option element is the 'Other' write-in option."""
    for attr in ("data-value", "data-answer-value", "aria-label"):
        try:
            value = el.get_attribute(attr) or ""
        except Exception:
            value = ""
        if "__other_option__" in str(value):
            return True
    label = norm(option_label(el))
    return label == "other" or label.startswith("other ")


def pick_option(options, value):
    """
    Pick the option element for a cell value.
    `options` is a list of (label, element).
    Returns (element, other_text_or_None); (None, None) if nothing matches.
    `other_text` is not None only when the 'Other' option was picked -
    it is the text to type into the Other box (possibly "").
    """
    if value is None:
        return None, None
    raw = str(value).strip()
    if not raw:
        return None, None
    nv = norm(raw)

    # Exact match (excluding the 'Other' option, which is handled below).
    for label, el in options:
        if norm(label) == nv and not is_other(el):
            return el, None

    # "Other: <text>" / "Other" handling.
    other_text = None
    if nv == "other":
        other_text = ""
    elif raw.lower().startswith("other:"):
        other_text = raw.split(":", 1)[1].strip()
    if other_text is not None:
        for _label, el in options:
            if is_other(el):
                return el, other_text
        # No 'Other' option on the form: maybe the text after "Other:"
        # is itself an option label.
        if other_text:
            for label, el in options:
                if norm(label) == norm(other_text) and not is_other(el):
                    return el, None

    # Fuzzy match as a last resort.
    labels = [norm(label) for label, _ in options]
    matches = difflib.get_close_matches(nv, labels, n=1, cutoff=0.85)
    if matches:
        el = options[labels.index(matches[0])][1]
        return el, ("" if is_other(el) else None)
    return None, None


def split_values(value):
    """Split a multi-checkbox cell on ';' (commas are CSV delimiters)."""
    return [v.strip() for v in str(value).split(";") if v.strip()]


# ---------------- browser actions ----------------

def click(driver, el):
    """Scroll an element into view and click it (JS-click fallback)."""
    try:
        driver.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
    except Exception:
        pass
    try:
        el.click()
    except Exception:
        driver.execute_script("arguments[0].click();", el)
    time.sleep(min(PAUSE, 0.2))


def _fill_other_text(driver, block, other_text, log, title):
    """Type into the 'Other:' text box inside a choice block, if present."""
    try:
        box = block.find_element(By.CSS_SELECTOR, 'input[type="text"], textarea')
    except Exception:
        log.append(f"'Other' selected for {title!r} but no text box was found")
        return
    try:
        box.clear()
    except Exception:
        pass
    if other_text:
        box.send_keys(other_text)


def fill_page(driver, row, columns, log, required_questions=None,
              optional_questions=None):
    """
    Fill every question on the current form page from one data row.
    Returns True if all required questions were filled; False if a required
    question had no column / no value / no matching option (the caller then
    abandons the row without clicking Next/Submit - no infinite loop).
    Problems are appended to `log`.
    """
    filled_required = True

    for block in driver.find_elements(By.CSS_SELECTOR, 'div[role="listitem"]'):
        title = ""
        try:
            if not block.is_displayed():
                continue
            try:
                raw_title = block.find_element(
                    By.CSS_SELECTOR, 'div[role="heading"]').text.strip()
            except Exception:
                continue
            if not raw_title:
                continue

            # Decide required/optional BEFORE stripping the '*' marker.
            required = is_question_required(raw_title, required_questions,
                                            optional_questions)
            title = strip_required_marker(raw_title)

            choices = block.find_elements(
                By.CSS_SELECTOR, 'div[role="radio"], div[role="checkbox"]')
            texts = block.find_elements(
                By.CSS_SELECTOR, 'input[type="text"], textarea')
            if not choices and not texts:
                continue  # section heading / description, not a question

            col = find_column(title, columns)
            if col is None:
                log.append(f"no column for question: {title!r}")
                if required:
                    filled_required = False
                    log.append(
                        f"required question has no matching column: {title!r} "
                        f"(header must match the question text)")
                continue

            value = str(row[col]).strip() if row.get(col) is not None else ""

            if choices:
                opts = [(option_label(c), c) for c in choices]
                is_checkbox = any(
                    (c.get_attribute("role") or "").lower() == "checkbox"
                    for c in choices)

                if is_no_data(value):
                    # Still allow a genuine answer that reads "no" when the
                    # form has a matching option (e.g. Yes/No questions).
                    el, other = pick_option(opts, value) if value else (None, None)
                    if el is None:
                        if required:
                            filled_required = False
                            log.append(
                                f"required question missing (N/A/no/empty) "
                                f"in data: {title!r}")
                        continue  # optional: leave unselected, move on
                    click(driver, el)
                    if other is not None:
                        _fill_other_text(driver, block, other, log, title)
                    continue

                missing_option = False
                subvalues = split_values(value) if is_checkbox else [value]
                for sub in subvalues:
                    el, other = pick_option(opts, sub)
                    if el is None:
                        missing_option = True
                        log.append(
                            f"option not found for {title!r}: {sub!r} | "
                            f"form options: {[label for label, _ in opts]}")
                        continue
                    click(driver, el)
                    if other is not None:
                        _fill_other_text(driver, block, other, log, title)
                if missing_option and required:
                    filled_required = False
                continue

            # Free-text question.
            if is_no_data(value):
                if required:
                    filled_required = False
                    log.append(
                        f"required text question empty (N/A/no/empty): {title!r}")
                continue
            try:
                texts[0].clear()
            except Exception:
                pass
            texts[0].send_keys(value)

        except StaleElementReferenceException:
            log.append(f"stale element while filling {title!r}; question skipped")
            continue
        except Exception as exc:
            log.append(f"error filling question {title!r}: "
                       f"{type(exc).__name__}: {str(exc)[:120]}")
            continue

    return filled_required


def response_recorded(driver):
    """True if the submission confirmation page is showing."""
    if "formResponse" in (driver.current_url or ""):
        return True
    try:
        return "has been recorded" in driver.find_element(By.TAG_NAME, "body").text
    except Exception:
        return False


def click_button(driver, words, dry=None):
    """
    Click the first visible button whose label is in `words`.
    In dry mode a 'submit' button is reported as 'submit-dry' and NOT clicked.
    Returns the button label, 'submit-dry', or None.
    """
    if dry is None:
        dry = DRY
    for button in driver.find_elements(By.CSS_SELECTOR, 'div[role="button"]'):
        try:
            label = button.text.strip().lower()
            if label in words and button.is_displayed():
                if dry and label == "submit":
                    return "submit-dry"
                click(driver, button)
                return label
        except StaleElementReferenceException:
            continue
    return None


def first_heading(driver):
    """Text of the first displayed question heading on the current page."""
    for heading in driver.find_elements(
            By.CSS_SELECTOR, 'div[role="listitem"] div[role="heading"]'):
        try:
            if heading.is_displayed():
                return heading.text.strip()
        except StaleElementReferenceException:
            pass
    return ""


def _flush_log(log, n):
    for msg in log:
        print(f"   row {n}: {msg}")
    log.clear()


def submit_response(driver, row, columns, n, required_questions=None,
                    optional_questions=None, dry=None):
    """
    Fill (and, unless dry, submit) the form for one data row.
    Exactly one attempt: returns True on success (or on reaching Submit in
    dry mode), False otherwise. Never retries and never loops past MAX_PAGES.
    """
    if dry is None:
        dry = DRY
    driver.get(FORM_URL)
    WebDriverWait(driver, 20).until(
        EC.presence_of_element_located((By.CSS_SELECTOR, 'div[role="listitem"]'))
    )

    log = []
    for page in range(1, MAX_PAGES + 1):
        time.sleep(PAUSE)
        filled_ok = fill_page(driver, row, columns, log,
                              required_questions, optional_questions)
        if not filled_ok:
            # Missing/invalid required data: abandon this row right away.
            # Clicking Next/Submit would only get stuck on Google's
            # validation - and looping on it is exactly what must not happen.
            log.append("row skipped: required question(s) missing or invalid "
                       "- not submitting this row")
            _flush_log(log, n)
            return False

        before = first_heading(driver)
        pressed = click_button(driver, {"next", "submit"}, dry=dry)
        if pressed is None:
            log.append(f"page {page}: no Next/Submit button found")
            _flush_log(log, n)
            return False

        if dry:
            if pressed == "submit-dry":
                print(f"   row {n}: dry run - reached the final page; "
                      f"Submit was NOT pressed")
                _flush_log(log, n)
                return True
            time.sleep(PAUSE)
            if response_recorded(driver):
                _flush_log(log, n)
                return True
            if first_heading(driver) == before:
                log.append(f"page {page}: stuck after Next in dry run - "
                           f"a required question is probably unanswered")
                _flush_log(log, n)
                return False
            continue

        if pressed == "submit":
            try:
                WebDriverWait(driver, 15).until(response_recorded)
                _flush_log(log, n)
                return True
            except Exception:
                log.append("Submit clicked but no confirmation "
                           "(a required question is probably empty)")
                _flush_log(log, n)
                return False

        # pressed == "next" (live): page should advance.
        time.sleep(PAUSE)
        if response_recorded(driver):
            _flush_log(log, n)
            return True
        if first_heading(driver) == before:
            log.append(f"page {page}: stuck after Next - "
                       f"a required question is unanswered")
            _flush_log(log, n)
            return False

    log.append(f"exceeded MAX_PAGES={MAX_PAGES} pages - giving up on this row")
    _flush_log(log, n)
    return False


# ---------------- CLI / main ----------------

def parse_args(argv=None):
    """
    Parse `python main.py [--dry] [N]`.
    Returns (dry, limit) where limit is None for 'all rows'.
    Raises ValueError with a usage message on bad arguments.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    dry = "--dry" in args
    nums = [a for a in args if a.isdigit()]
    unknown = [a for a in args if a != "--dry" and not a.isdigit()]
    if unknown:
        raise ValueError(f"Unknown argument(s): {', '.join(unknown)}. "
                         f"Usage: python main.py [--dry] [N]")
    if len(nums) > 1:
        raise ValueError(f"Only one row count may be given. "
                         f"Usage: python main.py [--dry] [N]")
    limit = int(nums[0]) if nums else None
    if limit is not None and limit < 1:
        raise ValueError("Row count N must be at least 1. "
                         "Usage: python main.py [--dry] [N]")
    return dry, limit


def row_display_name(row, columns):
    """Human-readable name for progress output (first column fallback)."""
    for col in columns:
        if norm(col) in ("name of the respondent", "respondent name", "name") \
                and row.get(col):
            return str(row[col])
    for col in columns:
        if row.get(col):
            return str(row[col])
    return "(unnamed row)"


def create_driver():
    opts = webdriver.ChromeOptions()
    if HEADLESS:
        opts.add_argument("--headless=new")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    return webdriver.Chrome(options=opts)


def main(argv=None):
    global DRY
    try:
        DRY, limit = parse_args(argv)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    if not FORM_URL or not str(FORM_URL).startswith(("http://", "https://")) \
            or "YOUR_FORM" in FORM_URL:
        print("Error: set FORM_URL at the top of main.py to your Google "
              "Form's shareable URL.", file=sys.stderr)
        return 2

    try:
        rows, columns = load_rows()
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"Error loading {EXCEL_FILE!r}: {type(exc).__name__}: {exc}",
              file=sys.stderr)
        return 1

    if not rows:
        print(f"No data rows found in {EXCEL_FILE!r} (the file has headers "
              f"but no usable rows). Nothing to do.")
        return 1

    todo = rows[:limit] if limit is not None else rows
    print(f"Loaded {len(rows)} row(s) from {EXCEL_FILE!r}; processing "
          f"{len(todo)}." + ("  (dry run - nothing will be submitted)"
                             if DRY else ""))

    try:
        driver = create_driver()
    except Exception as exc:
        print(f"Error: could not start Chrome via Selenium "
              f"({type(exc).__name__}: {exc}). Install Google Chrome and "
              f"re-run; Selenium Manager downloads the matching driver.",
              file=sys.stderr)
        return 1

    ok = bad = 0
    stopped = False
    try:
        for i, row in enumerate(todo, start=1):
            name = row_display_name(row, columns)
            try:
                good = bool(submit_response(
                    driver, row, columns, i,
                    REQUIRED_QUESTIONS, OPTIONAL_QUESTIONS, dry=DRY))
            except KeyboardInterrupt:
                print(f"\nStopped by user at row {i}.")
                good, stopped = False, True
            except Exception as exc:
                print(f"   row {i}: error {type(exc).__name__}: "
                      f"{str(exc)[:120]}")
                good = False
            ok += 1 if good else 0
            bad += 0 if good else 1
            print(f"[row {i}] {name} -> "
                  f"{'ok' if good else 'NOT submitted / see warnings above'}")
            if stopped:
                break
    finally:
        try:
            driver.quit()
        except Exception:
            pass

    print(f"\nDone: {ok} ok, {bad} not submitted"
          + ("  (dry run - nothing was submitted)" if DRY else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
