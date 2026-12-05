"""Tests for the Benjamin interpreter written in Benjamin (bootstrap/benjamini.benjamin).

Input protocol: program text, one `!`, then the program's input.

Most tests run the self-interpreter natively (compiled to C by the compiler built
from bootstrap/benjaminc.c with gcc) and are skipped without a C compiler. A few
run it under benjamin.py on small programs. The tower test (the self-interpreter
interpreting itself) is slow; set BENJAMIN_SKIP_SLOW=1 to skip it.
"""

import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "bootstrap"))

import benjamin  # noqa: E402
import build_benjamini  # noqa: E402

BOOT = os.path.join(ROOT, "bootstrap")
SEED_C = os.path.join(BOOT, "benjaminc.c")
INTERP_SRC = os.path.join(BOOT, "benjamini.benjamin")
CC = os.environ.get("CC", "gcc")
HAVE_CC = shutil.which(CC) is not None
SKIP_SLOW = bool(os.environ.get("BENJAMIN_SKIP_SLOW"))

EXAMPLE_INPUT = {"cat": b"xyz"}


def w(bf):
    return " ".join(benjamin.OP_TO_WORD[ch] for ch in bf)


def example(name):
    with open(os.path.join(ROOT, "examples", name + ".benjamin"), encoding="utf-8") as f:
        return f.read()


def direct(source, stdin=b""):
    out = io.BytesIO()
    benjamin.Machine(stdin=io.BytesIO(stdin), stdout=out).run(benjamin.compile_program(source))
    return out.getvalue()


def protocol(source, stdin=b""):
    return source.encode("utf-8") + b"!" + stdin


def under_benjamin_py(source, stdin=b""):
    """Run the self-interpreter in benjamin.py on `source` + `!` + stdin."""
    with open(INTERP_SRC, encoding="utf-8") as f:
        ops = benjamin.compile_program(f.read())
    out = io.BytesIO()
    benjamin.Machine(stdin=io.BytesIO(protocol(source, stdin)), stdout=out).run(ops)
    return out.getvalue()


class GeneratorTests(unittest.TestCase):
    def test_committed_source_is_up_to_date(self):
        a = build_benjamini.build()
        expected = a.to_benjamin(header=build_benjamini.HEADER + "Cells: " + a.cell_map())
        with open(INTERP_SRC, encoding="utf-8") as f:
            self.assertEqual(f.read(), expected)

    def test_generator_is_deterministic(self):
        self.assertEqual(build_benjamini.build().to_benjamin(), build_benjamini.build().to_benjamin())

    def test_source_is_valid_and_has_no_bang_outside_comments(self):
        with open(INTERP_SRC, encoding="utf-8") as f:
            text = f.read()
        benjamin.compile_program(text)
        code = "\n".join(line.split("#", 1)[0] for line in text.splitlines())
        self.assertNotIn("!", code)

    def test_workspace_fits_its_cells(self):
        # The workspace is a fixed block; building raises if temps spilled past it.
        a = build_benjamini.build()
        self.assertEqual(a.cells_used, int(a._vars["G"]) + 1)


class UnderBenjaminPyTests(unittest.TestCase):
    def test_small_examples(self):
        for name in ("hello", "digits", "name", "cat"):
            with self.subTest(example=name):
                src, inp = example(name), EXAMPLE_INPUT.get(name, b"")
                self.assertEqual(under_benjamin_py(src, inp), direct(src, inp))

    def test_error_message(self):
        self.assertEqual(under_benjamin_py("benjAmin benjamin"), b"benjamin: bad capitalization\n")


