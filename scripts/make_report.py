#!/usr/bin/env python3
#
# Write the results of a test run as Markdown: a summary, then the results of
# each test in the given order.
#
# Usage: make_report.py <output directory> <tests directory> <test name> [<test name> ...]
#
# Reads from the output directory:
#   perflogs/  the status, message and duration of each permutation
#   reports/   the nodes of each test's allocation ("Nodes: ..." and "## <name>" lines)
#   stdio/     the output of each permutation, to detect Slurm time limits, and
#              the nodes it ran on, from scripts/task_prolog.sh
# and the description and parameters of each test from its YAML file.
#
# A message of the form "<name> <value>; <name> <value>; ..." is shown as a
# table with a column for each name. Consecutive tests without parameters with
# the same first word in their names and the same message names, such as the
# pytorch-* tests, share one table.

import ast
import csv
import json
import math
import re
import sys
from pathlib import Path

import yaml

# unframe's own error messages and the time limit note, which aren't split
# into columns even if they contain "; "
ERROR = re.compile(r"^(?:(?:spec|exec|parse|validate) error\b|timeout$|Slurm (?:job|step) time limit reached\b)")
# A limit in a message, such as "(< 10)" or "(>= 200 tok/s)"
LIMIT = re.compile(r" \([<>]=?[^()]*\)")
# Slurm's error in the output of a step that it cancelled at the time limit of
# the step or of the job (allocation), such as "*** STEP 24257256.0 ON
# nid005223 CANCELLED AT 2026-12-04T10:12:56 DUE TO TIME LIMIT ***"
TIME_LIMIT = re.compile(r"\*\*\* (JOB|STEP) \S+ ON \S+ CANCELLED AT \S+ DUE TO TIME LIMIT")
# The line that ends the output of a permutation in unframe's stdio files
SECTION_END = re.compile(r"#{40}\n(?=params:\n|\Z)")
# The nodes of a job step in its output, from scripts/task_prolog.sh, such
# as "Nodes: nid[005171-005172]", or "0: Nodes: ..." with srun --label
STEP_NODES = re.compile(r"^(?:\d+: )?Nodes: (\S+)$", re.MULTILINE)

NO_RESULTS = "No results, see the error output of the test run"

# Without parse, unframe keeps a test's whole output in the perflog
csv.field_size_limit(2**31 - 1)


#
# Tables
#


def format_table(columns, rows, param_align="---:"):
    """Return the lines of a Markdown table, with the parameters aligned right
    by default. The last column is the message."""
    nparams = len(columns) - 2
    columns, rows = split_messages(columns, rows)
    align = [param_align] * nparams + [":---"] * (len(columns) - nparams)
    return (
        ["| " + " | ".join(columns) + " |", "|" + "|".join(align) + "|"]
        + ["| " + " | ".join(f.replace("|", "\\|") for f in row) + " |" for row in rows]
    )


def parse_message(message):
    """Return the names and values of a message of the form
    "<name> <value>; <name> <value>; ...", or None for other messages. A
    message with one name counts only if its value starts with a digit, so
    that a message such as "bandwidth not parsed" stays whole."""
    if ERROR.match(message):
        return None
    parts = [p.split(None, 1) for p in message.split("; ")]
    if all(len(p) == 2 for p in parts) and (len(parts) > 1 or parts[0][1][:1].isdigit()):
        return [p[0] for p in parts], [p[1] for p in parts]
    return None


def split_messages(columns, rows):
    """Split messages of the form "<name> <value>; <name> <value>; ..." into a
    column for each name. A message that doesn't have the names of the first
    such message, for example an error, is kept whole in the first column."""
    parsed = [parse_message(row[-1]) for row in rows]
    names = next((list(p[0]) for p in parsed if p), None)
    if names is None:
        return columns, rows

    split = [bool(p) and p[0] == names for p in parsed]
    blank = [""] * (len(names) - 1)
    values = [p[1] if s else [row[-1]] + blank for row, p, s in zip(rows, parsed, split)]

    # Move a limit that is the same in every split message, such as "(< 10 s)",
    # from the values to the column's name. Messages kept whole don't count.
    for j in range(len(names)):
        found = [LIMIT.search(v[j]) for v, s in zip(values, split) if s]
        limits = {m.group(0) if m else None for m in found}
        if len(limits) == 1 and None not in limits:
            limit = limits.pop()
            names[j] += limit
            for v, s in zip(values, split):
                if s:
                    v[j] = v[j].replace(limit, "", 1)

    return columns[:-1] + names, [row[:-1] + v for row, v in zip(rows, values)]


def cell(message):
    """The message on one line, for a table cell."""
    return " ".join(line.strip() for line in message.splitlines() if line.strip())


def duration(seconds):
    """The duration, such as "4 min 5 s"."""
    minutes, seconds = divmod(round(seconds), 60)
    return f"{minutes} min {seconds} s" if minutes else f"{seconds} s"


