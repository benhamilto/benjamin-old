#!/usr/bin/env python3
"""Generate bootstrap/benjaminelf.benjamin, a Benjamin compiler written in Benjamin
that writes a native Linux x86-64 executable (no C compiler, no assembler).

Like build_benjaminc.py, this script describes the compiler with the bfasm
assembler (tools/bfasm.py) and the shared front end (frontend.py). The
generated program reads Benjamin source on stdin and writes the bytes of a
static ELF64 executable on stdout. It only ever copies constants:

  1. the fixed prefix (PREFIX): ELF header, program headers, start-up code and
     run-time routines, BLOCKS_OFF bytes in all;
  2. one 16-byte block of machine code per command (BLOCKS), or BAD_BLOCK for a
     "benjamin" with no capital or several;
  3. the 16-byte STOP_BLOCK at the end of the input.

Nothing in the output depends on anything later in the input, so the compiler
writes it in one pass with no seeking and no back-patching. The file size is
stored nowhere, and no loop target is stored either: every block has a tag
byte at offset 15, and the start-up code of the executable pairs Benjamin with
bEnjamin by walking the blocks, patches the two jumps, and reports bad words
and unmatched loops before the program runs. See bootstrap/README.md ("The
native compiler") for the design and for why the ELF header is valid.

The constants were assembled from bootstrap/elfruntime.asm with nasm. nasm is
needed only to check them: `build_benjaminelf.py --check-asm`.

Usage: build_benjaminelf.py [-o OUTPUT]     (default: bootstrap/benjaminelf.benjamin)
       build_benjaminelf.py --check-asm     (compare the constants with nasm's output)
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools"))
from bfasm import Asm  # noqa: E402
sys.path.insert(0, HERE)
import frontend  # noqa: E402

BLOCKS_OFF = 0x300     # file offset of the first command block (the prefix is padded to it)
BLOCK_SIZE = 16
PAD = 0xCC             # filler between the last routine and the first block; never executed

# Prefix: output of `nasm -f bin bootstrap/elfruntime.asm` up to the filler.
_PREFIX = (
    "7f 45 4c 46 02 01 01 00 00 00 00 00 00 00 00 00",  # 0000
    "02 00 3e 00 01 00 00 00 b0 00 40 00 00 00 00 00",  # 0010
    "40 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00",  # 0020
    "00 00 00 00 40 00 38 00 02 00 40 00 00 00 00 00",  # 0030
    "01 00 00 00 07 00 00 00 00 00 00 00 00 00 00 00",  # 0040
    "00 00 40 00 00 00 00 00 00 00 40 00 00 00 00 00",  # 0050
    "00 00 00 04 00 00 00 00 00 00 00 04 00 00 00 00",  # 0060
    "00 10 00 00 00 00 00 00 01 00 00 00 06 00 00 00",  # 0070
    "00 00 00 00 00 00 00 00 00 00 00 05 00 00 00 00",  # 0080
    "00 00 00 05 00 00 00 00 00 00 00 00 00 00 00 00",  # 0090
    "00 00 02 00 00 00 00 00 00 10 00 00 00 00 00 00",  # 00a0
    "49 89 e7 bf 00 03 40 00 0f b6 47 0f 83 f8 01 74",  # 00b0
    "1f 83 f8 02 74 1d 83 f8 09 74 60 3d ff 00 00 00",  # 00c0
    "74 30 48 83 c7 10 81 ff 00 00 40 04 72 da eb 6f",  # 00d0
    "57 eb ef 4c 39 fc 74 4f 5e 48 89 fa 48 29 f2 48",  # 00e0
    "8d 42 07 89 46 05 48 f7 da 48 83 c2 07 89 57 05",  # 00f0
    "eb d0 4c 39 fc 75 3c 45 31 f6 bb 00 00 00 05 bd",  # 0100
    "dc 01 40 00 41 bc a3 01 40 00 41 bd b9 01 40 00",  # 0110
    "41 bf f0 01 40 00 e9 d5 01 00 00 be fe 01 40 00",  # 0120
    "ba 1d 00 00 00 eb 24 be 1b 02 40 00 ba 38 00 00",  # 0130
    "00 eb 18 be 53 02 40 00 ba 3a 00 00 00 eb 0c be",  # 0140
    "8d 02 40 00 ba 1c 00 00 00 eb 00 b8 01 00 00 00",  # 0150
    "bf 02 00 00 00 0f 05 b8 e7 00 00 00 bf 01 00 00",  # 0160
    "00 0f 05 45 85 f6 74 2a be 00 00 01 05 44 89 f2",  # 0170
    "b8 01 00 00 00 bf 01 00 00 00 0f 05 48 83 f8 fc",  # 0180
    "74 ee 48 85 c0 7e 08 48 01 c6 48 29 c2 75 e1 45",  # 0190
    "31 f6 c3 8a 03 41 88 86 00 00 01 05 41 ff c6 41",  # 01a0
    "81 fe 00 00 01 00 73 bb c3 e8 b5 ff ff ff 31 c0",  # 01b0
    "31 ff 48 89 de ba 01 00 00 00 0f 05 48 83 f8 01",  # 01c0
    "74 09 48 83 f8 fc 74 e6 c6 03 00 c3 e8 92 ff ff",  # 01d0
    "ff be a9 02 40 00 ba 25 00 00 00 e9 6b ff ff ff",  # 01e0
    "e8 7e ff ff ff 31 ff b8 e7 00 00 00 0f 05 62 65",  # 01f0
    "6e 6a 61 6d 69 6e 3a 20 62 61 64 20 63 61 70 69",  # 0200
    "74 61 6c 69 7a 61 74 69 6f 6e 0a 62 65 6e 6a 61",  # 0210
    "6d 69 6e 3a 20 62 45 6e 6a 61 6d 69 6e 20 28 65",  # 0220
    "6e 64 20 6c 6f 6f 70 29 20 77 69 74 68 20 6e 6f",  # 0230
    "20 6d 61 74 63 68 69 6e 67 20 42 65 6e 6a 61 6d",  # 0240
    "69 6e 0a 62 65 6e 6a 61 6d 69 6e 3a 20 42 65 6e",  # 0250
    "6a 61 6d 69 6e 20 28 62 65 67 69 6e 20 6c 6f 6f",  # 0260
    "70 29 20 77 69 74 68 20 6e 6f 20 6d 61 74 63 68",  # 0270
    "69 6e 67 20 62 45 6e 6a 61 6d 69 6e 0a 62 65 6e",  # 0280
    "6a 61 6d 69 6e 3a 20 70 72 6f 67 72 61 6d 20 74",  # 0290
    "6f 6f 20 6c 61 72 67 65 0a 62 65 6e 6a 61 6d 69",  # 02a0
    "6e 3a 20 70 6f 69 6e 74 65 72 20 6d 6f 76 65 64",  # 02b0
    "20 6f 66 66 20 74 68 65 20 74 61 70 65 0a cc cc",  # 02c0
)

# Block templates, in tag order: 1 Benjamin [, 2 bEnjamin ], 3 beNjamin >,
# 4 benJamin <, 5 benjAmin +, 6 benjaMin -, 7 benjamIn ., 8 benjamiN ,
# then 9 (bad word) and 255 (stop).
_BLOCKS = (
    "80 3b 00 0f 84 00 00 00 00 0f 1f 80 00 00 00 01",  # 0300
    "80 3b 00 0f 85 00 00 00 00 0f 1f 80 00 00 00 02",  # 0310
    "ff c3 81 fb 30 75 00 05 72 02 ff d5 0f 1f 40 03",  # 0320
    "ff cb 81 fb 00 00 00 05 73 02 ff d5 0f 1f 40 04",  # 0330
    "fe 03 0f 1f 80 00 00 00 00 0f 1f 80 00 00 00 05",  # 0340
    "fe 0b 0f 1f 80 00 00 00 00 0f 1f 80 00 00 00 06",  # 0350
    "41 ff d4 66 0f 1f 44 00 00 0f 1f 80 00 00 00 07",  # 0360
    "41 ff d5 66 0f 1f 44 00 00 0f 1f 80 00 00 00 08",  # 0370
    "0f 0b 0f 1f 80 00 00 00 00 0f 1f 80 00 00 00 09",  # 0380
    "41 ff e7 66 0f 1f 44 00 00 0f 1f 80 00 00 00 ff",  # 0390
)

_PREFIX_BYTES = bytes.fromhex("".join(_PREFIX))
PREFIX = _PREFIX_BYTES + bytes([PAD]) * (BLOCKS_OFF - len(_PREFIX_BYTES))
_ALL_BLOCKS = bytes.fromhex("".join(_BLOCKS))
BLOCKS = [_ALL_BLOCKS[i * BLOCK_SIZE:(i + 1) * BLOCK_SIZE] for i in range(8)]
BAD_BLOCK = _ALL_BLOCKS[8 * BLOCK_SIZE:9 * BLOCK_SIZE]
STOP_BLOCK = _ALL_BLOCKS[9 * BLOCK_SIZE:10 * BLOCK_SIZE]

COMMAND_NAMES = ("Benjamin [", "bEnjamin ]", "beNjamin >", "benJamin <",
                 "benjAmin +", "benjaMin -", "benjamIn .", "benjamiN ,")

HEADER = """Benjamin-to-x86-64 compiler, written in Benjamin.
GENERATED by bootstrap/build_benjaminelf.py using tools/bfasm.py. Do not edit by hand.

