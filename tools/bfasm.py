#!/usr/bin/env python3
"""bfasm: a small assembler / macro library that generates Brainfuck, and from
it Benjamin programs.

Writing anything bigger than a toy directly in Brainfuck means tracking by hand
where the pointer is and which cell holds what. bfasm does that bookkeeping:
you allocate named cells, call operations on them (set, copy, if, while,
switch, print a string, ...), and the library emits the `<` and `>` needed to
get from wherever the pointer is to wherever it has to be.

Conventions
-----------
* Cells.  `a.var("x")` allocates a permanent cell (starts at 0, like the whole
  tape).  `a.temp()` borrows a scratch cell from a pool; give it back with
  `a.release(t)`, or use `with a.temps(2) as (t0, t1):`.  A temp is always 0
  when you get it and must be 0 when you give it back.  Library operations
  that need scratch cells follow the same rule, so they leave no residue.
* Pointer tracking.  `a.ptr` is the pointer's position at the current point of
  the program.  Every operation, including every structured block (`while_`,
  `when`, `if_nz`, `if_eq`, `switch`, ...), ends with the pointer at a known
  cell, so tracking stays exact.  Loops always return to their own cell before
  the closing bracket.  If you write raw Brainfuck with `a.raw(code, ptr_after)`
  you promise where the pointer ends up.
* Argument order is like assignment: `a.copy(dst, src)` is `dst = src`.
* Non-destructive by default.  `copy`, `add_var`, `if_nz`, `if_eq`, `switch`
  and `eq_flags` leave their inputs alone (they use a temp to copy and restore,
  which costs time proportional to the value).  The `move*` operations and
  `consume=True` / `keep=False` variants are destructive and cheaper.
* Frames.  Normally every cell is a fixed place on the tape.  A program that
  walks across data of unknown length (`[>]`) or that slides its own workspace
  along the tape works in several "frames": groups of cells whose positions
  are only known relative to each other.  `a.set_frames((lo, hi), ...)` names
  the index ranges; `goto` then refuses to move between two frames, and
  `a.hop(code, dst)` is the one way to cross (you give the raw code and the
  cell, in the other frame, that it ends on).  `a.rebase(d)` says "this frame
  has slid d cells to the right", so every cell of it keeps its index while the
  pointer's index drops by d.  `with a.temps_from(cells):` makes `temp()` hand
  out only the given cells (zeroed scratch cells of another frame).
* Cell values are bytes, as in Benjamin: arithmetic wraps mod 256.
* Output.  `a.to_bf()` is plain Brainfuck.  `a.to_benjamin()` maps each
  command to its word with `benjamin.OP_TO_WORD`, wraps eight words to a line,
  indents by loop depth and puts `#` comments on their own lines.  The output
  is deterministic: the same calls always give the same text.

Example
-------
    from bfasm import Asm

    a = Asm()
    n = a.var("n")
    a.read(n)                      # n = first input byte
    with a.when(n):                # if n != 0 (n is preserved)
        a.print_str("got: ")
        a.write(n)
    a.if_eq(n, ord("!"),           # if n == '!' ... else ...
            lambda: a.print_str(" bang"),
            lambda: a.print_str(" no bang"))
    print(a.to_benjamin())

Run it with `benjamin.py`: given the input `!` it prints `got: ! bang`.

Cost notes (for choosing between operations)
--------------------------------------------
Moving or copying a cell costs a loop iteration per unit of its value, so
copying a character code (~100) is a loop of ~100 steps.  Constants are cheap:
a run of `+` is one step in `benjamin.py` and in compiled C.  `eq_flags`
compares one value against several constants with a single copy pass, which is
much cheaper than several `if_eq` calls.
"""

import os
import sys
from contextlib import contextmanager

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from benjamin import OP_TO_WORD, TAPE_SIZE  # noqa: E402

_INVERSE = {"><", "<>", "+-", "-+"}


class AsmError(Exception):
    pass


class Var(int):
    """A cell index that remembers its name. Use it anywhere an int cell works."""

    def __new__(cls, cell, name=None):
        v = int.__new__(cls, cell)
        v.name = name
        return v

    def __repr__(self):
        return f"Var({self.name or '?'}@{int(self)})"


def _wrap(n):
    """Reduce n mod 256 to the shortest signed equivalent, -128..127."""
    return ((n + 128) % 256) - 128