def anchor(heading, seen):
    """The link target of a heading, as GitHub makes it. A heading that has
    been seen before gets a number."""
    target = re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")
    seen[target] = seen.get(target, -1) + 1
    return f"{target}-{seen[target]}" if seen[target] else target


#
# Tests
#


class Test:
    """A test and its results."""

    def __init__(self, name, spec, nodes, rows):
        params = spec.get("params") or {}
        self.name = name
        self.prefix = name.split("-")[0]
        self.description = spec.get("description", "").strip()
        self.params = list(params)
        self.permutations = math.prod(len(values) for values in params.values())
        self.nodes = nodes  # The nodes of the test's allocation, or None
        self.rows = rows  # The perflog's row for each permutation that ran

        # The status and message of a test without parameters, if the message
        # fits on one line
        self.result = None
        if not self.params and len(rows) == 1:
            message = rows[0]["message"].strip()
            if message and "\n" not in message:
                self.result = (rows[0]["status"], message)
        # The names in the message, if it is of the form "<name> <value>; ..."
        parsed = self.result and parse_message(self.result[1])
        self.metrics = parsed[0] if parsed else None

        self.failed = sum(row["status"] != "PASS" for row in rows)
        self.passed = len(rows) >= self.permutations and not self.failed

    def heading(self):
        if self.permutations > 1:
            return f"{self.name} ({self.permutations} permutations)"
        return self.name

    def problems(self):
        """Why the test didn't pass, for the summary."""
        if not self.rows:
            return ["no results"]
        problems = []
        if len(self.rows) < self.permutations:
            problems.append(f"results for {len(self.rows)} of {self.permutations} permutations")
        if self.failed and self.permutations > 1:
            problems.append(f"{self.failed} of {self.permutations} permutations failed")
        limited = [row["time_limit"] for row in self.rows if row.get("time_limit")]
        if self.permutations > 1 and limited:
            problems.append(f"{len(limited)} of {self.permutations} permutations reached a Slurm time limit")
        elif limited:
            problems.append(f"Slurm {limited[0]} time limit reached")
        elif self.result and self.result[0] != "PASS":
            # The failed parts of a message such as "load 312 s (< 300 s) (FAIL); ..."
            for part in self.result[1].split("; "):
                if part.endswith(" (FAIL)"):
                    problems.append(part.removesuffix(" (FAIL)"))
                elif part.endswith(" not parsed"):
                    problems.append(part)
        return problems


def read_specs(tests_dir):
    """Return the YAML specifications of the tests by name."""
    specs = {}
    for path in sorted(Path(tests_dir).glob("*.yaml")):
        try:
            spec = yaml.safe_load(path.read_text())
        except yaml.YAMLError as e:
            print(f"make_report.py: skipping {path}: {e}", file=sys.stderr)
            continue
        if isinstance(spec, dict):
            specs[spec.get("name") or path.stem] = spec
        else:
            print(f"make_report.py: skipping {path}: not a test specification", file=sys.stderr)
    return specs


def read_nodes(reports_dir):
    """Return the nodes of each test's allocation by name."""
    nodes = {}
    for report in Path(reports_dir).glob("*.md"):
        lines = report.read_text().splitlines()
        if lines and lines[0].startswith("Nodes:"):
            for line in lines[1:]:
                if line.startswith("## "):
                    nodes[line[3:].split(" (")[0]] = lines[0].removeprefix("Nodes:").strip()
    return nodes


def read_perflog(output_dir, name):
    """Return the parameters, status, message and duration of each permutation
    of the test that ran."""
    rows = []
    for path in sorted(Path(output_dir).glob(f"perflogs/*/{name}.csv")):
        with path.open(newline="") as f:
            for row in csv.DictReader(f):
                message = row["message"]
                # unframe keeps the reason for an exec error in the results
                if message == "exec error":
                    try:
                        message += ": " + json.loads(row["results"])["error"]
                    except (ValueError, KeyError, TypeError):
                        pass
                rows.append({
                    "params": json.loads(row["params"] or "{}"),
                    "status": row["status"],
                    "message": message,
                    "duration": float(row["duration_s"]),
                })
    return rows


def read_stdio(output_dir, name):
    """Return the parameters and output of each permutation of the test that
    ran. In unframe's stdio files, the output of a permutation starts with
    "params:" and a line with the parameters, and ends with a line of 40 "#"."""
    sections = []
    for path in sorted(Path(output_dir).glob(f"stdio/*/{name}.out")):
        for section in SECTION_END.split(path.read_text(errors="replace")):
            lines = section.split("\n", 2)
            if len(lines) < 2 or lines[0] != "params:":
                continue
            try:
                params = ast.literal_eval(lines[1])
            except (ValueError, SyntaxError):
                continue
            sections.append((params, section))
    return sections


def step_nodes(sections):
    """The nodes of the job steps of a test, from their outputs, or None for
    outputs without them, such as from older runs."""
    found = []
    for _, output in sections:
        for nodes in STEP_NODES.findall(output):
            if nodes not in found:
                found.append(nodes)
    return ", ".join(found) or None