Usage: benjamin.py benjaminelf.benjamin < prog.benjamin > prog
       chmod +x prog
Reads Benjamin source, writes a static Linux x86-64 ELF executable. No C
compiler or assembler is involved: the output is a fixed prefix (headers and
run-time code), then 16 bytes of machine code per command, then a stop block.
Compiling this very file gives a native copy of this compiler.
(Everything after a # on a line is a comment, so the words below are the program.)
"""


def check_blocks():
    assert len(PREFIX) == BLOCKS_OFF
    assert len(_ALL_BLOCKS) == 10 * BLOCK_SIZE
    tags = [b[15] for b in BLOCKS]
    assert tags == [1, 2, 3, 4, 5, 6, 7, 8], tags
    assert BAD_BLOCK[15] == 9 and STOP_BLOCK[15] == 0xFF


def build():
    check_blocks()
    a = Asm(comments=1)
    v = frontend.Vars.alloc(a)

    def good():
        a.switch(v.pos, {p: (lambda p=p: a.print_str(BLOCKS[p - 1], label=f"block for {COMMAND_NAMES[p - 1]}"))
                         for p in range(1, 9)}, keep=False)

    a.comment("ELF header, program headers, start-up code, run-time routines")
    a.print_str(PREFIX, label=f"{len(PREFIX)} bytes of prefix")
    frontend.emit(a, v, good, lambda: a.print_str(BAD_BLOCK, label="block for a word that is not a command"))
    a.comment("end of input")
    a.print_str(STOP_BLOCK, label="stop block")
    return a


def check_asm():
    """Assemble bootstrap/elfruntime.asm with nasm and compare with the constants."""
    nasm = shutil.which("nasm")
    if not nasm:
        print("nasm not found", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "runtime.bin")
        subprocess.run([nasm, "-f", "bin", os.path.join(HERE, "elfruntime.asm"), "-o", out], check=True)
        with open(out, "rb") as f:
            data = f.read()
    expected = PREFIX + _ALL_BLOCKS
    if data != expected:
        print(f"MISMATCH: nasm gives {len(data)} bytes, the constants are {len(expected)} bytes", file=sys.stderr)
        return 1
    print(f"constants match nasm's output ({len(data)} bytes)", file=sys.stderr)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("-o", "--output", default=os.path.join(HERE, "benjaminelf.benjamin"))
    parser.add_argument("--check-asm", action="store_true", help="compare the constants with nasm's output and exit")
    args = parser.parse_args()
    if args.check_asm:
        return check_asm()
    a = build()
    text = a.to_benjamin(header=HEADER + "Cells: " + a.cell_map())
    with open(args.output, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"wrote {args.output}: {len(a.to_bf())} commands, {a.cells_used} cells", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
