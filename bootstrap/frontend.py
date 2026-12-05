"""The Benjamin front end, as a bfasm program, shared by the generators in this directory.

`emit(a, v, ...)` writes the part of a program that reads Benjamin source from
the input one byte at a time (EOF reads as 0) and finds the commands in it:

  * `#` skips to the end of the line (a `\\n` or `\\r`) and forgets any
    partly matched word.
  * It matches "benjamin" case-insensitively with a counter k = letters matched
    so far. On a mismatch k goes back to 0, or to 1 if the byte is b/B (the
    word has no other self-overlap, so nothing else is needed).
  * It records how many of the matched letters were capitals (`caps`) and the
    position of the last one (`pos`).
  * After the 8th letter it calls `on_command` if there was exactly one
    capital (`pos` is then 1..8, the position of the capital) and `on_bad`
    otherwise.

With bang=True a `!` outside a comment ends the source, as end of input does
(`!` inside a comment is just a comment character). The generators use this
to read "program, `!`, program input" from one stream.

build_benjaminc.py (Benjamin to C compiler), build_benjaminelf.py (Benjamin to
x86-64 compiler) and build_benjamini.py (the self-interpreter) all use this. Any change here must keep the output of
build_benjaminc.py byte-identical unless the compiler is meant to change;
bootstrap.sh checks that.
"""

WORD = "benjamin"

VAR_NAMES = ("run", "c", "k", "caps", "pos", "depth", "ml", "mu", "f0", "fh", "fb", "fB",
             "m", "s", "g0", "g1", "g2", "q")
BANG_VAR_NAMES = ("fx",)


class Vars:
    """The named cells the front end uses. Allocate them with `Vars.alloc(a)`."""

    def __init__(self, cells):
        self.__dict__.update(cells)
        self.all = list(cells.values())

    @classmethod
    def alloc(cls, a, bang=False):
        names = VAR_NAMES + (BANG_VAR_NAMES if bang else ())
        return cls(dict(zip(names, a.vars(*names))))


def emit(a, v, on_command, on_bad, bang=False, after_byte=None):
    """Emit the main loop. `on_command()` / `on_bad()` emit code for a finished
    word; they run inside conditional code, so they must not move the frame.
    `after_byte()`, if given, runs at the end of every round of the loop, at the
    top level of the loop body. The loop ends at end of input (or `!` if bang),
    with `run` = 0."""
    run, c, k, caps, pos, depth = v.run, v.c, v.k, v.caps, v.pos, v.depth
    ml, mu, f0, fh, fb, fB = v.ml, v.mu, v.f0, v.fh, v.fb, v.fB
    m, s, g0, g1, g2, q = v.m, v.s, v.g0, v.g1, v.g2, v.q

    def skip_comment():
        # Read and discard bytes up to a line end or EOF.
        a.set(s, 1)
        with a.while_(s):
            a.read(c)
            a.eq_flags(c, [0, 10, 13], [g0, g1, g2], keep=False)
            with a.when(g0):
                a.set(run, 0)  # EOF inside a comment ends the whole run
            a.move_add(q, g0)
            a.move_add(q, g1)
            a.move_add(q, g2)
            with a.when(q, consume=True):
                a.clear(s)

    def reset_word():
        a.clear(k)
        a.clear(caps)
        a.clear(pos)

    def state_case(i):
        # In state i the next letter is WORD[i], as lower or upper case. The same
        # pass also looks for EOF, '#', and b/B (a restart after a mismatch).
        lower = ord(WORD[i])

        def body():
            consts = [lower, lower - 32, 0, ord("#"), ord("b"), ord("B")]
            flags = [ml, mu, f0, fh, fb, fB]
            if bang:
                consts.append(ord("!"))
                flags.append(v.fx)
            a.eq_flags(c, consts, flags, keep=False)
            if bang:
                a.move_add(f0, v.fx)  # '!' ends the run like EOF
        return body

    def nomatch():
        a.comment("not the next letter: start over, maybe on a new b/B")
        reset_word()
        a.move(ml, fb)
        a.move(mu, fB)
        with a.when(f0, consume=True):
            a.set(run, 0)
        with a.when(fh, consume=True):
            skip_comment()

    def emit_command():
        a.comment("all 8 letters seen: emit the command")
        a.if_eq(caps, 1, on_command, on_bad)
        reset_word()

    def advance():
        a.inc(k)
        with a.when(mu, consume=True):
            a.inc(caps)
            a.copy(pos, k)
        a.if_eq(k, 8, emit_command)

    a.set(run, 1)
    a.comment("main loop: one input byte per round")
    with a.while_(run):
        a.read(c)
        a.switch(k, [(i, state_case(i)) for i in range(8)])
        a.add_var(m, ml)
        a.add_var(m, mu)
        a.if_nz(m, None, nomatch, consume=True)
        a.add_var(m, ml)
        a.add_var(m, mu)
        with a.when(m, consume=True):
            advance()
        if after_byte:
            after_byte()
