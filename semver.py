#!/usr/bin/env python3
"""minisemver - semantic versions and version ranges.

Two separate jobs, and it is worth keeping them separate:

  * a version has one defined ordering (semver 2.0.0 says exactly how to compare
    1.0.0-alpha.1 with 1.0.0-beta, and it is not string order)
  * a range is a pattern that matches versions. The spec does not define range
    syntax at all, so this follows the npm conventions people actually type:
    ^  ~  >=  <=  >  <  =  x-ranges  1.2.x  *  hyphen ranges  a - b  and || for or.

Prerelease versions are excluded from a range unless the range itself mentions a
prerelease on the same major.minor.patch, which is also the npm rule.
"""

import re
import sys

__all__ = ["SemverError", "Version", "Range", "parse_range"]


class SemverError(ValueError):
    """Not a valid version, or not a valid range."""


_NUM = r"(?:0|[1-9]\d*)"
_VERSION_RE = re.compile(
    r"^(" + _NUM + r")\.(" + _NUM + r")\.(" + _NUM + r")"
    r"(?:-([0-9A-Za-z.-]+))?(?:\+([0-9A-Za-z.-]+))?$"
)


class Version:
    """One semantic version. Build metadata is kept but ignored in ordering."""

    __slots__ = ("major", "minor", "patch", "prerelease", "build")

    def __init__(self, major, minor, patch, prerelease=(), build=()):
        self.major = major
        self.minor = minor
        self.patch = patch
        self.prerelease = tuple(prerelease)
        self.build = tuple(build)

    # ---- parsing --------------------------------------------------

    @classmethod
    def parse(cls, text):
        text = text.strip()
        match = _VERSION_RE.match(text)
        if not match:
            raise SemverError("%r is not a version (want MAJOR.MINOR.PATCH[-pre][+build])" % text)

        major, minor, patch = int(match.group(1)), int(match.group(2)), int(match.group(3))

        prerelease = ()
        if match.group(4):
            prerelease = tuple(match.group(4).split("."))
            for identifier in prerelease:
                if not identifier:
                    raise SemverError("%r has an empty prerelease identifier" % text)
                if identifier.isdigit() and len(identifier) > 1 and identifier[0] == "0":
                    raise SemverError("%r: numeric prerelease identifier %r has a leading zero"
                                      % (text, identifier))

        build = ()
        if match.group(5):
            build = tuple(match.group(5).split("."))
            if any(not identifier for identifier in build):
                raise SemverError("%r has an empty build identifier" % text)

        return cls(major, minor, patch, prerelease, build)

    # ---- ordering -------------------------------------------------

    def _prerelease_key(self):
        """Prerelease ordering, per semver 2.0.0 section 11.

        A version with no prerelease is HIGHER than any prerelease of the same
        major.minor.patch, which is why the release case gets a leading 1.
        Inside a prerelease, numeric identifiers compare numerically and always
        sort below alphanumeric ones, so each identifier becomes a tuple whose
        first element says which kind it is.
        """
        if not self.prerelease:
            return (1,)
        return (0, tuple((0, int(i), "") if i.isdigit() else (1, 0, i)
                         for i in self.prerelease))

    def key(self):
        return (self.major, self.minor, self.patch, self._prerelease_key())

    def __eq__(self, other):
        return isinstance(other, Version) and self.key() == other.key()

    def __lt__(self, other):
        return self.key() < other.key()

    def __le__(self, other):
        return self.key() <= other.key()

    def __gt__(self, other):
        return self.key() > other.key()

    def __ge__(self, other):
        return self.key() >= other.key()

    def __hash__(self):
        return hash(self.key())

    def __str__(self):
        text = "%d.%d.%d" % (self.major, self.minor, self.patch)
        if self.prerelease:
            text += "-" + ".".join(self.prerelease)
        if self.build:
            text += "+" + ".".join(self.build)
        return text

    def __repr__(self):
        return "Version(%r)" % str(self)

    # ---- bumping --------------------------------------------------

    def bump(self, part):
        if part == "major":
            return Version(self.major + 1, 0, 0)
        if part == "minor":
            return Version(self.major, self.minor + 1, 0)
        if part == "patch":
            # Bumping patch off a prerelease lands on the release itself:
            # 1.2.3-alpha -> 1.2.3, not 1.2.4. A normal release moves up.
            if self.prerelease:
                return Version(self.major, self.minor, self.patch)
            return Version(self.major, self.minor, self.patch + 1)
        raise SemverError("bump wants major, minor or patch, got %r" % part)


