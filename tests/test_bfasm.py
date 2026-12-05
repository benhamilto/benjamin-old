"""Tests for tools/bfasm.py. Run with: python3 -m unittest discover tests"""

import io
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import benjamin  # noqa: E402
import bfasm  # noqa: E402
from bfasm import Asm, AsmError  # noqa: E402


def run(a, stdin=b""):
    """Run an assembled program; check the pointer ended where `a.ptr` says."""
    out = io.BytesIO()
    machine = benjamin.Machine(stdin=io.BytesIO(stdin), stdout=out)
    machine.run(benjamin.compile_program(a.to_benjamin()))
    assert machine.ptr == a.ptr, f"pointer tracking is off: tape says {machine.ptr}, asm says {a.ptr}"
    return out.getvalue(), machine


def cells(machine, *vs):
    return [machine.tape[int(v)] for v in vs]


class BasicTests(unittest.TestCase):
    def test_set_add_sub(self):
        a = Asm()
        x, y = a.vars("x", "y")
        a.set(x, 200)
        a.add(x, 100)      # wraps: 300 -> 44
        a.set(y, 7)
        a.sub(y, 9)        # wraps: -2 -> 254
        _, m = run(a)
        self.assertEqual(cells(m, x, y), [44, 254])

    def test_every_constant_is_exact(self):
        # Covers the multiply-loop path for big constants, both signs.
        for n in range(-300, 300, 7):
            a = Asm()
            x = a.var("x")
            a.set(x, 5)
            a.add(x, n)
            _, m = run(a)
            self.assertEqual(m.tape[x], (5 + n) % 256, n)
            self.assertEqual(sum(m.tape) - m.tape[x], 0, "helper cell not left clean")

    def test_goto_tracks_pointer(self):
        a = Asm()
        x, y, z = a.vars("x", "y", "z")
        a.goto(z)
        a.goto(x)
        a.goto(y)
        self.assertEqual(a.ptr, y)
        run(a)

    def test_copy_keeps_source_and_move_clears_it(self):
        a = Asm()
        x, y, z = a.vars("x", "y", "z")
        a.set(x, 77)
        a.copy(y, x)
        a.move(z, x)
        _, m = run(a)
        self.assertEqual(cells(m, x, y, z), [0, 77, 77])
        self.assertEqual(sum(m.tape), 154)

    def test_add_var_and_sub_var(self):
        a = Asm()
        x, y = a.vars("x", "y")
        a.set(x, 10)
        a.set(y, 30)
        a.add_var(x, y)
        a.add_var(y, x, sign=-1)
        _, m = run(a)
        self.assertEqual(cells(m, x, y), [40, 246])

    def test_move_add(self):
        a = Asm()
        x, y = a.vars("x", "y")
        a.set(x, 5)
        a.set(y, 6)
        a.move_add(y, x)
        _, m = run(a)
        self.assertEqual(cells(m, x, y), [0, 11])

    def test_inc_dec_clear(self):
        a = Asm()
        x = a.var("x")
        a.inc(x)
        a.inc(x)
        a.dec(x)
        _, m = run(a)
        self.assertEqual(m.tape[x], 1)

    def test_read_write_and_eof(self):
        a = Asm()
        x = a.var("x")
        a.read(x)
        a.write(x)
        a.read(x)
        a.write(x)
        out, _ = run(a, b"Q")
        self.assertEqual(out, b"Q\x00")

    def test_print_str(self):
        text = "Hello, \"Benjamin\"!\n\tcafé ✓ \x00\xff"
        a = Asm()
        a.print_str(text)
        a.print_str(b"\xfe\x01")
        out, m = run(a)
        self.assertEqual(out, text.encode("utf-8") + b"\xfe\x01")
        self.assertEqual(sum(m.tape), 0, "print_str must leave its scratch cell zero")

    def test_print_str_big_steps_are_compact(self):
        a = Asm(comments=0)
        a.print_str("zAzAzAzA")
        self.assertLess(len(a.to_bf()), 300)  # plain +/- would need over 500


