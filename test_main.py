"""
Unit tests for main.py - no browser or network required.

Run:  python -m unittest test_main -v

The form is faked with small stub elements so the exact bugs the README
guarantees against are covered: required '*' detection (captured before
the '*' is stripped), REQUIRED/OPTIONAL precedence, "no" as a genuine
Yes/No answer vs "no" as no-data, missing-required rows being abandoned
without clicking Next/Submit, and dry-run never pressing Submit.
"""

import tempfile
import unittest
from pathlib import Path

import pandas as pd

import main as app


# ---------------- fakes ----------------

class FakeEl:
    def __init__(self, text="", attrs=None):
        self._text = text
        self._attrs = dict(attrs or {})
        self.clicked = 0
        self.sent = []
        self.on_click = None

    def get_attribute(self, name):
        return self._attrs.get(name, "")

    @property
    def text(self):
        return self._text

    def is_displayed(self):
        return True

    def click(self):
        self.clicked += 1
        if self.on_click:
            self.on_click()

    def clear(self):
        self._text = ""

    def send_keys(self, value):
        self.sent.append(value)
        self._text = value


def choice(label, role="radio", other=False):
    attrs = {"role": role, "aria-label": label}
    if other:
        attrs["data-value"] = "__other_option__"
    return FakeEl(label, attrs)


class FakeBlock:
    """One div[role=listitem] question block."""

    def __init__(self, heading, choices=None, texts=None):
        self.heading_el = FakeEl(heading)
        self._choices = choices or []
        self._texts = texts or []

    def is_displayed(self):
        return True

    def find_element(self, by, selector):
        if "heading" in selector:
            return self.heading_el
        return self._texts[0]

    def find_elements(self, by, selector):
        if "radio" in selector or "checkbox" in selector:
            return self._choices
        if "input" in selector or "textarea" in selector:
            return self._texts
        return []


class FakeDriver:
    def __init__(self, blocks=None, buttons=None):
        self.blocks = blocks or []
        self.buttons = buttons or []
        self.current_url = "https://docs.google.com/forms/d/e/TEST/viewform"
        self.body_text = ""
        self.visited = None

    def get(self, url):
        self.visited = url
        self.current_url = url

    def execute_script(self, script, el=None):
        pass

    def find_elements(self, by, selector):
        selector = str(selector)
        if 'role="button"' in selector:
            return self.buttons
        if "listitem" in selector and "heading" in selector:
            return [b.heading_el for b in self.blocks]
        if "listitem" in selector:
            return self.blocks
        return []

    def find_element(self, by, selector):
        if str(selector) == "body":
            return FakeEl(self.body_text)
        return FakeEl("")


class FakeWait:
    """Stand-in for selenium's WebDriverWait: run the condition once."""

    def __init__(self, driver, timeout, *args, **kwargs):
        self._driver = driver

    def until(self, condition, *args, **kwargs):
        result = condition(self._driver)
        if not result:
            raise AssertionError("condition was falsy in FakeWait")
        return result


# ---------------- tests ----------------

class BaseCase(unittest.TestCase):
    def setUp(self):
        self._saved = {
            name: getattr(app, name)
            for name in ("PAUSE", "DRY", "REQUIRED_QUESTIONS",
                         "OPTIONAL_QUESTIONS", "MANUAL_MAP", "EXCEL_FILE",
                         "SHEET_NAME", "FORM_URL", "WebDriverWait")
        }
        app.PAUSE = 0
        app.DRY = False
        app.REQUIRED_QUESTIONS = set()
        app.OPTIONAL_QUESTIONS = set()
        app.MANUAL_MAP = {}

    def tearDown(self):
        for name, value in self._saved.items():
            setattr(app, name, value)

    def fill(self, blocks, row, columns, required=None, optional=None):
        driver = FakeDriver(blocks)
        log = []
        ok = app.fill_page(driver, row, columns, log,
                           required or set(), optional or set())
        return ok, log, driver


