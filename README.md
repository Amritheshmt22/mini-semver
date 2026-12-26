# mini-semver

Semantic versions and version ranges, in one Python file. Two jobs, kept
separate: a **version** has one defined ordering (semver 2.0.0 spells it out),
and a **range** is a pattern that matches versions.

```
$ python3 semver.py sort 1.0.0 1.0.0-rc.1 1.0.0-beta.11 1.0.0-beta.2 1.0.0-beta \
                       1.0.0-alpha.beta 1.0.0-alpha.1 1.0.0-alpha
1.0.0-alpha
1.0.0-alpha.1
1.0.0-alpha.beta
1.0.0-beta
1.0.0-beta.2
1.0.0-beta.11
1.0.0-rc.1
1.0.0
```

That is the example from the semver 2.0.0 specification itself, and getting it
right is the point of the project: `beta.2` comes before `beta.11` because the
numbers are compared as numbers, and a release sorts above every prerelease of
the same version.

## What it does

- Parses `MAJOR.MINOR.PATCH[-prerelease][+build]`, rejecting the things the spec
  rejects: two-part versions, leading zeros, empty identifiers.
- Compares versions by the spec's precedence rules. Build metadata is kept and
  ignored for ordering.
- Parses ranges in the npm style people actually type:

| range | means |
| --- | --- |
| `1.2.3` | exactly 1.2.3 |
| `^1.2.3` | >=1.2.3 <2.0.0 |
| `^0.2.3` | >=0.2.3 <0.3.0 |
| `~1.2.3` | >=1.2.3 <1.3.0 |
| `1.2.x`, `1.x`, `*` | >=1.2.0 <1.3.0, >=1.0.0 <2.0.0, anything |
| `>=1.0.0 <2.0.0` | both, and-ed |
| `1.2.3 - 2.0.0` | >=1.2.3 <=2.0.0 |
| `^1.0.0 \|\| ^2.0.0` | either |

- Excludes prereleases from a range unless the range mentions a prerelease on the
  same `major.minor.patch`, which is the npm rule.
- Bumps versions, and answers `compare`, `sort`, `satisfies`, `max`, `range`.

## How it works

**Ordering** is a key, not a chain of ifs. A version becomes

```
(major, minor, patch, prerelease_key)
```

and `prerelease_key` is `(1,)` for a release, or `(0, identifiers)` for a
prerelease, where each identifier is `(0, number, "")` if it is numeric and
`(1, 0, text)` if it is not. That single encoding handles all four rules of the
spec at once:

- a release beats any prerelease of the same version (the leading `1` vs `0`)
- numeric identifiers sort below alphanumeric ones (`0` vs `1` as the first element)
- numeric identifiers compare as numbers (`beta.2` < `beta.11`)
- when everything else is equal, the shorter list is smaller (`alpha` < `alpha.1`)

Python compares tuples element by element, so `sorted()` and `<` just work, and
there is one definition of the ordering rather than four.

**Ranges** parse into groups of comparators. A range is a list of groups (split
on `||`); a group is a list of comparators that must all hold. Each written form
is expanded at parse time:

```
$ python3 semver.py range "^1.2.3"
>=1.2.3 <2.0.0
$ python3 semver.py range "^0.0.3"
>=0.0.3 <0.0.4
$ python3 semver.py range "~1.2"
>=1.2.0 <1.3.0
$ python3 semver.py range "1.2.3 - 2.0.0"
>=1.2.3 <=2.0.0
```

The caret is the part worth slowing down for. It holds the leftmost **non-zero**
part, so `^1.2.3` floats up to `<2.0.0` but `^0.2.3` only floats to `<0.3.0`:

| range | lower | upper |
| --- | --- | --- |
| `^1.2.3` | 1.2.3 | 2.0.0 |
| `^0.2.3` | 0.2.3 | 0.3.0 |
| `^0.0.3` | 0.0.3 | 0.0.4 |
| `^0.0` | 0.0.0 | 0.1.0 |

**Prereleases in ranges.** A prerelease version only matches when the group
contains a comparator with a prerelease on the same `major.minor.patch`:

```
$ python3 semver.py satisfies 1.0.1-alpha "^1.0.0"
no
$ python3 semver.py satisfies 1.0.0-alpha.2 "^1.0.0-alpha.1"
yes
```

Without that rule, `^1.0.0` would match `1.0.1-alpha`, and every "latest 1.x"
lookup would start offering prereleases.

## Run it