class StructureTests(unittest.TestCase):
    def test_while_countdown(self):
        a = Asm()
        n, total = a.vars("n", "total")
        a.set(n, 10)
        with a.while_(n):
            a.add(total, 3)
            a.dec(n)
        _, m = run(a)
        self.assertEqual(cells(m, n, total), [0, 30])

    def test_when_preserves_variable(self):
        for value in (0, 1, 2, 255):
            a = Asm()
            v, hit = a.vars("v", "hit")
            a.set(v, value)
            with a.when(v):
                a.set(hit, 9)
            _, m = run(a)
            self.assertEqual(cells(m, v, hit), [value, 9 if value else 0])

    def test_when_consume_zeroes_variable(self):
        a = Asm()
        v, hit = a.vars("v", "hit")
        a.set(v, 5)
        with a.when(v, consume=True):
            a.set(hit, 1)
        _, m = run(a)
        self.assertEqual(cells(m, v, hit), [0, 1])

    def test_if_nz_else(self):
        for value in (0, 3):
            for consume in (False, True):
                a = Asm()
                v, r = a.vars("v", "r")
                a.set(v, value)
                a.if_nz(v, lambda: a.set(r, 1), lambda: a.set(r, 2), consume=consume)
                _, m = run(a)
                self.assertEqual(m.tape[r], 1 if value else 2)
                self.assertEqual(m.tape[v], 0 if consume else value)
                self.assertEqual(sum(m.tape), m.tape[v] + m.tape[r], "stray scratch values")

    def test_if_nz_without_then(self):
        a = Asm()
        v, r = a.vars("v", "r")
        a.if_nz(v, None, lambda: a.set(r, 4))
        _, m = run(a)
        self.assertEqual(m.tape[r], 4)

    def test_if_eq_every_byte(self):
        a = Asm()
        v, r = a.vars("v", "r")
        a.read(v)
        a.if_eq(v, 97, lambda: a.set(r, 1), lambda: a.set(r, 2))
        for b in range(256):
            _, m = run(a, bytes([b]) if b else b"")
            self.assertEqual(cells(m, v, r), [b, 1 if b == 97 else 2], b)
            self.assertEqual(sum(m.tape), b + m.tape[r], "scratch cells not clean")

    def test_eq_flags_every_byte(self):
        consts = [0, 35, 97, 98, 98, 255]
        for keep in (True, False):
            a = Asm()
            v = a.var("v")
            flags = a.vars(*[f"f{i}" for i in range(len(consts))])
            a.read(v)
            a.eq_flags(v, consts, flags, keep=keep)
            for b in range(256):
                _, m = run(a, bytes([b]) if b else b"")
                self.assertEqual(cells(m, *flags), [int(b == c) for c in consts], (keep, b))
                self.assertEqual(m.tape[v], b if keep else 0)
                self.assertEqual(sum(m.tape), m.tape[v] + sum(cells(m, *flags)))

    def test_switch_with_default(self):
        a = Asm()
        v, r = a.vars("v", "r")
        a.read(v)
        a.switch(v, {10: lambda: a.set(r, 1), 20: lambda: a.set(r, 2), 255: lambda: a.set(r, 3)},
                 default=lambda: a.set(r, 9))
        for b in range(256):
            _, m = run(a, bytes([b]) if b else b"")
            self.assertEqual(m.tape[r], {10: 1, 20: 2, 255: 3}.get(b, 9), b)
            self.assertEqual(sum(m.tape), b + m.tape[r])

    def test_switch_without_default_and_consume(self):
        a = Asm()
        v, r = a.vars("v", "r")
        a.set(v, 2)
        a.switch(v, [(1, lambda: a.set(r, 10)), (2, lambda: a.set(r, 20))], keep=False)
        _, m = run(a)
        self.assertEqual(cells(m, v, r), [0, 20])

    def test_nested_blocks_keep_pointer_exact(self):
        # A program in a loop, with if/else and switch nested, run on every byte value.
        a = Asm()
        c, out_n, flag = a.vars("c", "out_n", "flag")
        a.read(c)
        with a.while_(c):
            def vowel():
                a.add(out_n, 1)

            def other():
                a.if_eq(c, ord(" "), lambda: a.add(flag, 1), None)

            a.switch(c, {ord("a"): vowel, ord("e"): vowel, ord("i"): vowel}, default=other)
            a.read(c)
        a.set(c, ord("0"))
        a.add_var(c, out_n)
        a.write(c)
        out, m = run(a, b"an apple a day")
        self.assertEqual(out, b"5")
        self.assertEqual(m.tape[flag], 3)

    def test_temps_are_reused_and_clean(self):
        a = Asm()
        x = a.var("x")
        with a.temps(2) as (t0, t1):
            a.set(t0, 4)
            a.set(t1, 5)
            a.clear(t0)
            a.clear(t1)
        with a.temps(2) as (u0, u1):
            self.assertEqual((int(t0), int(t1)), (int(u0), int(u1)))
        a.set(x, 1)
        run(a)

    def test_raw_with_declared_pointer(self):
        a = Asm()
        x, y = a.vars("x", "y")
        a.raw("+++>++<", ptr_after=x)
        a.add_var(y, x)
        _, m = run(a)
        self.assertEqual(cells(m, x, y), [3, 5])


