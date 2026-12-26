"""Tests for minisemver: version parsing and ordering, range matching, and the
command line. The ordering cases are the ones semver 2.0.0 spells out itself;
the range cases are the npm conventions this follows."""

import io
import os
import sys
import unittest
from contextlib import redirect_stdout, redirect_stderr

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import semver
from semver import SemverError, Version, parse_range


class TestVersionParsing(unittest.TestCase):
    def test_valid_versions(self):
        cases = {
            "1.2.3": (1, 2, 3, (), ()),
            "0.0.0": (0, 0, 0, (), ()),
            "10.20.30": (10, 20, 30, (), ()),
            "1.2.3-alpha": (1, 2, 3, ("alpha",), ()),
            "1.2.3-alpha.1": (1, 2, 3, ("alpha", "1"), ()),
            "1.2.3-0.3.7": (1, 2, 3, ("0", "3", "7"), ()),
            "1.2.3+build.5": (1, 2, 3, (), ("build", "5")),
            "1.2.3-rc.1+build.5": (1, 2, 3, ("rc", "1"), ("build", "5")),
            "  1.2.3  ": (1, 2, 3, (), ()),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                v = Version.parse(text)
                self.assertEqual((v.major, v.minor, v.patch, v.prerelease, v.build), expected)

    def test_invalid_versions(self):
        bad = ["", "1", "1.2", "1.2.3.4", "01.2.3", "1.02.3", "1.2.03",
               "1.2.3-", "1.2.3-01", "1.2.3-a..b", "1.2.3+a..b", "v1.2.3", "1.2.x", "one.two.three"]
        for text in bad:
            with self.subTest(text=text):
                with self.assertRaises(SemverError):
                    Version.parse(text)

    def test_round_trip(self):
        for text in ["1.2.3", "1.2.3-alpha.1", "1.2.3-rc.1+build.5"]:
            self.assertEqual(str(Version.parse(text)), text)


class TestPrecedence(unittest.TestCase):
    def test_the_spec_example_chain(self):
        # semver 2.0.0 section 11, in order.
        chain = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta",
                 "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0"]
        versions = [Version.parse(t) for t in chain]
        for lower, higher in zip(versions, versions[1:]):
            with self.subTest(lower=str(lower), higher=str(higher)):
                self.assertLess(lower, higher)

    def test_build_metadata_is_ignored(self):
        self.assertEqual(Version.parse("1.0.0+a"), Version.parse("1.0.0+b"))
        self.assertFalse(Version.parse("1.0.0+a") < Version.parse("1.0.0+b"))

    def test_numeric_identifiers_sort_below_alphanumeric(self):
        self.assertLess(Version.parse("1.0.0-1"), Version.parse("1.0.0-alpha"))
        self.assertLess(Version.parse("1.0.0-2"), Version.parse("1.0.0-11"))

    def test_longer_prerelease_wins_when_the_prefix_matches(self):
        self.assertLess(Version.parse("1.0.0-alpha"), Version.parse("1.0.0-alpha.1"))

    def test_numbers_compare_as_numbers_not_strings(self):
        self.assertLess(Version.parse("1.9.0"), Version.parse("1.10.0"))
        self.assertLess(Version.parse("1.0.0-beta.2"), Version.parse("1.0.0-beta.11"))

    def test_release_beats_its_own_prerelease(self):
        self.assertGreater(Version.parse("1.0.0"), Version.parse("1.0.0-rc.9"))


