"""Tests for the Benjamin-to-C compiler in bootstrap/ (written in Benjamin).

Most tests use the native compiler built from the committed seed
bootstrap/benjaminc.c with gcc, and are skipped if there is no C compiler.
One test runs the compiler under benjamin.py on its own source (about 25 s);
set BENJAMIN_SKIP_SLOW=1 to skip it.
"""

import io
import os
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import benjamin  # noqa: E402
sys.path.insert(0, os.path.join(ROOT, "bootstrap"))
import build_benjaminc  # noqa: E402

BOOT = os.path.join(ROOT, "bootstrap")
SEED_C = os.path.join(BOOT, "benjaminc.c")
COMPILER_SRC = os.path.join(BOOT, "benjaminc.benjamin")
CC = os.environ.get("CC", "gcc")
HAVE_CC = shutil.which(CC) is not None

# What the generated C looks like for each command (one statement per line).
LINE_TO_OP = {
    "while(*p){": "[", "}": "]", "if(++p>=t+30000)die();": ">", "if(p==t)die();--p;": "<",
    "++*p;": "+", "--*p;": "-", "putchar(*p);": ".", "c=getchar();*p=c==EOF?0:c;": ",",
}


def w(bf):
    return " ".join(benjamin.OP_TO_WORD[ch] for ch in bf)


def run_interpreter(source, stdin=b""):
    out = io.BytesIO()
    benjamin.Machine(stdin=io.BytesIO(stdin), stdout=out).run(benjamin.compile_program(source))
    return out.getvalue()


