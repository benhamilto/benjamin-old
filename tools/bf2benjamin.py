#!/usr/bin/env python3
"""Translate a Brainfuck program into Benjamin.

Each Brainfuck command becomes one "benjamin" word. Line breaks are kept,
long lines are wrapped at eight words, and any other text on a line is moved
after a `#` so a stray "benjamin" in it can't run as code.

Usage: bf2benjamin.py INPUT.bf > OUTPUT.benjamin
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from benjamin import OP_TO_WORD  # noqa: E402

WORDS_PER_LINE = 8


def words_to_lines(words, comment=""):
    """Lay out words eight to a line; put the comment after the first line."""
    lines = [" ".join(words[i:i + WORDS_PER_LINE]) for i in range(0, len(words), WORDS_PER_LINE)]
    if comment:
        if lines:
            lines[0] += f"  # {comment}"
        else:
            lines = [f"# {comment}"]
    return lines


def translate(bf_source):
    out_lines = []
    for line in bf_source.splitlines():
        words = [OP_TO_WORD[ch] for ch in line if ch in OP_TO_WORD]
        comment = " ".join("".join(ch for ch in line if ch not in OP_TO_WORD).split())
        out_lines.extend(words_to_lines(words, comment) or [""])
    return "\n".join(out_lines) + "\n"


def main():
    if len(sys.argv) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    with open(sys.argv[1], encoding="utf-8") as f:
        sys.stdout.write(translate(f.read()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