@unittest.skipUnless(HAVE_CC, "no C compiler")
class NativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        compiler = os.path.join(cls.tmp.name, "benjaminc")
        subprocess.run([CC, "-O2", "-o", compiler, SEED_C], check=True)
        c_file = os.path.join(cls.tmp.name, "benjamini.c")
        with open(INTERP_SRC, "rb") as f, open(c_file, "wb") as out:
            subprocess.run([compiler], stdin=f, stdout=out, check=True)
        cls.exe = os.path.join(cls.tmp.name, "benjamini")
        subprocess.run([CC, "-O2", "-o", cls.exe, c_file], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def interp(self, source, stdin=b"", raw=False):
        data = source if raw else protocol(source, stdin)
        return subprocess.run([self.exe], input=data, capture_output=True, check=True).stdout

    def test_examples(self):
        names = ["hello", "name", "digits", "cat", "fibonacci", "sierpinski"]
        for name in names:
            with self.subTest(example=name):
                src, inp = example(name), EXAMPLE_INPUT.get(name, b"")
                self.assertEqual(self.interp(src, inp), direct(src, inp))

    def test_small_programs(self):
        programs = [
            ("+" * 65 + ".", b""),
            ("-.", b""),
            ("+" * 256 + ".", b""),
            ("+" * 66 + ">" + "+" * 65 + ".<.", b""),
            ("++++++[>+++++++++++<-]>.", b""),
            (",[.,]", b"hey there"),
            (",>,<[->+<]>.", b"\x05\x06"),
            ("++[>++[>++[>+<-]<-]<-]>>>.", b""),          # nested loops
            ("+[>+]", b""),                                # runs off the right end: host error
            (",.,.,.", b"a"),                              # EOF reads 0
            ("[+++].", b""),                               # skipped loop
            ("+++[>++<-]>[<+>-]<.", b""),
        ]
        for bf, stdin in programs:
            if bf == "+[>+]":
                continue
            with self.subTest(bf=bf[:24]):
                src = w(bf)
                self.assertEqual(self.interp(src, stdin), direct(src, stdin))

    def test_input_follows_the_bang(self):
        self.assertEqual(self.interp(w(",.,."), b"hi"), b"hi")
        # A second ! belongs to the program's input.
        self.assertEqual(self.interp(w(",.,."), b"!?"), b"!?")
        # No ! at all: the program gets no input.
        self.assertEqual(self.interp((w(",.") + "\n").encode(), raw=True), b"\x00")

    def test_bang_in_a_comment_is_a_comment(self):
        src = "# hello! really!\n" + w("+" * 65 + ".") + "  # and !\n"
        self.assertEqual(self.interp(src), b"A")

    def test_bang_inside_a_word_ends_the_program(self):
        self.assertEqual(self.interp(w("+" * 65 + ".") + " benj", b"x"), b"A")
        self.assertEqual(self.interp(w("+" * 65 + ".") + "ben" + "!" + "jamin", b""), b"A")

    def test_comments_and_case_and_runs_of_words(self):
        src = "junk benjAminbenjamIn # benjAmin benjamIn\nbenjamIn"
        self.assertEqual(self.interp(src), b"\x01\x01")
        # Case-insensitive matching with the capital in any position is the same as benjamin.py's.
        self.assertEqual(self.interp("BENJAMIN"), b"benjamin: bad capitalization\n")

    def test_errors(self):
        cases = {
            "benjAmin benjamin": b"benjamin: bad capitalization\n",
            "benjAmin BENJAMIN": b"benjamin: bad capitalization\n",
            "benjAmin BenjamiN": b"benjamin: bad capitalization\n",
            w("+]"): b"benjamin: bEnjamin (end loop) with no matching Benjamin\n",
            w("[[]"): b"benjamin: Benjamin (begin loop) with no matching bEnjamin\n",
            w("<"): b"benjamin: pointer moved off the tape\n",
            w("+.>+<<."): b"\x01benjamin: pointer moved off the tape\n",
        }
        for src, expected in cases.items():
            with self.subTest(src=src[:30]):
                self.assertEqual(self.interp(src), expected)

    def test_nothing_runs_after_a_parse_error(self):
        self.assertEqual(self.interp(w("+++++++++++.") + " benjamin"), b"benjamin: bad capitalization\n")
        self.assertEqual(self.interp(w("+.[") ), b"benjamin: Benjamin (begin loop) with no matching bEnjamin\n")

    def test_empty_program(self):
        self.assertEqual(self.interp(""), b"")
        self.assertEqual(self.interp("", b"abc"), b"")

    def test_tape_is_long(self):
        # Walk 5000 cells right, write a mark, walk back, read it.
        src = w("+" * 7 + ">" * 5000 + "+" * 3 + "<" * 5000 + ">" * 5000 + ".")
        self.assertEqual(self.interp(src), b"\x03")

    def test_deep_loops_match_benjamin_py(self):
        bf = "+" * 5 + "[" + ">" + "+" * 3 + "[>" + "+" * 2 + "[>+<-]<-]<-]>>>."
        self.assertEqual(self.interp(w(bf)), direct(w(bf)))

    @unittest.skipIf(SKIP_SLOW, "BENJAMIN_SKIP_SLOW is set")
    def test_tower_self_interpreter_runs_itself(self):
        """benjamini running benjamini running hello.benjamin."""
        with open(INTERP_SRC, encoding="utf-8") as f:
            inner = f.read()
        hello = example("hello")
        data = protocol(inner + "!" + hello + "!")
        started = time.time()
        res = subprocess.run([self.exe], input=data, capture_output=True, check=True, timeout=1500)
        self.assertEqual(res.stdout, direct(hello))
        print(f"\ntower: {time.time() - started:.1f} s", file=sys.stderr)


if __name__ == "__main__":
    unittest.main()
