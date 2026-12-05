#!/usr/bin/env python3
"""Generate a Benjamin program that prints the given text.

The program is built in Brainfuck terms, then each command becomes a word.
It works on one cell, stepping its value from one character to the next.
Large steps use a helper cell to loop: add ten, q times.

Usage: text2benjamin.py "Hello, Benjamin!" > hello.benjamin
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from benjamin import OP_TO_WORD  # noqa: E402
from bf2benjamin import words_to_lines  # noqa: E402


def step(delta):
    sym = "+" if delta > 0 else "-"
    size = abs(delta)
    if size <= 15:
        return sym * size
    q, r = divmod(size, 10)
    # >+*q[< sym*10 >-]< sym*r   -> cell 0 changes by 10*q, cell 1 back to 0
    return ">" + "+" * q + "[<" + sym * 10 + ">-]<" + sym * r


def generate(text):
    lines = []
    value = 0
    for byte in text.encode("utf-8"):
        delta = (byte - value) % 256
        if delta > 128:
            delta -= 256
        shown = repr(chr(byte)) if 32 <= byte < 127 else f"byte {byte}"
        words = [OP_TO_WORD[op] for op in step(delta) + "."]
        lines.append("")
        lines.extend(words_to_lines(words, f"print {shown}"))
        value = byte
    return "\n".join(lines[1:]) + "\n"


def main():
    if len(sys.argv) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    sys.stdout.write(generate(sys.argv[1]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
