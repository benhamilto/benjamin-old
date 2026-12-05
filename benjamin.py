#!/usr/bin/env python3
"""Benjamin: a Brainfuck-like language whose eight commands spell its name.

    n  next cell          (Brainfuck >)
    N  previous cell      (Brainfuck <)
    a  add one            (Brainfuck +)
    m  minus one          (Brainfuck -)
    j  jot (output byte)  (Brainfuck .)
    i  input byte         (Brainfuck ,)
    B  begin loop         (Brainfuck [)
    e  end loop           (Brainfuck ])

Commands are case-sensitive: only the eight characters above do anything.
`#` starts a comment that runs to the end of the line. Every other
character is ignored.

Usage:
    benjamin.py PROGRAM.benjamin     run a file (input comes from stdin)
    benjamin.py -e 'aaaBnaaNme'      run code given on the command line
    benjamin.py                      start the REPL
"""

import argparse
import sys

COMMANDS = "nNamjiBe"
TAPE_SIZE = 30000


class BenjaminError(Exception):
    pass


def tokenize(source):
    """Yield (command, line, column) for each command, skipping comments."""
    for line_no, line in enumerate(source.splitlines(), start=1):
        for col, ch in enumerate(line, start=1):
            if ch == "#":
                break
            if ch in COMMANDS:
                yield ch, line_no, col


def compile_program(source):
    """Turn source into a list of ops, folding runs and matching loops.

    Ops are tuples:
      ("move", k)   move the pointer by k
      ("add", k)    add k to the current cell (mod 256)
      ("clear",)    set the current cell to 0 (the idiom `Bme` / `Bae`)
      ("out",)      write the current cell
      ("in",)       read a byte into the current cell
      ("begin", t)  if cell is 0, jump to op t (just past the matching end)
      ("end", t)    if cell is not 0, jump to op t (just past the matching begin)
    """
    ops = []
    stack = []
    for ch, line, col in tokenize(source):
        if ch in "nN":
            step = 1 if ch == "n" else -1
            if ops and ops[-1] and ops[-1][0] == "move":
                ops[-1] = ("move", ops[-1][1] + step)
            else:
                ops.append(("move", step))
        elif ch in "am":
            step = 1 if ch == "a" else -1
            if ops and ops[-1] and ops[-1][0] == "add":
                ops[-1] = ("add", ops[-1][1] + step)
            else:
                ops.append(("add", step))
        elif ch == "j":
            ops.append(("out",))
        elif ch == "i":
            ops.append(("in",))
        elif ch == "B":
            stack.append((len(ops), line, col))
            ops.append(None)  # patched when the matching `e` is found
        elif ch == "e":
            if not stack:
                raise BenjaminError(f"line {line}, column {col}: `e` with no matching `B`")
            start, _, _ = stack.pop()
            body = ops[start + 1:]
            if len(body) == 1 and body[0][0] == "add" and body[0][1] % 2 == 1:
                # `Bme` or `Bae`: loop until the cell is zero, i.e. clear it.
                del ops[start:]
                ops.append(("clear",))
                continue
            ops[start] = ("begin", len(ops) + 1)
            ops.append(("end", start + 1))
    if stack:
        _, line, col = stack[-1]
        raise BenjaminError(f"line {line}, column {col}: `B` with no matching `e`")
    return ops


class Machine:
    def __init__(self, stdin=None, stdout=None):
        self.tape = bytearray(TAPE_SIZE)
        self.ptr = 0
        self.stdin = stdin if stdin is not None else sys.stdin.buffer
        self.stdout = stdout if stdout is not None else sys.stdout.buffer

    def run(self, ops):
        tape = self.tape
        ptr = self.ptr
        read = self.stdin.read
        write = self.stdout.write
        pc = 0
        n_ops = len(ops)
        try:
            while pc < n_ops:
                op = ops[pc]
                kind = op[0]
                if kind == "add":
                    tape[ptr] = (tape[ptr] + op[1]) & 0xFF
                elif kind == "move":
                    ptr += op[1]
                    if not 0 <= ptr < TAPE_SIZE:
                        raise BenjaminError(f"pointer moved off the tape (cell {ptr})")
                elif kind == "begin":
                    if not tape[ptr]:
                        pc = op[1]
                        continue
                elif kind == "end":
                    if tape[ptr]:
                        pc = op[1]
                        continue
                elif kind == "clear":
                    tape[ptr] = 0
                elif kind == "out":
                    write(bytes((tape[ptr],)))
                elif kind == "in":
                    data = read(1)
                    tape[ptr] = data[0] if data else 0  # EOF reads as 0
                pc += 1
        finally:
            self.ptr = ptr
            self.stdout.flush()


def repl():
    print("Benjamin REPL. Commands: n N a m j i B e. Type :tape, :reset, :help or :quit.")
    machine = Machine()
    while True:
        try:
            line = input("benjamin> ")
        except EOFError:
            print()
            return
        cmd = line.strip()
        if cmd in (":quit", ":q"):
            return
        if cmd == ":help":
            print(__doc__)
            continue
        if cmd == ":reset":
            machine = Machine()
            continue
        if cmd == ":tape":
            lo = max(0, machine.ptr - 8)
            cells = []
            for i in range(lo, lo + 16):
                cell = str(machine.tape[i])
                cells.append(f"[{cell}]" if i == machine.ptr else cell)
            print(f"cells {lo}..{lo + 15}: " + " ".join(cells))
            continue
        try:
            machine.run(compile_program(line))
        except BenjaminError as err:
            print(f"error: {err}")
        print()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run Benjamin programs.")
    parser.add_argument("file", nargs="?", help="a .benjamin file to run")
    parser.add_argument("-e", "--execute", metavar="CODE", help="run CODE instead of a file")
    args = parser.parse_args(argv)

    if args.execute is not None:
        source = args.execute
    elif args.file:
        with open(args.file, encoding="utf-8") as f:
            source = f.read()
    else:
        repl()
        return 0

    try:
        Machine().run(compile_program(source))
    except BenjaminError as err:
        print(f"benjamin: {err}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        sys.stderr.close()  # output was closed early, e.g. piped into `head`
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