@unittest.skipUnless(HAVE_CC, "no C compiler")
class NativeCompilerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.compiler = os.path.join(cls.tmp.name, "benjaminc")
        subprocess.run([CC, "-O2", "-o", cls.compiler, SEED_C], check=True)
        cls.counter = 0

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def to_c(self, source):
        if isinstance(source, str):
            source = source.encode("utf-8")
        res = subprocess.run([self.compiler], input=source, capture_output=True, check=True)
        return res.stdout.decode("latin-1")

    def build(self, source):
        """Compile Benjamin source to a native executable; return its path."""
        type(self).counter += 1
        base = os.path.join(self.tmp.name, f"prog{self.counter}")
        with open(base + ".c", "w", encoding="latin-1") as f:
            f.write(self.to_c(source))
        subprocess.run([CC, "-O2", "-o", base, base + ".c"], check=True, capture_output=True)
        return base

    def run_native(self, source, stdin=b""):
        exe = self.build(source)
        return subprocess.run([exe], input=stdin, capture_output=True, check=True).stdout

    def commands_in(self, c_text):
        """The Brainfuck ops in generated C, read back from its statements."""
        body = c_text.split("(void)c;\n", 1)[1].rsplit("return 0;}", 1)[0]
        return "".join(LINE_TO_OP[line] for line in body.splitlines() if not line.startswith("#error"))

    # ---- behaviour matches the interpreter

    def test_small_programs_match_the_interpreter(self):
        programs = [
            ("+" * 65 + ".", b""),
            ("-.", b""),
            ("+" * 256 + ".", b""),
            ("+" * 66 + ">" + "+" * 65 + ".<.", b""),
            ("++++++[>+++++++++++<-]>.", b""),
            (",[.,]", b"hey there"),
            ("+++,.", b""),
            (",>,<[->+<]>.", b"\x05\x06"),
        ]
        for bf, stdin in programs:
            with self.subTest(bf=bf[:20]):
                src = w(bf)
                self.assertEqual(self.run_native(src, stdin), run_interpreter(src, stdin))

    def test_off_tape_is_an_error_at_run_time(self):
        for bf in ("<", ">" * 30000):
            exe = self.build(w(bf))
            res = subprocess.run([exe], capture_output=True)
            self.assertEqual(res.returncode, 1)
            self.assertIn(b"off the tape", res.stderr)
        # Exactly the last cell is fine.
        self.assertEqual(self.run_native(w(">" * 29999 + "+++.")), b"\x03")

    def test_examples_match_the_interpreter(self):
        for name, stdin in [("hello", b""), ("name", b""), ("digits", b""), ("cat", b"xyz"),
                            ("fibonacci", b""), ("sierpinski", b"")]:
            with self.subTest(example=name):
                path = os.path.join(ROOT, "examples", name + ".benjamin")
                with open(path, encoding="utf-8") as f:
                    src = f.read()
                self.assertEqual(self.run_native(src, stdin), run_interpreter(src, stdin))

    def test_mandelbrot_matches_saved_output(self):
        # benjamin.py needs minutes for this one; compare with the output it produced.
        saved = os.path.join(BOOT, "expected", "mandelbrot.out")
        with open(os.path.join(ROOT, "examples", "mandelbrot.benjamin"), encoding="utf-8") as f:
            out = self.run_native(f.read())
        with open(saved, "rb") as f:
            self.assertEqual(out, f.read())
        self.assertEqual(out.count(b"\n"), 48)

    # ---- front end

    def test_comments_are_ignored(self):
        src = (
            "# Benjamin in a comment, and benjamin with no capitals\n"
            f"{w('+' * 65)} # benjamIn would print here\n"
            "benjamIn #Benjamin\n"
        )
        self.assertEqual(self.run_native(src), b"A")
        self.assertEqual(self.commands_in(self.to_c(src)), "+" * 65 + ".")

    def test_comment_resets_a_partial_word(self):
        # "benj" then a comment then "amin" on the next line is not a word.
        c = self.to_c("benj# x\namin benjAmin")
        self.assertEqual(self.commands_in(c), "+")
        self.assertNotIn("#error", c)

    def test_bad_capitalization_is_an_error_line(self):
        for bad in ("benjamin", "BENJAMIN", "BEnjamin", "benjAmiN", "BenjamiN"):
            with self.subTest(word=bad):
                c = self.to_c(f"benjAmin {bad} benjAmin")
                self.assertIn('#error "bad capitalization of benjamin"\n', c)
                with self.assertRaises(benjamin.BenjaminError):
                    benjamin.compile_program(bad)
                res = subprocess.run([CC, "-fsyntax-only", "-x", "c", "-"], input=c.encode("latin-1"),
                                     capture_output=True)
                self.assertNotEqual(res.returncode, 0)
                self.assertIn(b"bad capitalization of benjamin", res.stderr)

    def test_unmatched_loops_are_error_lines(self):
        for bf in ("+[", "+]", "[[]", "[]]"):
            with self.subTest(bf=bf):
                c = self.to_c(w(bf))
                self.assertIn("#error", c)
                res = subprocess.run([CC, "-fsyntax-only", "-x", "c", "-"], input=c.encode("latin-1"),
                                     capture_output=True)
                self.assertNotEqual(res.returncode, 0)
        self.assertNotIn("#error", self.to_c(w("[[]][]")))

    def test_words_run_together_and_surrounded_by_text(self):
        src = "xbenjAminbenjamInbenjAmin!!benjamIn benjAmin"
        self.assertEqual(self.commands_in(self.to_c(src)), "+.+.+")

    def test_partial_words_restart_on_b(self):
        # A mismatch restarts the word on b/B: "bbenjAmin", "benbenjAmin", "bEnjaBenjamin" ("bEnja" fails, then "Benjamin").
        src = "bbenjAmin benbenjAmin bEnjaBenjamin"
        self.assertEqual(self.commands_in(self.to_c(src)), "++[")
        self.assertEqual("".join(op for op, _, _ in benjamin.tokenize(src)), "++[")
        self.assertEqual(self.commands_in(self.to_c("beNjaminbenjamiN")), ">,")

    def test_empty_and_no_trailing_newline(self):
        c = self.to_c("")
        self.assertEqual(self.commands_in(c), "")
        self.assertTrue(c.endswith("return 0;}\n"))
        self.assertEqual(self.commands_in(self.to_c("benjAmin")), "+")

    def test_random_sources_match_the_front_end_of_benjamin_py(self):
        rng = random.Random(1234)
        pieces = [w("+"), w("-"), w("<"), w(">"), w("."), w(","), w("["), w("]"), "benjamin", "BENJAMIN",
                  "benj", "amin", "b", "B", "#", "# Benjamin\n", "\n", " ", "\t", "x", "benjAmi", "enjamin",
                  "benjaminbenjamin", "bEnjAmin", "Ben", "jAmin", "\r\n", "benjaMin"]
        for case in range(300):
            src = "".join(rng.choice(pieces) for _ in range(rng.randint(0, 40)))
            try:
                expected = "".join(op for op, _, _ in benjamin.tokenize(src))
                benjamin.compile_program(src)  # also checks loop matching
                valid = True
            except benjamin.BenjaminError:
                valid = False
            c = self.to_c(src)
            with self.subTest(case=case, source=src):
                if valid:
                    self.assertNotIn("#error", c)
                    self.assertEqual(self.commands_in(c), expected)
                else:
                    self.assertIn("#error", c)


