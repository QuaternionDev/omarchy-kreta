"""Run: python3 -B -m unittest discover -s tests"""
import datetime as dt
import pathlib
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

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


class Storage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = self.tmp.name

    def test_creates_private_dir(self):
        path = kreta.private_dir(self.base)
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o700)

    def test_rejects_symlinked_dir(self):
        target = os.path.join(self.base, "elsewhere")
        os.mkdir(target, 0o700)
        os.symlink(target, os.path.join(self.base, kreta.APP))
        with self.assertRaises(kreta.Fail) as ctx:
            kreta.private_dir(self.base)
        self.assertEqual(ctx.exception.code, "unsafe_storage")

    def test_rejects_open_permissions(self):
        path = os.path.join(self.base, kreta.APP)
        os.mkdir(path)
        os.chmod(path, 0o755)
        with self.assertRaises(kreta.Fail):
            kreta.private_dir(self.base)

    def test_write_private_ignores_planted_files_and_is_0600(self):
        path = os.path.join(kreta.private_dir(self.base), "data.json")
        outside = os.path.join(self.base, "outside")
        # A symlink at the old predictable name must not be followed.
        os.symlink(outside, f"{path}.{os.getpid()}")
        kreta.write_private(path, {"a": 1})
        self.assertFalse(os.path.exists(outside))
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertEqual(kreta.read_private(path), {"a": 1})
        self.assertEqual([n for n in os.listdir(os.path.dirname(path)) if n.endswith(".tmp")], [])

    def test_read_private_rejects_symlink_and_loose_mode(self):
        directory = kreta.private_dir(self.base)
        real = os.path.join(directory, "real.json")
        kreta.write_private(real, {"a": 1})
        link = os.path.join(directory, "link.json")
        os.symlink(real, link)
        self.assertIsNone(kreta.read_private(link))
        os.chmod(real, 0o644)
        self.assertIsNone(kreta.read_private(real))


def done(code, err=""):
    return subprocess.CompletedProcess([], code, "", err)


class SignOut(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(kreta, "cache_path", return_value="/nonexistent/data.json")
        patch.start()
        self.addCleanup(patch.stop)

    def test_failed_clear_with_entry_remaining_is_an_error(self):
        with mock.patch.object(kreta, "secret_tool", return_value=done(1, "boom")), \
             mock.patch.object(kreta, "load_session", return_value={"refresh_token": "x"}):
            with self.assertRaises(kreta.Fail) as ctx:
                kreta.clear_session()
        self.assertEqual(ctx.exception.code, "keyring")

    def test_failed_clear_with_entry_absent_is_fine(self):
        with mock.patch.object(kreta, "secret_tool", return_value=done(1)), \
             mock.patch.object(kreta, "load_session", return_value=None):
            kreta.clear_session()

    def test_unreadable_keyring_is_an_error(self):
        with mock.patch.object(kreta, "secret_tool", return_value=done(1, "locked")):
            with self.assertRaises(kreta.Fail):
                kreta.clear_session()

    def test_logout_keeps_state_when_keyring_fails(self):
        with mock.patch.object(kreta, "load_session", return_value={"refresh_token": "x"}), \
             mock.patch.object(kreta, "secret_tool", return_value=done(1, "boom")), \
             mock.patch.object(kreta, "request") as req:
            with self.assertRaises(kreta.Fail):
                kreta.run("logout", [], {})
            req.assert_not_called()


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