# ----------------------------------------------------------------------
# ranges
# ----------------------------------------------------------------------

_WILDCARDS = ("x", "X", "*")


class Comparator:
    __slots__ = ("op", "version")

    def __init__(self, op, version):
        self.op = op
        self.version = version

    def __str__(self):
        return "%s%s" % (self.op, self.version)

    def __repr__(self):
        return "Comparator(%r)" % str(self)

    def matches(self, version):
        if self.op == "=":
            return version == self.version
        if self.op == ">":
            return version > self.version
        if self.op == ">=":
            return version >= self.version
        if self.op == "<":
            return version < self.version
        if self.op == "<=":
            return version <= self.version
        raise SemverError("internal: unknown comparator %r" % self.op)


def _parse_partial(text):
    """'1.2.x' -> (1, 2, None, ()). Missing or wildcard parts become None."""
    core = text
    if "+" in core:
        core, _, _build = core.partition("+")        # build never affects a range

    prerelease = ()
    if "-" in core:
        core, _, pre_text = core.partition("-")
        prerelease = tuple(pre_text.split("."))
        for identifier in prerelease:
            if not identifier:
                raise SemverError("%r has an empty prerelease identifier" % text)
            if identifier.isdigit() and len(identifier) > 1 and identifier[0] == "0":
                raise SemverError("%r: numeric prerelease identifier %r has a leading zero"
                                  % (text, identifier))

    if core in _WILDCARDS:
        if prerelease:
            raise SemverError("%r needs a version before its prerelease" % text)
        return (None, None, None, ())

    parts = core.split(".")
    if len(parts) > 3:
        raise SemverError("%r has more than three version parts" % text)

    numbers = []
    for index, part in enumerate(parts):
        if part in _WILDCARDS:
            # A wildcard is only meaningful at the end: 1.x.3 is not a range.
            if any(p not in _WILDCARDS for p in parts[index:]):
                raise SemverError("%r has a wildcard before a number" % text)
            numbers.extend([None] * (3 - index))
            break
        if not part.isdigit():
            raise SemverError("%r is not a number in %r" % (part, text))
        if len(part) > 1 and part[0] == "0":
            raise SemverError("%r has a leading zero" % text)
        numbers.append(int(part))

    while len(numbers) < 3:
        numbers.append(None)

    if prerelease and any(part is None for part in numbers):
        raise SemverError("%r needs a full major.minor.patch before a prerelease" % text)

    return (numbers[0], numbers[1], numbers[2], prerelease)


def _x_range(major, minor, patch, prerelease):
    """1.x -> >=1.0.0 <2.0.0, and 1.2.x -> >=1.2.0 <1.3.0."""
    if major is None:
        return []
    if prerelease:
        return [Comparator("=", Version(major, minor, patch, prerelease))]
    if minor is None:
        return [Comparator(">=", Version(major, 0, 0)), Comparator("<", Version(major + 1, 0, 0))]
    if patch is None:
        return [Comparator(">=", Version(major, minor, 0)), Comparator("<", Version(major, minor + 1, 0))]
    return [Comparator("=", Version(major, minor, patch))]


def _caret_range(major, minor, patch, prerelease):
    """^1.2.3 -> >=1.2.3 <2.0.0, but ^0.2.3 -> >=0.2.3 <0.3.0.

    The caret holds the leftmost non-zero part, so 0.x versions are much more
    tightly pinned than 1.x ones. When every specified part is zero, the last
    specified part is the one that moves.
    """
    specified = [p for p in (major, minor, patch) if p is not None]
    lower = Version(major, minor or 0, patch or 0, prerelease)

    index = None
    for i, value in enumerate((major, minor, patch)):
        if value is None:
            break
        if value != 0:
            index = i
            break
    if index is None:
        index = len(specified) - 1

    upper_parts = [major, minor or 0, patch or 0]
    upper_parts[index] += 1
    for i in range(index + 1, 3):
        upper_parts[i] = 0

    return [Comparator(">=", lower), Comparator("<", Version(*upper_parts))]


def _tilde_range(major, minor, patch, prerelease):
    """~1.2.3 and ~1.2 -> >=1.2.0 <1.3.0; ~1 -> >=1.0.0 <2.0.0."""
    lower = Version(major, minor or 0, patch or 0, prerelease)
    if minor is None:
        upper = Version(major + 1, 0, 0)
    else:
        upper = Version(major, minor + 1, 0)
    return [Comparator(">=", lower), Comparator("<", upper)]