class TestNormAndRequired(BaseCase):
    def test_norm_strips_star_and_punctuation(self):
        self.assertEqual(app.norm("Age Group *"), "age group")
        self.assertEqual(app.norm("N/A"), "n a")

    def test_is_no_data(self):
        for value in ("", "N/A", "n/a", "NA", "no", "No", None):
            self.assertTrue(app.is_no_data(value), repr(value))
        for value in ("Yes", "No comments", "0"):
            self.assertFalse(app.is_no_data(value), repr(value))

    def test_star_means_required(self):
        self.assertTrue(app.is_question_required("Age *", set(), set()))
        self.assertFalse(app.is_question_required("Age", set(), set()))

    def test_explicit_sets_precedence(self):
        # REQUIRED wins over OPTIONAL when in both.
        self.assertTrue(app.is_question_required(
            "Age", {"age"}, {"age"}))
        # OPTIONAL wins over the form's '*'.
        self.assertFalse(app.is_question_required(
            "Age *", set(), {"age"}))
        # REQUIRED wins even without '*'.
        self.assertTrue(app.is_question_required(
            "Age", {"age"}, set()))
        # Neither set mentions it -> fall back to the form.
        self.assertTrue(app.is_question_required("Age *", set(), set()))


class TestFindColumn(BaseCase):
    COLS = ["Name of the respondent", "Age Group", "Comments"]

    def test_exact_normalized(self):
        self.assertEqual(app.find_column("age group ?", self.COLS), "Age Group")

    def test_manual_map(self):
        app.MANUAL_MAP = {"Age": "Age Group"}
        self.assertEqual(app.find_column("Age", self.COLS), "Age Group")

    def test_fuzzy(self):
        self.assertEqual(
            app.find_column("Name of the respondents", self.COLS),
            "Name of the respondent")

    def test_no_match(self):
        self.assertIsNone(app.find_column("Favourite colour", self.COLS))


class TestPickOption(BaseCase):
    def setUp(self):
        super().setUp()
        self.yes = choice("Yes")
        self.no = choice("No")
        self.other = choice("Other:", other=True)
        self.opts = [(el.text, el) for el in (self.yes, self.no, self.other)]

    def test_exact_and_no_answer(self):
        el, other_text = app.pick_option(self.opts, "no")
        self.assertIs(el, self.no)
        self.assertIsNone(other_text)

    def test_other_write_in(self):
        el, other_text = app.pick_option(self.opts, "Other: Ather")
        self.assertIs(el, self.other)
        self.assertEqual(other_text, "Ather")

    def test_other_bare(self):
        el, other_text = app.pick_option(self.opts, "Other")
        self.assertIs(el, self.other)
        self.assertEqual(other_text, "")

    def test_no_match(self):
        el, _ = app.pick_option(self.opts, "Hoverboard")
        self.assertIsNone(el)

    def test_split_values(self):
        self.assertEqual(app.split_values("Bike; Scooter"), ["Bike", "Scooter"])


class TestLoadRows(BaseCase):
    def _write(self, content, suffix=".csv"):
        tmp = tempfile.NamedTemporaryFile(
            "w", suffix=suffix, delete=False, encoding="utf-8")
        tmp.write(content)
        tmp.close()
        self.addCleanup(lambda: Path(tmp.name).unlink(missing_ok=True))
        return tmp.name

    def test_csv_drops_sno_and_blank_rows_and_normalizes_numbers(self):
        path = self._write(
            "S.No,Name,Age\n"
            "1,Kavitha,70000.0\n"
            ",,\n"
            "2,Priya,\n")
        app.EXCEL_FILE = path
        rows, columns = app.load_rows()
        self.assertNotIn("S.No", columns)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["Age"], "70000")
        self.assertNotIn("Age", rows[1])  # empty cell omitted

    def test_missing_file(self):
        app.EXCEL_FILE = "/tmp/definitely-not-here-12345.csv"
        with self.assertRaises(FileNotFoundError):
            app.load_rows()

    def test_unsupported_extension(self):
        app.EXCEL_FILE = self._write("a,b\n1,2\n", suffix=".txt")
        with self.assertRaises(ValueError):
            app.load_rows()

    def test_xlsx_with_sheet_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "d.xlsx")
            pd.DataFrame([{"Name": "Kavitha"}]).to_excel(
                path, sheet_name="Responses", index=False)
            app.EXCEL_FILE = path
            app.SHEET_NAME = "Responses"
            rows, _ = app.load_rows()
            self.assertEqual(rows, [{"Name": "Kavitha"}])

            app.SHEET_NAME = "NoSuchSheet"
            with self.assertRaises(ValueError):
                app.load_rows()