class TestRanges(unittest.TestCase):
    def assertMatches(self, version, range_text, expected=True):
        got = parse_range(range_text).matches(Version.parse(version))
        self.assertEqual(got, expected, "%s against %r should be %s" % (version, range_text, expected))

    def test_exact(self):
        self.assertMatches("1.2.3", "1.2.3")
        self.assertMatches("1.2.4", "1.2.3", False)

    def test_caret(self):
        self.assertMatches("1.2.3", "^1.2.3")
        self.assertMatches("1.9.9", "^1.2.3")
        self.assertMatches("2.0.0", "^1.2.3", False)
        self.assertMatches("1.2.2", "^1.2.3", False)

    def test_caret_holds_the_leftmost_non_zero_part(self):
        # The 0.x case: ^0.2.3 does not float up to 1.0.0.
        self.assertMatches("0.2.9", "^0.2.3")
        self.assertMatches("0.3.0", "^0.2.3", False)
        self.assertMatches("0.0.3", "^0.0.3")
        self.assertMatches("0.0.4", "^0.0.3", False)

    def test_tilde(self):
        self.assertMatches("1.2.3", "~1.2.3")
        self.assertMatches("1.2.99", "~1.2.3")
        self.assertMatches("1.3.0", "~1.2.3", False)
        self.assertMatches("1.2.0", "~1.2")
        self.assertMatches("1.3.0", "~1.2", False)
        self.assertMatches("1.9.0", "~1")
        self.assertMatches("2.0.0", "~1", False)

    def test_x_ranges(self):
        self.assertMatches("1.2.9", "1.2.x")
        self.assertMatches("1.3.0", "1.2.x", False)
        self.assertMatches("1.9.9", "1.x")
        self.assertMatches("2.0.0", "1.x", False)
        self.assertMatches("0.0.1", "*")
        self.assertMatches("99.99.99", "*")

    def test_comparisons_and_and(self):
        self.assertMatches("1.5.0", ">=1.0.0 <2.0.0")
        self.assertMatches("2.0.0", ">=1.0.0 <2.0.0", False)
        self.assertMatches("1.0.0", ">=1.0.0 <2.0.0")

    def test_hyphen_range(self):
        self.assertMatches("1.5.0", "1.2.3 - 2.0.0")
        self.assertMatches("2.0.0", "1.2.3 - 2.0.0")
        self.assertMatches("2.0.1", "1.2.3 - 2.0.0", False)

    def test_or(self):
        self.assertMatches("1.9.0", "^1.0.0 || ^2.0.0")
        self.assertMatches("2.1.0", "^1.0.0 || ^2.0.0")
        self.assertMatches("3.0.0", "^1.0.0 || ^2.0.0", False)

    def test_prereleases_are_excluded_by_default(self):
        # "^1.0.0" must not match a prerelease of a later patch.
        self.assertMatches("1.0.1-alpha", "^1.0.0", False)
        self.assertMatches("1.0.0-alpha", "^1.0.0", False)

    def test_prereleases_are_included_when_the_range_asks_for_that_tuple(self):
        self.assertMatches("1.0.0-alpha.1", "^1.0.0-alpha.1")
        self.assertMatches("1.0.0-alpha.2", "^1.0.0-alpha.1")
        self.assertMatches("1.0.0-alpha.0", "^1.0.0-alpha.1", False)
        self.assertMatches("1.0.0", "^1.0.0-alpha.1")

    def test_range_string_form(self):
        self.assertEqual(str(parse_range("^1.2.3")), ">=1.2.3 <2.0.0")
        self.assertEqual(str(parse_range("~1.2.3")), ">=1.2.3 <1.3.0")
        self.assertEqual(str(parse_range("1.2.x")), ">=1.2.0 <1.3.0")
        self.assertEqual(str(parse_range("*")), "*")

    def test_bad_ranges(self):
        bad = ["", "1.2.3 -", "2.0.0 - 1.0.0", "1.x.3", ">=1.0.0 ||", "|| 1.0.0",
               "01.2.3", "1.2.3-01", "1.2.3-alpha || "]
        for text in bad:
            with self.subTest(text=text):
                with self.assertRaises(SemverError):
                    parse_range(text)


class TestBump(unittest.TestCase):
    def test_bumps(self):
        self.assertEqual(str(Version.parse("1.2.3").bump("major")), "2.0.0")
        self.assertEqual(str(Version.parse("1.2.3").bump("minor")), "1.3.0")
        self.assertEqual(str(Version.parse("1.2.3").bump("patch")), "1.2.4")
        self.assertEqual(str(Version.parse("1.2.2").bump("patch")), "1.2.3")

    def test_patch_off_a_prerelease_lands_on_the_release(self):
        self.assertEqual(str(Version.parse("1.2.3-alpha.4").bump("patch")), "1.2.3")

    def test_bad_part(self):
        with self.assertRaises(SemverError):
            Version.parse("1.2.3").bump("build")


class TestCommandLine(unittest.TestCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = semver.main(["semver.py"] + list(argv))
        return rc, out.getvalue().strip(), err.getvalue()

    def test_compare(self):
        self.assertEqual(self.run_cli("compare", "1.0.0", "1.0.1")[1], "-1")
        self.assertEqual(self.run_cli("compare", "1.0.1", "1.0.0")[1], "1")
        self.assertEqual(self.run_cli("compare", "1.0.0+a", "1.0.0+b")[1], "0")

    def test_sort(self):
        rc, out, _ = self.run_cli("sort", "1.0.0", "1.0.0-alpha", "0.9.9")
        self.assertEqual(rc, 0)
        self.assertEqual(out.splitlines(), ["0.9.9", "1.0.0-alpha", "1.0.0"])

    def test_satisfies_exit_codes(self):
        self.assertEqual(self.run_cli("satisfies", "1.2.3", "^1.0.0")[0], 0)
        self.assertEqual(self.run_cli("satisfies", "2.0.0", "^1.0.0")[0], 1)

    def test_max(self):
        rc, out, _ = self.run_cli("max", "^1.2.0", "1.1.9", "1.2.0", "1.9.9", "2.0.0")
        self.assertEqual(rc, 0)
        self.assertEqual(out, "1.9.9")

    def test_max_with_no_match(self):
        rc, _, err = self.run_cli("max", "^3.0.0", "1.0.0")
        self.assertEqual(rc, 1)
        self.assertIn("none of the versions match", err)

    def test_bad_version_exits_1(self):
        rc, _, err = self.run_cli("compare", "1.0", "1.0.0")
        self.assertEqual(rc, 1)
        self.assertIn("is not a version", err)

    def test_bad_usage_exits_2(self):
        self.assertEqual(self.run_cli("compare", "1.0.0")[0], 2)
        self.assertEqual(self.run_cli("nonsense")[0], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