def _expand_token(token):
    if token in _WILDCARDS:
        return []

    match = re.match(r"^(>=|<=|>|<|=|\^|~)?(.*)$", token)
    op, rest = match.group(1) or "", match.group(2)
    if not rest:
        raise SemverError("range %r has an operator with no version" % token)

    major, minor, patch, prerelease = _parse_partial(rest)

    if op == "^":
        return _caret_range(major, minor, patch, prerelease)
    if op == "~":
        return _tilde_range(major, minor, patch, prerelease)
    if op == "" or op == "=":
        return _x_range(major, minor, patch, prerelease)

    # >=, >, <, <= need a version to compare against; pad missing parts with 0.
    if major is None:
        raise SemverError("%r needs a version" % token)
    return [Comparator(op, Version(major, minor or 0, patch or 0, prerelease))]


class Range:
    """One or more comparator groups, OR'd together."""

    def __init__(self, groups, text=""):
        self.groups = groups
        self.text = text

    def __str__(self):
        if not self.groups or all(not group for group in self.groups):
            return "*"
        return " || ".join(
            " ".join(str(c) for c in group) if group else "*" for group in self.groups)

    def __repr__(self):
        return "Range(%r)" % str(self)

    def matches(self, version):
        return any(self._group_matches(group, version) for group in self.groups)

    def _group_matches(self, group, version):
        for comparator in group:
            if not comparator.matches(version):
                return False

        if version.prerelease:
            # A prerelease is only in range when the range asked for a prerelease
            # on the same major.minor.patch. Otherwise "^1.0.0" would silently
            # match "1.0.1-alpha", which nobody wants.
            return any(c.version.prerelease and
                       (c.version.major, c.version.minor, c.version.patch) ==
                       (version.major, version.minor, version.patch)
                       for c in group)
        return True


def parse_range(text):
    text = text.strip()
    if not text:
        raise SemverError("empty range")

    groups = []
    for part in text.split("||"):
        part = part.strip()
        if not part:
            raise SemverError("empty alternative in range %r" % text)

        hyphen = re.match(r"^(\S+)\s+-\s+(\S+)$", part)
        if hyphen:
            lower = Version.parse(hyphen.group(1))
            upper = Version.parse(hyphen.group(2))
            if lower > upper:
                raise SemverError("hyphen range %r runs backwards" % part)
            groups.append([Comparator(">=", lower), Comparator("<=", upper)])
            continue

        comparators = []
        for token in part.split():
            comparators.extend(_expand_token(token))
        groups.append(comparators)

    return Range(groups, text)


# ----------------------------------------------------------------------
# command line
# ----------------------------------------------------------------------

def _usage(stream=sys.stdout):
    print("usage: semver.py compare A B | sort V... | satisfies V RANGE | "
          "max RANGE V... | bump V major|minor|patch | range RANGE", file=stream)


def main(argv):
    if len(argv) < 2:
        _usage(sys.stderr)
        return 2

    command = argv[1]
    args = argv[2:]

    try:
        if command == "compare":
            if len(args) != 2:
                _usage(sys.stderr)
                return 2
            a, b = Version.parse(args[0]), Version.parse(args[1])
            print(-1 if a < b else (0 if a == b else 1))
            return 0

        if command == "sort":
            if not args:
                _usage(sys.stderr)
                return 2
            for version in sorted(Version.parse(a) for a in args):
                print(version)
            return 0

        if command == "satisfies":
            if len(args) != 2:
                _usage(sys.stderr)
                return 2
            ok = parse_range(args[1]).matches(Version.parse(args[0]))
            print("yes" if ok else "no")
            return 0 if ok else 1

        if command == "max":
            if len(args) < 2:
                _usage(sys.stderr)
                return 2
            rng = parse_range(args[0])
            candidates = [Version.parse(a) for a in args[1:]]
            matching = [v for v in candidates if rng.matches(v)]
            if not matching:
                print("none of the versions match %r" % args[0], file=sys.stderr)
                return 1
            print(max(matching))
            return 0

        if command == "bump":
            if len(args) != 2:
                _usage(sys.stderr)
                return 2
            print(Version.parse(args[0]).bump(args[1]))
            return 0

        if command == "range":
            if len(args) != 1:
                _usage(sys.stderr)
                return 2
            print(parse_range(args[0]))
            return 0

    except SemverError as err:
        print("semver: %s" % err, file=sys.stderr)
        return 1

    _usage(sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