class TestFillPage(BaseCase):
    def test_required_text_missing_fails(self):
        # Regression: '*' must be detected BEFORE it is stripped.
        box = FakeEl()
        ok, log, _ = self.fill([FakeBlock("Name *", texts=[box])],
                               {}, ["Name"])
        self.assertFalse(ok)
        self.assertEqual(box.sent, [])
        self.assertTrue(any("required" in m for m in log))

    def test_required_text_na_fails(self):
        box = FakeEl()
        ok, _, _ = self.fill([FakeBlock("Name *", texts=[box])],
                             {"Name": "N/A"}, ["Name"])
        self.assertFalse(ok)

    def test_optional_text_na_skipped_ok(self):
        box = FakeEl()
        ok, _, _ = self.fill([FakeBlock("Comments", texts=[box])],
                             {"Comments": "no"}, ["Comments"])
        self.assertTrue(ok)
        self.assertEqual(box.sent, [])

    def test_text_filled(self):
        box = FakeEl()
        ok, _, _ = self.fill([FakeBlock("Name *", texts=[box])],
                             {"Name": "Kavitha"}, ["Name"])
        self.assertTrue(ok)
        self.assertEqual(box.sent, ["Kavitha"])

    def test_no_is_a_real_yes_no_answer(self):
        yes, no = choice("Yes"), choice("No")
        block = FakeBlock("Do you own a two-wheeler? *", choices=[yes, no])
        ok, _, _ = self.fill([block],
                             {"Do you own a two-wheeler": "no"},
                             ["Do you own a two-wheeler"])
        self.assertTrue(ok)
        self.assertEqual(no.clicked, 1)
        self.assertEqual(yes.clicked, 0)

    def test_optional_radio_na_skipped(self):
        bike = choice("Motorcycle(Bike)")
        block = FakeBlock("Preferred model", choices=[bike])
        ok, _, _ = self.fill([block], {"Preferred model": "N/A"},
                             ["Preferred model"])
        self.assertTrue(ok)
        self.assertEqual(bike.clicked, 0)

    def test_required_radio_na_fails(self):
        bike = choice("Motorcycle(Bike)")
        block = FakeBlock("Preferred model *", choices=[bike])
        ok, _, _ = self.fill([block], {"Preferred model": "no"},
                             ["Preferred model"])
        self.assertFalse(ok)
        self.assertEqual(bike.clicked, 0)

    def test_unknown_option_required_fails_optional_passes(self):
        bike = choice("Motorcycle(Bike)")
        ok, log, _ = self.fill(
            [FakeBlock("Preferred model *", choices=[bike])],
            {"Preferred model": "Hoverboard"}, ["Preferred model"])
        self.assertFalse(ok)
        self.assertTrue(any("option not found" in m for m in log))

        bike2 = choice("Motorcycle(Bike)")
        ok2, _, _ = self.fill(
            [FakeBlock("Preferred model", choices=[bike2])],
            {"Preferred model": "Hoverboard"}, ["Preferred model"])
        self.assertTrue(ok2)
        self.assertEqual(bike2.clicked, 0)

    def test_other_write_in_fills_box(self):
        bike = choice("Motorcycle(Bike)")
        other = choice("Other:", other=True)
        box = FakeEl()
        block = FakeBlock("Preferred model", choices=[bike, other],
                          texts=[box])
        ok, _, _ = self.fill([block], {"Preferred model": "Other: Ather"},
                             ["Preferred model"])
        self.assertTrue(ok)
        self.assertEqual(other.clicked, 1)
        self.assertEqual(box.sent, ["Ather"])

    def test_checkbox_multiple_values(self):
        bike = choice("Bike", role="checkbox")
        scooter = choice("Scooter", role="checkbox")
        car = choice("Car", role="checkbox")
        block = FakeBlock("Vehicles you like *",
                          choices=[bike, scooter, car])
        ok, _, _ = self.fill([block], {"Vehicles you like": "Bike; Car"},
                             ["Vehicles you like"])
        self.assertTrue(ok)
        self.assertEqual([bike.clicked, scooter.clicked, car.clicked],
                         [1, 0, 1])

    def test_required_question_without_column_fails(self):
        box = FakeEl()
        ok, log, _ = self.fill([FakeBlock("Age *", texts=[box])],
                               {"Name": "Kavitha"}, ["Name"])
        self.assertFalse(ok)
        self.assertTrue(any("no column for question" in m for m in log))

    def test_optional_override_on_star_question(self):
        box = FakeEl()
        ok, _, _ = self.fill([FakeBlock("Comments *", texts=[box])],
                             {"Comments": "N/A"}, ["Comments"],
                             optional={"comments"})
        self.assertTrue(ok)

    def test_required_override_on_plain_question(self):
        box = FakeEl()
        ok, _, _ = self.fill([FakeBlock("Comments", texts=[box])],
                             {"Comments": ""}, ["Comments"],
                             required={"comments"})
        self.assertFalse(ok)