def _plan_constant(m):
    """Plan to add m (> 0) using a helper cell: returns (a, b, r) meaning
    "loop a times adding b, then add r more", or None if plain `+`s are shorter."""
    best = None
    best_cost = m
    for a in range(2, 17):
        for b in {m // a, m // a + 1}:
            if b < 2:
                continue
            r = m - a * b
            cost = a + b + abs(r) + 6
            if cost < best_cost:
                best, best_cost = (a, b, r), cost
    return best


class Asm:
    """Brainfuck program builder with named cells and automatic pointer moves.

    comments: 0 = no comments, 1 = comment structural operations (default),
    2 = also comment simple operations such as set/add/copy.
    """

    def __init__(self, comments=1, start=0, words_per_line=8):
        self.comments = comments
        self.words_per_line = words_per_line
        self.ptr = start
        self._next = start
        self._vars = {}
        self._pool = []          # released temp cells
        self._temps_out = set()  # temps currently borrowed
        self._items = []         # ("ops", text, indent) | ("comment", text, indent)
        self._cur = []
        self._cur_indent = 0
        self._indent = 0
        self._depth = 0          # open brackets
        self._frames = None      # list of (lo, hi) index ranges, see set_frames
        self._scoped = False     # inside temps_from: never allocate new cells

    # ---------------------------------------------------------------- cells

    def var(self, name):
        """Allocate a permanent named cell."""
        if name in self._vars:
            raise AsmError(f"variable {name!r} already exists")
        cell = self._alloc()
        v = Var(cell, name)
        self._vars[name] = v
        return v

    def vars(self, *names):
        """Allocate several named cells, in order. Returns them as a list."""
        return [self.var(n) for n in names]

    def array(self, name, length):
        """Allocate `length` contiguous cells; returns the first as a Var."""
        first = self.var(name)
        for i in range(1, length):
            self._vars[f"{name}[{i}]"] = Var(self._alloc(), f"{name}[{i}]")
        return first

    def temp(self):
        """Borrow a zeroed scratch cell. Return it with release()."""
        if self._pool:
            cell = min(self._pool)
            self._pool.remove(cell)
        elif self._scoped:
            raise AsmError("temps_from: out of scratch cells")
        else:
            cell = self._alloc()
        self._temps_out.add(cell)
        return Var(cell, "tmp")

    def release(self, *cells):
        """Give temps back. They must hold 0."""
        for c in cells:
            c = int(c)
            if c not in self._temps_out:
                raise AsmError(f"cell {c} is not a borrowed temp")
            self._temps_out.remove(c)
            self._pool.append(c)

    @contextmanager
    def temps(self, n=1):
        ts = [self.temp() for _ in range(n)]
        yield ts if n != 1 else ts[0]
        self.release(*ts)

    def _alloc(self):
        cell = self._next
        if cell >= TAPE_SIZE:
            raise AsmError("out of tape")
        self._next += 1
        return cell

    @property
    def cells_used(self):
        return self._next

    # ----------------------------------------------------------- raw output

    def goto(self, cell):
        """Move the pointer to `cell`."""
        cell = int(cell)
        if not 0 <= cell < TAPE_SIZE:
            raise AsmError(f"cell {cell} is off the tape")
        if self._frames is not None and self._frame_of(cell) != self._frame_of(self.ptr):
            raise AsmError(f"goto from cell {self.ptr} to cell {cell} crosses frames; use hop()")
        d = cell - self.ptr
        if d:
            self._put((">" if d > 0 else "<") * abs(d))
            self.ptr = cell

    def set_frames(self, *ranges):
        """Declare frames as (lo, hi) index ranges, lo <= index < hi. From now on
        `goto` raises AsmError if it would move between two different frames
        (cells outside all ranges count as one extra frame). Call with no
        arguments to switch the check off."""
        ranges = [(int(lo), int(hi)) for lo, hi in ranges]
        for i, (lo, hi) in enumerate(ranges):
            if lo >= hi:
                raise AsmError(f"empty frame {(lo, hi)}")
            for lo2, hi2 in ranges[i + 1:]:
                if lo < hi2 and lo2 < hi:
                    raise AsmError(f"frames {(lo, hi)} and {(lo2, hi2)} overlap")
        self._frames = ranges or None

    def _frame_of(self, cell):
        for i, (lo, hi) in enumerate(self._frames):
            if lo <= cell < hi:
                return i
        return None  # cells outside every frame count as one more frame

    def hop(self, code, dst):
        """Emit raw code that moves the pointer by a distance only the data
        knows (such as `[>]`) and ends on `dst`, a cell of another frame. You
        promise where it ends; nothing checks it here. With frames set, `dst`
        must be in a frame."""
        dst = int(dst)
        if self._frames is not None and self._frame_of(dst) is None:
            raise AsmError(f"hop target {dst} is in no frame")
        self._put(code)
        self.ptr = dst

    def rebase(self, delta):
        """The frame the pointer is in has slid `delta` cells to the right on the
        tape (because your code moved all of its live cells that way). No code is
        emitted. Every cell of the frame keeps its index; the pointer, which has
        not moved, is now on the cell `delta` lower."""
        self.ptr -= int(delta)
        if self.ptr < 0:
            raise AsmError("rebase moved the pointer below cell 0")

    @contextmanager
    def temps_from(self, cells):
        """Within the block, `temp()` hands out only `cells` (each must be 0 when
        taken and is 0 again when given back). Use it for scratch cells in a
        frame other than the one `a.temp()` normally allocates from. They need
        not be allocated here; they must not be used for anything else."""
        saved = (self._pool, self._temps_out, self._scoped)
        self._pool, self._temps_out, self._scoped = sorted(int(c) for c in cells), set(), True
        try:
            yield
            if self._temps_out:
                raise AsmError(f"scoped temps never released: {sorted(self._temps_out)}")
        finally:
            self._pool, self._temps_out, self._scoped = saved

    def raw(self, code, ptr_after):
        """Emit raw Brainfuck. You state where the pointer ends: `ptr_after`
        must be the cell the code leaves it on (it is not checked here)."""
        self._put(code)
        self.ptr = int(ptr_after)

    def comment(self, text, level=1):
        """Add a `#` comment line (a no-op when comments are below `level`)."""
        if self.comments >= level:
            self._flush()
            text = " ".join(str(text).split())
            self._items.append(("comment", text, self._indent))

    def _put(self, code):
        for ch in code:
            if ch == "[":
                self._flush()
                self._cur_indent = self._indent
                self._cur.append("[")
                self._flush()
                self._indent += 1
                self._depth += 1
            elif ch == "]":
                if self._depth == 0:
                    raise AsmError("unmatched ]")
                self._flush()
                self._indent -= 1
                self._depth -= 1
                self._cur_indent = self._indent
                self._cur.append("]")
                self._flush()
            else:
                self._atom(ch)

    def _atom(self, code):
        """Append non-bracket (or whole `[-]`) code to the current line group."""
        for ch in code:
            if self._cur and self._cur[-1] + ch in _INVERSE:
                self._cur.pop()
                continue
            if not self._cur:
                self._cur_indent = self._indent
            self._cur.append(ch)

    def _flush(self):
        if self._cur:
            self._items.append(("ops", "".join(self._cur), self._cur_indent))
            self._cur = []

    @contextmanager
    def _loop(self, cell):
        """`[ ... ]` on `cell`; the pointer is at `cell` on entry to the body and
        is forced back to `cell` before the closing bracket."""
        self.goto(cell)
        self._put("[")
        yield
        self.goto(cell)
        self._put("]")

    # ------------------------------------------------------------- constants

    def _add_const(self, cell, n):
        """cell += n (mod 256), using a helper loop for big constants."""
        n = _wrap(n)
        if n == 0:
            return
        sign = "+" if n > 0 else "-"
        m = abs(n)
        plan = _plan_constant(m)
        if plan is None:
            self.goto(cell)
            self._atom(sign * m)
            return
        a, b, r = plan
        t = self.temp()
        self.goto(t)
        self._atom("+" * a)
        with self._loop(t):
            self._atom("-")
            self.goto(cell)
            self._atom(sign * b)
            self.goto(t)
        self.release(t)
        self.goto(cell)
        if r:
            self._atom((sign if r > 0 else ("-" if sign == "+" else "+")) * abs(r))

    def clear(self, v):
        """v = 0"""
        self.goto(v)
        self._atom("[-]")

    def set(self, v, n):
        """v = n"""
        self.comment(f"{_name(v)} = {n}", 2)
        self.clear(v)
        self._add_const(v, n)

    def add(self, v, n):
        """v += n"""
        self.comment(f"{_name(v)} += {n}", 2)
        self._add_const(v, n)

    def sub(self, v, n):
        """v -= n"""
        self.comment(f"{_name(v)} -= {n}", 2)
        self._add_const(v, -n)

    def inc(self, v):
        self._add_const(v, 1)
        self.goto(v)

    def dec(self, v):
        self._add_const(v, -1)
        self.goto(v)

    # --------------------------------------------------------------- moving

    def move_add(self, dst, src, sign=1):
        """dst += src (or -= with sign=-1); src becomes 0."""
        self._check_distinct(dst, src)
        with self._loop(src):
            self._atom("-")
            self.goto(dst)
            self._atom("+" if sign > 0 else "-")
            self.goto(src)

    def move(self, dst, src):
        """dst = src; src becomes 0."""
        self.comment(f"{_name(dst)} = move {_name(src)}", 2)
        self.clear(dst)
        self.move_add(dst, src)

    def add_var(self, dst, src, sign=1):
        """dst += src (or -= with sign=-1); src is preserved."""
        self._check_distinct(dst, src)
        self.comment(f"{_name(dst)} {'+' if sign > 0 else '-'}= {_name(src)}", 2)
        r = self.temp()
        with self._loop(src):
            self._atom("-")
            self.goto(dst)
            self._atom("+" if sign > 0 else "-")
            self.goto(r)
            self._atom("+")
            self.goto(src)
        self.move_add(src, r)
        self.release(r)

    def copy(self, dst, src):
        """dst = src; src is preserved."""
        self.comment(f"{_name(dst)} = copy {_name(src)}", 2)
        self.clear(dst)
        self.add_var(dst, src)

    def _check_distinct(self, *cells):
        if len({int(c) for c in cells}) != len(cells):
            raise AsmError(f"cells must be distinct: {cells}")

    # ------------------------------------------------------------------ I/O

    def read(self, v):
        """v = next input byte (0 at end of input)."""
        self.comment(f"read {_name(v)}", 2)
        self.goto(v)
        self._atom(",")

    def write(self, v):
        """Output the byte in v."""
        self.comment(f"write {_name(v)}", 2)
        self.goto(v)
        self._atom(".")

    def print_str(self, text, label=None):
        """Output a constant string (str is encoded as UTF-8, or pass bytes).
        `label` replaces the `#` comment that quotes the string; use it for
        binary data, which should not be copied into a comment."""
        data = text.encode("utf-8") if isinstance(text, str) else bytes(text)
        if label is None:
            shown = data.decode("latin-1")[:60].replace("\n", "\\n")
            self.comment(f'print "{shown}"' + ("..." if len(data) > 60 else ""))
        else:
            self.comment(label)
        t = self.temp()
        prev = 0
        for b in data:
            self._add_const(t, b - prev)
            self.goto(t)
            self._atom(".")
            prev = b
        if prev:
            self.clear(t)
        self.release(t)

    # ------------------------------------------------------------ structure

    @contextmanager
    def while_(self, v):
        """Loop while v != 0. The body should change v (or the loop is endless).
        The pointer is at v when the loop ends."""
        self.comment(f"while {_name(v)}")
        with self._loop(v):
            yield

    @contextmanager
    def when(self, v, consume=False):
        """`with a.when(v): ...` runs the body if v != 0 (no else branch).

        v is preserved unless consume=True, which zeroes v after the body (the
        body may still read it) and is cheaper."""
        self.comment(f"if {_name(v)}")
        if consume:
            with self._loop(v):
                yield
                self.clear(v)
        else:
            t = self.temp()
            self.add_var(t, v)
            with self._loop(t):
                yield
                self.clear(t)
            self.release(t)

    def if_nz(self, v, then, orelse=None, consume=False):
        """if v != 0: then() else: orelse(). then/orelse are callables that emit
        code (either may be None). v is preserved unless consume=True."""
        self.comment(f"if {_name(v)} != 0" + (" ... else ..." if orelse else ""))
        if consume:
            self._branch(int(v), then, orelse)
        else:
            t = self.temp()
            self.add_var(t, v)
            self._branch(int(t), then, orelse)
            self.release(t)

    def _branch(self, flag, then, orelse):
        """Branch on `flag`, which is consumed (zeroed)."""
        if orelse is None:
            with self._loop(flag):
                if then:
                    then()
                self.clear(flag)
            return
        e = self.temp()
        self.goto(e)
        self._atom("+")
        with self._loop(flag):
            self.goto(e)
            self._atom("-")
            if then:
                then()
            self.clear(flag)
        with self._loop(e):
            orelse()
            self.goto(e)
            self._atom("-")
        self.release(e)

    def eq_flags(self, var, consts, flags, keep=True):
        """For each i: flags[i] = 1 if var == consts[i] else 0.

        One pass copies var into one scratch cell per constant; then each flag is
        decided by a constant-time test. With keep=False var is destroyed
        (becomes 0), which saves the restore pass. Flags must be distinct cells
        different from var; their old values are overwritten."""
        consts = list(consts)
        flags = [int(f) for f in flags]
        if len(consts) != len(flags):
            raise AsmError("eq_flags: need one flag per constant")
        self._check_distinct(var, *flags)
        self.comment(f"{_name(var)} == {', '.join(map(str, consts))}")
        xs = [self.temp() for _ in consts]
        r = self.temp() if keep else None
        with self._loop(var):
            self._atom("-")
            for x in xs:
                self.goto(x)
                self._atom("+")
            if r is not None:
                self.goto(r)
                self._atom("+")
            self.goto(var)
        if r is not None:
            self.move_add(var, r)
            self.release(r)
        for x, c, f in zip(xs, consts, flags):
            self._add_const(x, -c)
            self.clear(f)
            self._add_const(f, 1)
            with self._loop(x):
                self.clear(x)
                self.goto(f)
                self._atom("-")
                self.goto(x)
        self.release(*xs)

    def if_eq(self, var, const, then, orelse=None, keep=True):
        """if var == const: then() else: orelse(). var is preserved (keep=True)."""
        f = self.temp()
        self.eq_flags(var, [const], [f], keep=keep)
        self._branch(int(f), then, orelse)
        self.release(f)

    def switch(self, var, cases, default=None, keep=True):
        """Run the body whose constant equals var; otherwise `default`.

        cases: list of (constant, callable) or a dict {constant: callable}.
        Bodies run at most one at a time; constants should be distinct."""
        items = sorted(cases.items()) if isinstance(cases, dict) else list(cases)
        consts = [c for c, _ in items]
        flags = [self.temp() for _ in items]
        dflt = self.temp() if default else None
        self.comment(f"switch {_name(var)}")
        self.eq_flags(var, consts, flags, keep=keep)
        if dflt is not None:
            self.goto(dflt)
            self._atom("+")
        for (c, body), f in zip(items, flags):
            self.comment(f"case {c}")
            with self._loop(f):
                if dflt is not None:
                    self.goto(dflt)
                    self._atom("-")
                body()
                self.clear(f)
        if dflt is not None:
            self.comment("default")
            with self._loop(dflt):
                default()
                self.clear(dflt)
            self.release(dflt)
        self.release(*flags)

    # ------------------------------------------------------------ rendering

    def to_bf(self):
        """The generated program as Brainfuck (no comments, no layout)."""
        self._finish()
        return "".join(t for kind, t, _ in self._items if kind == "ops")

    def to_benjamin(self, header=None):
        """The program as Benjamin words, wrapped and commented."""
        self._finish()
        lines = []
        if header:
            lines.extend(f"# {h}" if h else "#" for h in header.splitlines())
        for kind, text, indent in self._items:
            pad = "  " * indent
            if kind == "comment":
                lines.append(f"{pad}# {text}")
                continue
            words = [OP_TO_WORD[c] for c in text]
            n = self.words_per_line
            for i in range(0, len(words), n):
                lines.append(pad + " ".join(words[i:i + n]))
        return "\n".join(lines) + "\n"

    def cell_map(self):
        """'name=cell' for every named variable, in allocation order."""
        return " ".join(f"{n}={int(c)}" for n, c in self._vars.items())

    def _finish(self):
        if self._depth:
            raise AsmError(f"{self._depth} unclosed loop(s)")
        if self._temps_out:
            raise AsmError(f"temps never released: {sorted(self._temps_out)}")
        self._flush()


def _name(v):
    return getattr(v, "name", None) or f"cell{int(v)}"


if __name__ == "__main__":
    demo = Asm()
    n = demo.var("n")
    demo.read(n)
    with demo.when(n):
        demo.print_str("got: ")
        demo.write(n)
    demo.if_eq(n, ord("!"), lambda: demo.print_str(" bang"), lambda: demo.print_str(" no bang"))
    sys.stdout.write(demo.to_benjamin())
