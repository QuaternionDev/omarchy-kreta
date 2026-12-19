"""Run: python3 -B -m unittest discover -s tests"""
import datetime as dt
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import kreta  # noqa: E402


def grade(subject, value, weight=100, date="2026-09-10T10:00:00Z", kind="evkozi_jegy_ertekeles"):
    return {"Tantargy": {"Nev": subject}, "SzamErtek": value, "SulySzazalekErteke": weight,
            "KeszitesDatuma": date, "Tipus": {"Nev": kind}}


class Grades(unittest.TestCase):
    def test_weighted_overall_and_monthly(self):
        out = kreta.parse_grades([
            grade("Math", 5, 200), grade("Math", 2, 100, "2026-10-02T10:00:00Z"),
            grade("History", 3), grade("Math", 1, kind="felevi_jegy_ertekeles"),
        ])
        math = out["subjects"][1]
        self.assertEqual(math["average"], 4.0)
        self.assertEqual(math["halfYear"], 1)
        self.assertEqual(out["overall"], 3.5)
        self.assertEqual([m["month"] for m in out["months"]], ["2026-10", "2026-09"])
        self.assertEqual(out["months"][1]["average"], 4.33)

    def test_junk_is_ignored(self):
        out = kreta.parse_grades([None, 7, {}, grade("A", "5"), grade("A", True)])
        self.assertIsNone(out["overall"])
        self.assertEqual(kreta.parse_grades({"x": 1})["subjects"], [])


class Lessons(unittest.TestCase):
    def test_changes(self):
        base = {"KezdetIdopont": "2026-09-14T07:00:00Z", "VegIdopont": "2026-09-14T07:45:00Z", "Oraszam": 1}
        out = kreta.parse_lessons([
            {**base, "Allapot": {"Nev": "Elmaradt"}},
            {**base, "HelyettesTanarNeve": "X"},
            base,
        ], dt.date(2026, 9, 14))
        self.assertEqual(len(out["changes"]), 2)
        self.assertEqual(len(out["day"]), 3)


class Homework(unittest.TestCase):
    def test_merge_order_and_markup(self):
        out = kreta.parse_homework(
            [{"HataridoDatuma": "2026-09-20T10:00:00Z", "Szoveg": '<p>Read<br>p. 3</p><img src="https://x.invalid">'}],
            [{"cim": "Essay", "beadasHatarido": "2026-09-16T23:59:00"},
             {"cim": "Old", "oraDatum": "2026-09-13T08:00:00"},
             {"cim": "Ancient", "oraDatum": "2026-01-01T08:00:00"}],
            dt.date(2026, 9, 14))
        self.assertEqual([i["text"] for i in out], ["Essay", "Read\np. 3", "Old"])


class Absences(unittest.TestCase):
    def test_totals(self):
        day = {"Datum": "2026-09-14T07:00:00Z"}
        out = kreta.parse_absences([
            {**day, "IgazolasAllapota": "Igazolt", "Ora": {"Oraszam": 1}},
            {**day, "IgazolasAllapota": "Igazolando", "Ora": {"Oraszam": 2}},
            {**day, "IgazolasAllapota": "Igazolatlan", "Ora": None},
            {**day, "IgazolasAllapota": "Igazolt", "Tipus": {"Nev": "keses"}, "KesesPercben": 7},
        ])
        self.assertEqual((out["total"], out["justified"], out["pending"], out["unjustified"]), (3, 1, 1, 1))
        self.assertEqual((out["lates"], out["lateMinutes"]), (1, 7))


class Safety(unittest.TestCase):
    def test_redirect_only_exact(self):
        self.assertEqual(kreta.code_from_redirect(kreta.REDIRECT + "?code=a%2Bb&state=1"), "a+b")
        self.assertIsNone(kreta.code_from_redirect("https://evil.invalid/?code=1"))

    def test_institute_cannot_change_host(self):
        for bad in ("evil.com/x", "a@b", "a.b", "a#", ""):
            self.assertIsNone(kreta.INSTITUTE.fullmatch(bad))

    def test_school_list(self):
        page = '<a href="#" data-val="abc-szeged">Iskola &#xC9; (abc-szeged - 1)</a><a data-val="x/y">no</a>'
        self.assertEqual(kreta.parse_schools(page), [{"code": "abc-szeged", "name": "Iskola É"}])

    def test_views_use_plain_text(self):
        qml = (ROOT / "View.qml").read_text()
        self.assertIn("component PlainText: Text {\n    textFormat: Text.PlainText", qml)
        self.assertNotRegex(qml, r"(?m)^\s+Text \{")


if __name__ == "__main__":
    unittest.main()
