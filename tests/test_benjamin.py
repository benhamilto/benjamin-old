"""Tests for the Benjamin interpreter. Run with: python3 -m unittest discover tests"""

import io
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import benjamin  # noqa: E402
import bf2benjamin  # noqa: E402
import text2benjamin  # noqa: E402


def run(source, stdin=b""):
    out = io.BytesIO()
    benjamin.Machine(stdin=io.BytesIO(stdin), stdout=out).run(benjamin.compile_program(source))
    return out.getvalue()


def run_example(name, stdin=b""):
    with open(os.path.join(ROOT, "examples", name), encoding="utf-8") as f:
        return run(f.read(), stdin)


def w(bf):
    """Spell a Brainfuck string as Benjamin words, to keep tests short."""
    return " ".join(benjamin.OP_TO_WORD[ch] for ch in bf)


class LanguageTests(unittest.TestCase):
    def test_each_capital_position_is_a_command(self):
        self.assertEqual(
            benjamin.WORD_TO_OP,
            {
                "Benjamin": "[", "bEnjamin": "]", "beNjamin": ">", "benJamin": "<",
                "benjAmin": "+", "benjaMin": "-", "benjamIn": ".", "benjamiN": ",",
            },
        )

    def test_add_and_output(self):
        self.assertEqual(run(w("+" * 65 + ".")), b"A")

    def test_cells_wrap_around(self):
        self.assertEqual(run(w("-.")), b"\xff")
        self.assertEqual(run(w("+" * 256 + ".")), b"\x00")

    def test_pointer_moves(self):
        self.assertEqual(run(w("+" * 66 + ">" + "+" * 65 + ".<.")), b"AB")

    def test_loop(self):
        # 6 * 11 = 66 = 'B'
        self.assertEqual(run(w("++++++[>+++++++++++<-]>.")), b"B")

    def test_input_and_eof(self):
        self.assertEqual(run(w(",[.,]"), b"hey"), b"hey")
        self.assertEqual(run(w("+++,."), b""), b"\x00")

    def test_separators_comments_and_other_text_are_ignored(self):
        self.assertEqual(run("benjAminbenjAmin\nxx benjAmin, then benjamIn"), b"\x03")
        self.assertEqual(run("benjAmin # Benjamin in a comment is fine\nbenjamIn"), b"\x01")

    def test_wrong_capitalization_is_an_error(self):
        for bad in ("benjamin", "BENJAMIN", "BEnjamin"):
            with self.assertRaises(benjamin.BenjaminError):
                benjamin.compile_program(bad)

    def test_unmatched_loops_are_errors(self):
        with self.assertRaises(benjamin.BenjaminError):
            benjamin.compile_program(w("+["))
        with self.assertRaises(benjamin.BenjaminError):
            benjamin.compile_program(w("+]"))

    def test_pointer_off_tape_is_an_error(self):
        with self.assertRaises(benjamin.BenjaminError):
            run(w("<"))


class ExampleTests(unittest.TestCase):
    def test_hello(self):
        self.assertEqual(run_example("hello.benjamin"), b"Hello World!\n")

    def test_name(self):
        self.assertEqual(run_example("name.benjamin"), b"Benjamin\n")

    def test_digits(self):
        self.assertEqual(run_example("digits.benjamin"), b"0123456789\n")

    def test_cat(self):
        self.assertEqual(run_example("cat.benjamin", b"x"), b"x")

    def test_fibonacci(self):
        self.assertEqual(run_example("fibonacci.benjamin"), b"1, 1, 2, 3, 5, 8, 13, 21, 34, 55, 89")

    def test_sierpinski(self):
        out = run_example("sierpinski.benjamin").decode().split("\n\r")[:-1]
        self.assertEqual(len(out), 32)
        self.assertEqual(out[0].strip(), "*")


class ToolTests(unittest.TestCase):
    def test_bf2benjamin_moves_comments_out_of_the_way(self):
        self.assertEqual(
            bf2benjamin.translate("+++ add three\n"),
            "benjAmin benjAmin benjAmin  # add three\n",
        )

    def test_text2benjamin_round_trip(self):
        text = "Any text, even ünïcode ✓\n"
        self.assertEqual(run(text2benjamin.generate(text)), text.encode("utf-8"))


if __name__ == "__main__":
    unittest.main()
