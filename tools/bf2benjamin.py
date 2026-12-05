#!/usr/bin/env python3
"""Translate a Brainfuck program into Benjamin.

The layout of the program is kept, so ASCII-art programs keep their shape.
Brainfuck treats any other character as a comment, but in Benjamin a stray
`a`, `e` or `n` in a comment would run as code. So the non-command text on
each line is moved after a `#` at the end of that line.

Usage: bf2benjamin.py INPUT.bf > OUTPUT.benjamin
"""

import sys

BF_TO_BENJAMIN = {
    ">": "n",
    "<": "N",
    "+": "a",
    "-": "m",
    ".": "j",
    ",": "i",
    "[": "B",
    "]": "e",
}


def translate(bf_source):
    out_lines = []
    for line in bf_source.splitlines():
        code = []
        comment = []
        for ch in line:
            if ch in BF_TO_BENJAMIN:
                code.append(BF_TO_BENJAMIN[ch])
            elif ch.isspace():
                code.append(ch)
                comment.append(" ")
            else:
                comment.append(ch)
                code.append(" ")  # keep columns lined up
        code_text = "".join(code).rstrip()
        comment_text = " ".join("".join(comment).split())
        if comment_text:
            code_text = f"{code_text}  # {comment_text}" if code_text else f"# {comment_text}"
        out_lines.append(code_text)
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