class GeneratorTests(unittest.TestCase):
    def test_committed_compiler_source_is_up_to_date(self):
        a = build_benjaminc.build()
        expected = a.to_benjamin(header=build_benjaminc.HEADER + "Cells: " + a.cell_map())
        with open(COMPILER_SRC, encoding="utf-8") as f:
            self.assertEqual(f.read(), expected)

    def test_generator_is_deterministic(self):
        def gen():
            return build_benjaminc.build().to_benjamin()
        self.assertEqual(gen(), gen())

    def test_compiler_source_is_valid_benjamin(self):
        with open(COMPILER_SRC, encoding="utf-8") as f:
            benjamin.compile_program(f.read())


class InterpretedCompilerTests(unittest.TestCase):
    """The compiler itself, running under benjamin.py."""

    def compile_with_stage0(self, source):
        with open(COMPILER_SRC, encoding="utf-8") as f:
            ops = benjamin.compile_program(f.read())
        out = io.BytesIO()
        benjamin.Machine(stdin=io.BytesIO(source.encode()), stdout=out).run(ops)
        return out.getvalue().decode("latin-1")

    def test_small_program_matches_the_seed(self):
        with open(SEED_C, encoding="latin-1") as f:
            seed_c = f.read()
        self.assertIn("int main(void)", seed_c)
        c = self.compile_with_stage0(w("+++."))
        self.assertTrue(c.startswith("#include <stdio.h>\n"))
        self.assertIn("++*p;\n++*p;\n++*p;\nputchar(*p);\nreturn 0;}\n", c)

    def test_bad_capitalization_under_the_interpreter(self):
        c = self.compile_with_stage0("benjAmin Benjamin BENJAMIN")
        self.assertIn('#error "bad capitalization of benjamin"', c)

    @unittest.skipIf(os.environ.get("BENJAMIN_SKIP_SLOW"), "BENJAMIN_SKIP_SLOW is set")
    def test_fixed_point(self):
        """stage1.c (made by benjamin.py) == the committed seed == stage2.c (made natively)."""
        with open(COMPILER_SRC, encoding="utf-8") as f:
            source = f.read()
        stage1_c = self.compile_with_stage0(source)
        with open(SEED_C, encoding="latin-1") as f:
            self.assertEqual(stage1_c, f.read(), "bootstrap/benjaminc.c is stale; run bootstrap.sh with UPDATE_SEED=1")
        if HAVE_CC:
            with tempfile.TemporaryDirectory() as tmp:
                c_file, exe = os.path.join(tmp, "stage1.c"), os.path.join(tmp, "stage1")
                with open(c_file, "w", encoding="latin-1") as f:
                    f.write(stage1_c)
                subprocess.run([CC, "-O2", "-o", exe, c_file], check=True)
                stage2 = subprocess.run([exe], input=source.encode(), capture_output=True, check=True)
            self.assertEqual(stage2.stdout.decode("latin-1"), stage1_c)


if __name__ == "__main__":
    unittest.main()