def mark_time_limits(rows, sections):
    """Fail each permutation whose output shows that Slurm cancelled it at a
    time limit, and note the time limit at the start of its message. The rows
    and outputs of the permutations are matched by their parameters, in
    order."""
    for row in rows:
        # unframe doesn't run a permutation with a spec error, so it has no output
        if row["message"].startswith("spec error"):
            continue
        i = next((i for i, (params, _) in enumerate(sections) if params == row["params"]), None)
        if i is None:
            continue
        match = TIME_LIMIT.search(sections.pop(i)[1])
        if not match:
            continue

        row["time_limit"] = match.group(1).lower()
        row["status"] = "FAIL"
        note = f"Slurm {row['time_limit']} time limit reached"
        message = row["message"]
        if not message.strip():
            row["message"] = note
        elif message.startswith("\n"):
            # A message that starts on a line of its own, such as a code block
            row["message"] = note + message
        else:
            row["message"] = f"{note}; {message}"


def group_tests(tests):
    """Split the tests into groups of consecutive tests that are shown in one
    table: tests without parameters, whose names start with the same word and
    whose messages have the same names. A message without the names, such as
    an error, doesn't end the group, if at least two tests in the group have
    the names. Every other test is a group of its own."""
    groups = []
    for test in tests:
        if groups and fits(groups[-1], test):
            groups[-1].append(test)
        else:
            groups.append([test])
    return [g for group in groups
            for g in ([group] if sum(bool(test.metrics) for test in group) >= 2 else [[test] for test in group])]


def fits(group, test):
    """Whether the test can be shown in the same table as the group."""
    names = next((t.metrics for t in group if t.metrics), None)
    return (
        group[0].result is not None
        and test.result is not None
        and test.prefix == group[0].prefix
        and (test.metrics is None or names in (None, test.metrics))
    )


def test_section(test):
    """Return the heading and lines of a test's results."""
    info = []
    if test.nodes:
        info.append(f"Nodes: {test.nodes}")
    if test.rows:
        info.append(f"Duration: {duration(sum(row['duration'] for row in test.rows))}")
    lines = ["<br>\n".join(info)] if info else []
    if test.description:
        lines += ["", test.description]
    lines.append("")

    if not test.rows:
        lines.append(NO_RESULTS)
    elif test.params:
        rows = [
            [str(row["params"].get(k, "")) for k in test.params] + [row["status"], cell(row["message"])]
            for row in test.rows
        ]
        lines += format_table(test.params + ["status", "message"], rows)
    elif test.metrics:
        lines += format_table(["status", "message"], [list(test.result)])
    else:
        for row in test.rows:
            message = row["message"].rstrip()
            # A message that starts on a line of its own, such as a table,
            # comes after a blank line
            separator = "\n" if message.startswith("\n") else " "
            lines.append(f"[{row['status']}]{separator}{message}".rstrip())

    if 0 < len(test.rows) < test.permutations:
        lines += ["", f"Only {len(test.rows)} of {test.permutations} permutations have results, "
                      "see the error output of the test run"]
    return test.heading(), lines


def group_section(group):
    """Return the heading and lines of a table of the results of the tests,
    with a row for each test."""
    rows = [
        [test.name, test.nodes or "unknown", duration(test.rows[0]["duration"]), *test.result]
        for test in group
    ]
    columns = ["test", "nodes", "duration", "status", "message"]
    return f"{group[0].prefix} ({len(group)} tests)", format_table(columns, rows, ":---")


def main():
    output_dir, tests_dir, names = Path(sys.argv[1]), sys.argv[2], sys.argv[3:]
    specs = read_specs(tests_dir)
    nodes = read_nodes(output_dir / "reports")
    tests = []
    for name in names:
        rows = read_perflog(output_dir, name)
        outputs = read_stdio(output_dir, name)
        # The nodes the test ran on, or else those of its allocation
        test_nodes = step_nodes(outputs) or nodes.get(name)
        mark_time_limits(rows, outputs)
        tests.append(Test(name, specs.get(name, {}), test_nodes, rows))

    # The sections of the report, and the link target of each test
    sections = []
    targets = {}
    seen = {"summary": 0}
    for group in group_tests(tests):
        heading, lines = group_section(group) if len(group) > 1 else test_section(group[0])
        target = anchor(heading, seen)
        targets.update((test.name, target) for test in group)
        sections.append((heading, lines))

    failed = [test for test in tests if not test.passed]
    report = ["", "## Summary", "", f"{len(tests) - len(failed)} of {len(tests)} tests passed."]
    if failed:
        report += ["", "Failed:", ""]
        for test in failed:
            problems = test.problems()
            report.append(f"- [{test.name}](#{targets[test.name]})" + (": " + "; ".join(problems) if problems else ""))
    for heading, lines in sections:
        report += ["", f"## {heading}", "", "\n".join(lines).rstrip()]
    print("\n".join(report))


if __name__ == "__main__":
    main()