```bash
python3 semver.py compare 1.0.0 1.0.1          # -1
python3 semver.py sort 1.0.0 1.0.0-alpha       # ascending
python3 semver.py satisfies 1.2.3 "^1.0.0"     # yes, exit 0
python3 semver.py max "^1.2.0" 1.1.9 1.9.9 2.0.0
python3 semver.py range "^0.2.3"
python3 semver.py bump 1.2.3 minor             # 1.3.0
sh tests/run_tests.sh                          # 31 tests
```

No dependencies beyond the Python 3 standard library.

## Real output

```
$ python3 semver.py max "^1.2.0" 1.1.9 1.2.0 1.9.9 2.0.0
1.9.9

$ python3 semver.py max "^3.0.0" 1.0.0
none of the versions match '^3.0.0'
$ echo $?
1

$ python3 semver.py compare 1.0.0+build.1 1.0.0+build.2
0

$ python3 semver.py compare 1.0.0-alpha 1.0.0-alpha.1
-1

$ python3 semver.py bump 1.2.3-alpha.4 patch
1.2.3

$ python3 semver.py compare 1.2 1.0.0
semver: '1.2' is not a version (want MAJOR.MINOR.PATCH[-pre][+build])
$ echo $?
1
```

Bumps, all six cases:

| version | major | minor | patch |
| --- | --- | --- | --- |
| `1.2.3` | `2.0.0` | `1.3.0` | `1.2.4` |
| `1.2.3-alpha.4` | `2.0.0` | `1.3.0` | `1.2.3` |

A patch bump off a prerelease lands on the release itself, which is the npm
behaviour and the reason `1.2.3-alpha.4` and `1.2.3` are adjacent in a release
process.

## Tests

31 tests in `tests/test_semver.py`, run with `sh tests/run_tests.sh`:

- the spec's own ordering chain, asserted pairwise
- build metadata ignored; numeric before alphanumeric; `beta.2` before `beta.11`
- nine valid version shapes and thirteen invalid ones
- every range form, including the four caret rows above
- prerelease exclusion and inclusion
- eleven malformed ranges
- bumps, including the prerelease case
- the command line: exit codes for match, no match, bad version, bad usage

## Bugs this caught in itself

**1. `bump patch` never incremented the patch.** The code special-cased a
prerelease (`1.2.3-alpha` → `1.2.3`) and then applied that same branch to every
version, so `bump 1.2.2 patch` returned `1.2.2`. The test caught it because it
checked a non-prerelease case as well as the prerelease one.

**2. Ranges could not mention a prerelease at all.** `^1.0.0-alpha.1` — an
ordinary thing to write — failed with "a range comparator cannot carry a
prerelease on a partial version", because the partial-version parser rejected any
`-` before checking whether the version was complete. The parser now splits off
the prerelease first and only rejects it when a part is missing.

**3. One of my own tests asserted the bug.** The first version of the bump test
expected `bump 1.2.3 patch` to return `1.2.3`, which is what the buggy code did.
A test written by watching the implementation agrees with the implementation,
including its mistakes; the fix was to write down what npm actually does and
check against that.

## Limits

- The semver spec does not define ranges, so the range rules here are the npm
  conventions. Yarn, Cargo and Poetry each differ in small ways (`~1.2` means
  different things in Cargo, and `^0.0.3` is spelled `~0.0.3` there).
- Hyphen ranges need full versions on both sides (`1.2.3 - 2.0.0`); a partial
  upper bound like `1.2 - 2.3` is rejected rather than guessed at.
- No `!=` or `<>` comparators, and no `||` inside a comparator group.
- No lockfile, no registry, no resolution across a dependency tree: this is
  version arithmetic, not a package manager.
- Prerelease identifiers are compared as ASCII text, as the spec says; no locale
  collation.
- Build metadata is parsed and printed but never compared, which is what the spec
  requires and still surprises people.

## What I learned

- Encoding the ordering as a key is what made the prerelease rules easy. Four
  separate comparison rules collapsed into one tuple shape, and the tests for
  each rule are just `<` assertions.
- The caret is the most misunderstood operator in packaging, and it is
  misunderstood because `0.x` behaves differently from `1.x`. Writing the table
  out before the code would have saved the second attempt at `_caret_range`.
- Prerelease filtering in ranges is a rule nobody remembers but everybody depends
  on: without it, "the latest 1.x" quietly starts returning release candidates.
- A test derived from the implementation only proves the implementation is
  consistent with itself. Two of the three bugs here were caught by writing down
  the expected behaviour first, and one was caused by not doing that.

## AI assistance

Built with an AI coding agent (Instinct), directed and reviewed by Amrithesh Mt:
the parser, the ordering key, the range expansion, the tests and this README were
produced in that session, and every output above is copied from real runs of this
code. It is not a copy of an existing library. The bugs listed above were real
failures hit while building it, kept in rather than tidied away.
