#!/usr/bin/env python3
#
# Merge unframe reports from several allocations into one report.
#
# Usage: merge_reports.py <report directory> <test name> [<test name> ...]
#
# Each *.md file in the report directory starts with a "Nodes: ..." line,
# followed by unframe's output. The tests are printed in the given order, with
# the nodes of their allocation under each test's heading.
#
# unframe prints the results of tests with parameters as plain text in
# 14-character columns, which Markdown shows as one paragraph and longer
# values overflow. These are converted to Markdown tables.

import re
import sys
from pathlib import Path

STATUS = re.compile(r"^\[(PASS|FAIL)\]$")
# A limit in a message, such as "(< 10)" or "(>= 200 tok/s)"
LIMIT = re.compile(r" \([<>]=?[^()]*\)")


def is_header(line):
    """Whether the line is unframe's table header: the parameter names,
    "status" and "message", each right-aligned to 14 characters."""
    columns = line.split()
    return len(columns) > 2 and line.endswith(" " * 9 + "status" + " " * 8 + "message")


def markdown_table(lines):
    """Convert unframe's parameter tables in the lines to Markdown tables."""
    out = []
    table = None  # (columns, rows) of the table being read
    for line in lines:
        # A table ends at an empty line or the next test
        if table and line.strip() and not line.startswith("## "):
            add_row(*table, line)
            continue
        if table:
            out += format_table(*table)
            table = None
        if is_header(line):
            table = (line.split(), [])
        else:
            out.append(line)
    if table:
        out += format_table(*table)
    return out


def add_row(columns, rows, line):
    """Add a row "<parameter values> [PASS|FAIL] <message>" to the rows. A line
    that isn't a row continues the message of the previous row."""
    nparams = len(columns) - 2
    *params, status, message = (line.split(None, nparams + 1) + ["", ""])[:nparams + 2]
    if m := STATUS.match(status):
        rows.append(params + [m.group(1), message])
    elif rows:
        rows[-1][-1] += " " + line.strip()


def format_table(columns, rows):
    """Return the lines of a Markdown table, with the parameters aligned right."""
    nparams = len(columns) - 2
    columns, rows = split_messages(columns, rows)
    align = ["---:"] * nparams + [":---"] * (len(columns) - nparams)
    return (
        ["| " + " | ".join(columns) + " |", "|" + "|".join(align) + "|"]
        + ["| " + " | ".join(f.replace("|", "\\|") for f in row) + " |" for row in rows]
    )


def parse_message(message):
    """Return the names and values of a message of the form
    "<name> <value>; <name> <value>; ...", or None for other messages."""
    parts = [p.split(None, 1) for p in message.split("; ")]
    if len(parts) > 1 and all(len(p) == 2 for p in parts):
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

    blank = [""] * (len(names) - 1)
    values = [p[1] if p and p[0] == names else [row[-1]] + blank for row, p in zip(rows, parsed)]

    # Move a limit that is the same in every row of a column, such as
    # "(< 10 s)", from the values to the column's name
    for j, cells in enumerate(list(zip(*values))):
        limits = {m.group(0) for cell in cells if (m := LIMIT.search(cell))}
        if len(limits) == 1:
            limit = limits.pop()
            names[j] += limit
            for v in values:
                v[j] = v[j].replace(limit, "", 1)

    return columns[:-1] + names, [row[:-1] + v for row, v in zip(rows, values)]


blocks = {}
for report in sorted(Path(sys.argv[1]).glob("*.md")):
    lines = report.read_text().splitlines()
    nodes = lines[0] if lines and lines[0].startswith("Nodes:") else "Nodes: unknown"
    name = None
    for line in lines[1:]:
        if line.startswith("## "):
            name = line[3:].split(" (")[0]
            blocks[name] = [line, "", nodes]
        elif name:
            blocks[name].append(line)

for name in sys.argv[2:]:
    block = blocks.get(name, [f"## {name}", "", "No results, see the error output of the test run"])
    print()
    print("\n".join(markdown_table(block)).rstrip())