class TestSubmitResponse(BaseCase):
    def setUp(self):
        super().setUp()
        app.WebDriverWait = FakeWait
        app.FORM_URL = "https://docs.google.com/forms/d/e/TEST/viewform"

    def test_dry_run_never_clicks_submit(self):
        box = FakeEl()
        block = FakeBlock("Name *", texts=[box])
        submit = FakeEl("Submit")
        submit._attrs["role"] = "button"
        driver = FakeDriver([block], [submit])
        result = app.submit_response(
            driver, {"Name": "Kavitha"}, ["Name"], 1, dry=True)
        self.assertTrue(result)
        self.assertEqual(submit.clicked, 0)  # <-- the whole point of --dry
        self.assertEqual(box.sent, ["Kavitha"])

    def test_live_submit_success(self):
        box = FakeEl()
        block = FakeBlock("Name *", texts=[box])
        driver = FakeDriver([block])
        submit = FakeEl("Submit")
        submit.on_click = lambda: setattr(
            driver, "current_url",
            "https://docs.google.com/forms/d/e/TEST/formResponse")
        driver.buttons = [submit]
        result = app.submit_response(
            driver, {"Name": "Kavitha"}, ["Name"], 1, dry=False)
        self.assertTrue(result)
        self.assertEqual(submit.clicked, 1)

    def test_missing_required_abandons_row_without_clicking_next(self):
        box = FakeEl()
        block = FakeBlock("Name *", texts=[box])
        nxt = FakeEl("Next")
        driver = FakeDriver([block], [nxt])
        result = app.submit_response(driver, {}, ["Name"], 1, dry=False)
        self.assertFalse(result)
        self.assertEqual(nxt.clicked, 0)  # never advances -> cannot loop

    def test_dry_run_stuck_next_abandons_after_one_attempt(self):
        box = FakeEl()
        block = FakeBlock("Name *", texts=[box])
        nxt = FakeEl("Next")
        driver = FakeDriver([block], [nxt])  # heading never changes
        result = app.submit_response(
            driver, {"Name": "Kavitha"}, ["Name"], 1, dry=True)
        self.assertFalse(result)
        self.assertEqual(nxt.clicked, 1)  # exactly one attempt, no loop


class TestParseArgs(BaseCase):
    def test_variants(self):
        self.assertEqual(app.parse_args([]), (False, None))
        self.assertEqual(app.parse_args(["--dry"]), (True, None))
        self.assertEqual(app.parse_args(["2"]), (False, 2))
        self.assertEqual(app.parse_args(["--dry", "1"]), (True, 1))
        self.assertEqual(app.parse_args(["1", "--dry"]), (True, 1))

    def test_bad_args(self):
        for bad in (["0"], ["--bogus"], ["1", "2"], ["-1"]):
            with self.assertRaises(ValueError, msg=str(bad)):
                app.parse_args(bad)


class TestMainErrorPaths(BaseCase):
    def test_bad_argument_returns_2(self):
        self.assertEqual(app.main(["--bogus"]), 2)

    def test_missing_data_file_returns_1_without_browser(self):
        app.EXCEL_FILE = "/tmp/definitely-not-here-12345.csv"
        self.assertEqual(app.main([]), 1)

    def test_unset_form_url_returns_2(self):
        app.FORM_URL = "YOUR_FORM_URL"
        self.assertEqual(app.main([]), 2)


if __name__ == "__main__":
    unittest.main()
