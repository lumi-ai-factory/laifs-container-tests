#!/usr/bin/env python3
#
# List the unframe tests that have a tag, in the order unframe runs them.
#
# Usage: list_tests.py <tests directory> <tag>
#        list_tests.py <tests directory> <tag> <single-node groups> <output directory>
#
# Prints "<name> <nodes>" for each test. Nodes come from --nodes or -N in the
# test's job, and are 0 if the job doesn't set them.
#
# With the number of single-node groups and the output directory of earlier
# runs, prints instead the groups of tests to run in parallel allocations, a
# line "<single|multi> <name> [<name> ...]" for each:
#
# - Tests that need one node are split into groups that take about as long as
#   each other: the longest test first, each into the group with the least
#   work so far. A test's duration comes from its most recent run in the output
#   directory. A test that hasn't run before counts as the median duration of
#   the others.
# - Tests that need more nodes, or don't set them, are in one multi-node group.

import csv
import re
import statistics
import sys
from pathlib import Path

import yaml


def list_tests(tests_dir, tag):
    """Return the name and nodes of each test with the tag."""
    tests = []
    for p in sorted(Path(tests_dir).glob("*.yaml")):
        try:
            spec = yaml.safe_load(p.read_text())
        except Exception:
            continue
        if tag not in spec.get("tags", []):
            continue
        m = re.search(r"(?:--nodes[= ]|-N ?)(\d+)", " ".join(map(str, spec.get("job", []))))
        tests.append((spec["name"], int(m.group(1)) if m else 0))
    return tests


def durations(output_dir):
    """Return the duration of each test's most recent run in the output
    directory, out/<release>/<start time>/perflogs/<system>/<test>.csv."""
    found = {}
    # The start times sort in the order of the runs
    for path in sorted(Path(output_dir).glob("*/*/perflogs/*/*.csv"), key=lambda p: p.parts[-4]):
        try:
            with path.open(newline="") as f:
                found[path.stem] = sum(float(row["duration_s"]) for row in csv.DictReader(f))
        except (OSError, KeyError, ValueError):
            continue
    return found


def groups(tests, ngroups, output_dir):
    """Return the multi-node group and the single-node groups of the tests."""
    multi = [name for name, nodes in tests if nodes != 1]
    single = [name for name, nodes in tests if nodes == 1]

    known = durations(output_dir)
    default = statistics.median(known.values()) if known else 1.0
    duration = {name: known.get(name, default) for name in single}

    work = [0.0] * ngroups
    members = [[] for _ in range(ngroups)]
    # sorted() keeps the order of tests with the same duration
    for name in sorted(single, key=lambda name: -duration[name]):
        g = work.index(min(work))
        work[g] += duration[name]
        members[g].append(name)
    # The tests of each group in the order unframe runs them
    return multi, [sorted(m, key=single.index) for m in members if m]


def main():
    tests = list_tests(sys.argv[1], sys.argv[2])
    if len(sys.argv) == 3:
        for name, nodes in tests:
            print(name, nodes)
        return

    ngroups = int(sys.argv[3])
    if ngroups < 1:
        sys.exit("list_tests.py: the number of single-node groups must be at least 1")
    multi, single = groups(tests, ngroups, sys.argv[4])
    if multi:
        print("multi", *multi)
    for group in single:
        print("single", *group)


if __name__ == "__main__":
    main()
