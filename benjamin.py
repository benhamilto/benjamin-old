#!/usr/bin/env python3
"""Benjamin: a Brainfuck-like language where every command is the word "benjamin".

Each command is "benjamin" with exactly one capital letter. Which letter is
capitalized decides what the command does:

    Benjamin   begin loop: if the cell is 0, jump past the matching end   (Brainfuck [)
    bEnjamin   end loop: if the cell is not 0, jump back to the begin     (Brainfuck ])
    beNjamin   move the pointer right                                    (Brainfuck >)
    benJamin   move the pointer left                                     (Brainfuck <)
    benjAmin   add 1 to the cell                                         (Brainfuck +)
    benjaMin   subtract 1 from the cell                                  (Brainfuck -)
    benjamIn   output the cell as a byte                                 (Brainfuck .)
    benjamiN   read a byte into the cell (0 at end of input)             (Brainfuck ,)

A "benjamin" with no capitals or several is an error. `#` starts a comment
that runs to the end of the line. Every other character is ignored, so
commands may be separated by spaces, newlines or nothing at all.

Usage:
    benjamin.py PROGRAM.benjamin     run a file (input comes from stdin)
    benjamin.py -e 'benjAmin benjamIn'  run code given on the command line
    benjamin.py                      start the REPL
"""

import argparse
import re
import sys

WORD = "benjamin"
# Capital letter position -> the Brainfuck command it stands for.
OPS_BY_POSITION = "[]><+-.,"
WORD_TO_OP = {
    WORD[:i] + WORD[i].upper() + WORD[i + 1:]: op for i, op in enumerate(OPS_BY_POSITION)
}
OP_TO_WORD = {op: word for word, op in WORD_TO_OP.items()}
WORD_RE = re.compile(WORD, re.IGNORECASE)
TAPE_SIZE = 30000


class BenjaminError(Exception):
    pass


def tokenize(source):
    """Yield (op, line, column) for each command, skipping comments.

    op is the matching Brainfuck character, one of [ ] > < + - . ,
    """
    for line_no, line in enumerate(source.splitlines(), start=1):
        code = line.split("#", 1)[0]
        for match in WORD_RE.finditer(code):
            word = match.group()
            op = WORD_TO_OP.get(word)
            if op is None:
                capitals = sum(ch.isupper() for ch in word)
                raise BenjaminError(
                    f"line {line_no}, column {match.start() + 1}: `{word}` has "
                    f"{capitals} capital letters; a command needs exactly one"
                )
            yield op, line_no, match.start() + 1


def compile_program(source):
    """Turn source into a list of ops, folding runs and matching loops.

    Ops are tuples:
      ("move", k)   move the pointer by k
      ("add", k)    add k to the current cell (mod 256)
      ("clear",)    set the current cell to 0 (a loop whose body is one add or subtract)
      ("out",)      write the current cell
      ("in",)       read a byte into the current cell
      ("begin", t)  if cell is 0, jump to op t (just past the matching end)
      ("end", t)    if cell is not 0, jump to op t (just past the matching begin)
    """
    ops = []
    stack = []
    for ch, line, col in tokenize(source):
        if ch in "><":
            step = 1 if ch == ">" else -1
            if ops and ops[-1] and ops[-1][0] == "move":
                ops[-1] = ("move", ops[-1][1] + step)
            else:
                ops.append(("move", step))
        elif ch in "+-":
            step = 1 if ch == "+" else -1
            if ops and ops[-1] and ops[-1][0] == "add":
                ops[-1] = ("add", ops[-1][1] + step)
            else:
                ops.append(("add", step))
        elif ch == ".":
            ops.append(("out",))
        elif ch == ",":
            ops.append(("in",))
        elif ch == "[":
            stack.append((len(ops), line, col))
            ops.append(None)  # patched when the matching end is found
        elif ch == "]":
            if not stack:
                raise BenjaminError(f"line {line}, column {col}: `bEnjamin` (end loop) with no matching `Benjamin`")
            start, _, _ = stack.pop()
            body = ops[start + 1:]
            if len(body) == 1 and body[0][0] == "add" and body[0][1] % 2 == 1:
                # Loop that only adds or subtracts an odd amount: it ends at zero, so just clear.
                del ops[start:]
                ops.append(("clear",))
                continue
            ops[start] = ("begin", len(ops) + 1)
            ops.append(("end", start + 1))
    if stack:
        _, line, col = stack[-1]
        raise BenjaminError(f"line {line}, column {col}: `Benjamin` (begin loop) with no matching `bEnjamin`")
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
    print("Benjamin REPL. Commands are `benjamin` with one capital letter. Type :tape, :reset, :help or :quit.")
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