class FrameTests(unittest.TestCase):
    def run_raw(self, a):
        machine = benjamin.Machine(stdin=io.BytesIO(b""), stdout=io.BytesIO())
        machine.run(benjamin.compile_program(a.to_benjamin()))
        return machine

    def test_goto_across_frames_is_refused(self):
        a = Asm()
        a.set_frames((0, 10), (10, 20))
        a.goto(3)
        with self.assertRaises(AsmError):
            a.goto(12)
        a.set_frames()          # check off again
        a.goto(12)

    def test_overlapping_frames_are_refused(self):
        with self.assertRaises(AsmError):
            Asm().set_frames((0, 10), (9, 20))

    def test_hop_follows_the_data(self):
        # A run of nonzero cells of unknown length ends in the other frame.
        for n in (1, 2, 3):
            a = Asm()
            a.set_frames((0, 4), (4, 12))
            for i in range(1, n + 1):
                a.set(i, 1)
            a.goto(0)
            a.hop(">[>]", n + 1 if n + 1 >= 4 else 4)  # lands on the first zero after the run
            self.assertEqual(a.ptr, max(4, n + 1))
            m = self.run_raw(a)
            self.assertEqual(m.ptr, n + 1)

    def test_hop_target_must_be_in_a_frame(self):
        a = Asm()
        a.set_frames((0, 4))
        with self.assertRaises(AsmError):
            a.hop(">", 7)

    def test_rebase_slides_a_frame(self):
        a = Asm()
        a.var("pad")
        x = a.var("x")
        y = a.var("y")
        a.set(x, 3)
        a.move_add(y, x)        # the value now lives in physical cell 2
        a.rebase(1)             # ... which is x from now on
        a.inc(x)
        a.inc(x)
        m = self.run_raw(a)
        self.assertEqual(m.tape[2], 5)
        self.assertEqual(m.ptr, 2)
        self.assertEqual(a.ptr, 1)   # x's index: the pointer is on x

    def test_temps_from_uses_only_the_given_cells(self):
        a = Asm()
        x = a.var("x")
        a.set(x, 3)
        with a.temps_from([20, 22]):
            with a.when(x):          # needs two scratch cells
                a.inc(x)
            self.assertEqual(sorted(a._pool), [20, 22])
            with a.temps_from([30]):
                t = a.temp()
                self.assertEqual(int(t), 30)
                with self.assertRaises(AsmError):
                    a.temp()
                a.release(t)
        self.assertEqual(a.cells_used, 1)   # nothing was allocated
        m = self.run_raw(a)
        self.assertEqual(m.tape[0], 4)
        self.assertEqual(sum(m.tape), 4)

    def test_temps_from_runs_out(self):
        a = Asm()
        with a.temps_from([20]):
            t = a.temp()
            with self.assertRaises(AsmError):
                a.temp()
            a.release(t)


class LibraryContractTests(unittest.TestCase):
    def build(self, comments=1):
        a = Asm(comments=comments)
        x, y = a.vars("x", "y")
        a.read(x)
        with a.while_(x):
            a.if_eq(x, 3, lambda: a.print_str("three\n"), lambda: a.add(y, 1))
            a.dec(x)
        a.print_str("done")
        return a

    def test_output_is_deterministic(self):
        self.assertEqual(self.build().to_benjamin(), self.build().to_benjamin())
        self.assertEqual(self.build().to_bf(), self.build().to_bf())

    def test_layout(self):
        text = self.build().to_benjamin(header="hello\nworld")
        lines = text.splitlines()
        self.assertEqual(lines[:2], ["# hello", "# world"])
        self.assertTrue(any(line.lstrip().startswith("# while x") for line in lines))
        for line in lines:
            code = line.split("#")[0]
            self.assertLessEqual(len(code.split()), 8, line)
        # Only comments and words: stripping comments leaves valid Benjamin.
        benjamin.compile_program(text)

    def test_comments_off_means_no_comment_lines(self):
        self.assertNotIn("#", self.build(comments=0).to_benjamin())

    def test_comments_do_not_change_the_program(self):
        self.assertEqual(self.build(0).to_bf(), self.build(2).to_bf())

    def test_to_benjamin_matches_to_bf(self):
        a = self.build()
        ops = [op for op, _, _ in benjamin.tokenize(a.to_benjamin())]
        self.assertEqual("".join(ops), a.to_bf())

    def test_benjamin_words_come_from_op_to_word(self):
        a = Asm()
        a.print_str("A")
        self.assertIn(benjamin.OP_TO_WORD["."], a.to_benjamin())

    def test_errors(self):
        a = Asm()
        x = a.var("x")
        with self.assertRaises(AsmError):
            a.var("x")
        with self.assertRaises(AsmError):
            a.copy(x, x)
        with self.assertRaises(AsmError):
            a.release(x)
        with self.assertRaises(AsmError):
            a.goto(-1)
        with self.assertRaises(AsmError):
            a.raw("]", 0)
        t = a.temp()
        with self.assertRaises(AsmError):
            a.to_bf()        # temp never released
        a.release(t)
        a.to_bf()

    def test_doc_example(self):
        a = Asm()
        n = a.var("n")
        a.read(n)
        with a.when(n):
            a.print_str("got: ")
            a.write(n)
        a.if_eq(n, ord("!"), lambda: a.print_str(" bang"), lambda: a.print_str(" no bang"))
        self.assertEqual(run(a, b"!")[0], b"got: ! bang")
        self.assertEqual(run(a, b"x")[0], b"got: x no bang")
        self.assertEqual(run(a, b"")[0], b" no bang")


if __name__ == "__main__":
    unittest.main()
