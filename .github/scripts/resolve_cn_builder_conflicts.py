#!/usr/bin/env python3
"""Resolve the recurring merge conflict in .github/workflows/builder.yml.

Upstream pins the version helper as
``home-assistant/actions/helpers/version@<ref>``.  This fork builds from
``ha-china/actions`` instead (the CN mirror), so every time upstream bumps that
ref the two sides edit the same line and the automatic merge fails.

Rule for each conflict hunk:

* If it is exactly a version-helper ``uses:`` line, keep the upstream ref but
  use the fork: ``ha-china/actions/helpers/version@<ref>``.
* If ``ha-china/actions`` does not expose ``<ref>`` yet (the mirror sync can lag
  behind upstream), keep our current pin so the pipeline never breaks.
* Anything else is left untouched so the caller fails loudly instead of
  silently dropping upstream changes.

Exit code 0 means every hunk was resolved and the file was rewritten.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys

PATH = Path(".github/workflows/builder.yml")
FORK = "https://github.com/ha-china/actions.git"

OURS_RE = re.compile(r"^(\s*uses:\s*)ha-china/actions/helpers/version@(\S+)(.*)$")
THEIRS_RE = re.compile(
    r"^(\s*uses:\s*)home-assistant/actions/helpers/version@(\S+)(.*)$"
)


def fork_has_ref(ref: str) -> bool:
    """Return True when ha-china/actions has a tag or branch named ``ref``."""
    try:
        result = subprocess.run(
            ["git", "ls-remote", FORK, f"refs/tags/{ref}", f"refs/heads/{ref}"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except (OSError, subprocess.SubprocessError):  # fmt: skip
        return False
    return bool(result.stdout.strip())


def split_hunks(lines: list[str]) -> list[list[str] | None]:
    """Split the file into normal chunks and conflict hunks.

    Normal chunks are returned as-is; conflict hunks are returned as
    ``[ours_lines, theirs_lines]`` inside a two-element list marker.
    """
    chunks: list[list[str] | None] = []
    i = 0
    while i < len(lines):
        if not lines[i].startswith("<<<<<<<"):
            chunks.append([lines[i]])
            i += 1
            continue

        i += 1
        ours: list[str] = []
        while i < len(lines) and not lines[i].startswith("======="):
            ours.append(lines[i])
            i += 1
        i += 1  # skip =======
        theirs: list[str] = []
        while i < len(lines) and not lines[i].startswith(">>>>>>>"):
            theirs.append(lines[i])
            i += 1
        i += 1  # skip >>>>>>>
        chunks.append([ours, theirs])  # type: ignore[list-item]
    return chunks


def main() -> int:
    """Rewrite ``builder.yml`` with every auto-resolvable conflict applied."""
    with PATH.open(encoding="utf-8") as handle:
        lines = handle.read().splitlines(keepends=True)

    if not any(line.startswith("<<<<<<<") for line in lines):
        sys.stdout.write("No conflict markers in builder.yml, nothing to do.\n")
        return 0

    output: list[str] = []
    unresolved: list[str] = []

    for chunk in split_hunks(lines):
        if chunk is None or len(chunk) != 2 or not isinstance(chunk[0], list):
            output.extend(chunk)  # type: ignore[arg-type]
            continue

        ours, theirs = chunk  # type: ignore[misc]
        theirs_line = next(
            (line for line in theirs if THEIRS_RE.match(line.rstrip("\r\n"))), None
        )
        if theirs_line is None:
            unresolved.append("".join(["<<<<<<< ours\n", *ours, "=======\n", *theirs]))
            continue

        match = THEIRS_RE.match(theirs_line.rstrip("\r\n"))
        assert match is not None
        indent, ref, rest = match.groups()

        if fork_has_ref(ref):
            sys.stdout.write(
                f"builder.yml: adopting ha-china/actions/helpers/version@{ref}\n"
            )
            output.append(f"{indent}ha-china/actions/helpers/version@{ref}{rest}\n")
            continue

        ours_line = next(
            (line for line in ours if OURS_RE.match(line.rstrip("\r\n"))), None
        )
        if ours_line is not None:
            sys.stdout.write(
                f"builder.yml: ha-china/actions has no ref '{ref}' yet, "
                "keeping the current pin.\n"
            )
            output.append(ours_line if ours_line.endswith("\n") else ours_line + "\n")
        else:
            unresolved.append("".join(["<<<<<<< ours\n", *ours, "=======\n", *theirs]))

    if unresolved:
        sys.stderr.write(
            "Cannot auto-resolve the following builder.yml conflict hunks:\n\n"
        )
        for hunk in unresolved:
            sys.stderr.write(hunk)
        sys.stderr.write("\n")
        return 1

    with PATH.open("w", encoding="utf-8", newline="\n") as handle:
        handle.writelines(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
