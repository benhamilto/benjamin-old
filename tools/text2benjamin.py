#!/usr/bin/env python3
"""Generate a Benjamin program that prints the given text.

It works on one cell, stepping its value from one character to the next.
Large steps use a helper cell to loop: add ten, q times.

Usage: text2benjamin.py "Hello, Benjamin!" > hello.benjamin
"""

import sys


def step(delta):
    sym = "a" if delta > 0 else "m"
    size = abs(delta)
    if size <= 15:
        return sym * size
    q, r = divmod(size, 10)
    # n a*q B N sym*10 n m e N   -> cell 0 changes by 10*q, cell 1 back to 0
    return "n" + "a" * q + "BN" + sym * 10 + "nme" + "N" + sym * r


def generate(text):
    lines = []
    value = 0
    for byte in text.encode("utf-8"):
        delta = (byte - value) % 256
        if delta > 128:
            delta -= 256
        shown = chr(byte) if 32 < byte < 127 and chr(byte) != "#" else f"byte {byte}"
        lines.append(f"{step(delta) + 'j':<34}# {shown}")
        value = byte
    return "\n".join(lines) + "\n"


def main():
    if len(sys.argv) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    sys.stdout.write(generate(sys.argv[1]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
