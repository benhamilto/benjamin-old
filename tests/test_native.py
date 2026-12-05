"""Tests for the native compiler in bootstrap/ (benjaminelf.benjamin), which writes
Linux x86-64 ELF executables directly.

Most tests use the committed seed, bootstrap/benjaminelf.seed (itself such an
executable), to compile small programs, run the result and compare it with
benjamin.py. They are skipped when not on Linux x86-64. The test that rebuilds
the seed with benjamin.py takes about 30 s; set BENJAMIN_SKIP_SLOW=1 to skip it.
"""

import contextlib
import io
import os
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "bootstrap"))

import benjamin  # noqa: E402
import build_benjaminelf  # noqa: E402

BOOT = os.path.join(ROOT, "bootstrap")
SEED = os.path.join(BOOT, "benjaminelf.seed")
COMPILER_SRC = os.path.join(BOOT, "benjaminelf.benjamin")
NATIVE = sys.platform.startswith("linux") and platform.machine() in ("x86_64", "AMD64")
SKIP_SLOW = bool(os.environ.get("BENJAMIN_SKIP_SLOW"))

BLOCK = 16
PREFIX = build_benjaminelf.BLOCKS_OFF
MSG_CAP = b"benjamin: bad capitalization\n"
MSG_CLOSE = b"benjamin: bEnjamin (end loop) with no matching Benjamin\n"
MSG_OPEN = b"benjamin: Benjamin (begin loop) with no matching bEnjamin\n"
MSG_TAPE = b"benjamin: pointer moved off the tape\n"


def w(bf):
    return " ".join(benjamin.OP_TO_WORD[ch] for ch in bf)


def run_interpreter(source, stdin=b""):
    out = io.BytesIO()
    benjamin.Machine(stdin=io.BytesIO(stdin), stdout=out).run(benjamin.compile_program(source))
    return out.getvalue()


@unittest.skipUnless(NATIVE, "needs Linux on x86-64")
class NativeCompilerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.counter = 0

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def compile_bytes(self, source):
        if isinstance(source, str):
            source = source.encode("utf-8")
        res = subprocess.run([SEED], input=source, capture_output=True, check=True)
        return res.stdout

    def build(self, source):
        """Compile Benjamin source with the seed; return the path of the executable."""
        type(self).counter += 1
        path = os.path.join(self.tmp.name, f"prog{self.counter}")
        with open(path, "wb") as f:
            f.write(self.compile_bytes(source))
        os.chmod(path, 0o755)
        return path

    def run_exe(self, exe, stdin=b""):
        return subprocess.run([exe], input=stdin, capture_output=True)

    def run_native(self, source, stdin=b""):
        res = self.run_exe(self.build(source), stdin)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stderr, b"")
        return res.stdout

    def check(self, bf, stdin=b""):
        src = w(bf)
        self.assertEqual(self.run_native(src, stdin), run_interpreter(src, stdin), bf[:40])

    # ---- the file itself

    def test_seed_is_an_elf_executable(self):
        with open(SEED, "rb") as f:
            data = f.read()
        self.assertTrue(os.access(SEED, os.X_OK))
        self.assertEqual(data[:4], b"\x7fELF")
        self.assertEqual(data[4:6], b"\x02\x01")  # 64-bit, little endian
        e_type, e_machine = struct.unpack_from("<HH", data, 16)
        self.assertEqual((e_type, e_machine), (2, 0x3E))
        (phnum,) = struct.unpack_from("<H", data, 56)
        self.assertEqual(phnum, 2)

    def test_output_layout(self):
        n = 37
        out = self.compile_bytes(w("+-<>.,[]" * 4 + "+++++"))
        self.assertEqual(len(out), PREFIX + BLOCK * (n + 1))
        self.assertEqual(out[:PREFIX], build_benjaminelf.PREFIX)
        tags = [out[PREFIX + BLOCK * i + 15] for i in range(n + 1)]
        self.assertEqual(tags[:8], [5, 6, 4, 3, 7, 8, 1, 2])  # + - < > . , [ ]
        self.assertEqual(tags[-1], 0xFF)
        for i in range(n):
            self.assertEqual(out[PREFIX + BLOCK * i:PREFIX + BLOCK * (i + 1)], build_benjaminelf.BLOCKS[tags[i] - 1])

    def test_program_headers(self):
        out = self.compile_bytes(w("+"))
        (entry,) = struct.unpack_from("<Q", out, 24)
        (phoff,) = struct.unpack_from("<Q", out, 32)
        self.assertEqual(phoff, 64)
        code = struct.unpack_from("<IIQQQQQQ", out, 64)
        data = struct.unpack_from("<IIQQQQQQ", out, 64 + 56)
        # type, flags, offset, vaddr, paddr, filesz, memsz, align
        self.assertEqual(code[:2], (1, 7))
        self.assertEqual(code[5], code[6])  # filesz == memsz: nothing to zero past the file
        self.assertGreater(code[5], len(out))  # larger than the file: see bootstrap/README.md
        self.assertEqual(data[:2], (1, 6))
        self.assertEqual(data[5], 0)
        self.assertGreaterEqual(data[6], 30000)
        self.assertTrue(code[3] <= entry < code[3] + PREFIX)

    def test_empty_program(self):
        out = self.compile_bytes("")
        self.assertEqual(len(out), PREFIX + BLOCK)
        self.assertEqual(self.run_native(""), b"")

    # ---- behaviour matches the interpreter

    def test_small_programs_match_the_interpreter(self):
        programs = [
            ("+" * 65 + ".", b""),
            ("-.", b""),
            ("+" * 256 + ".", b""),
            ("+" * 257 + ".", b""),
            ("+" * 66 + ">" + "+" * 65 + ".<.", b""),
            ("++++++[>+++++++++++<-]>.", b""),
            (",[.,]", b"hey there"),
            ("+++,.", b""),
            (",>,<[->+<]>.", b"\x05\x06"),
            (",.,.,.", b"A"),
        ]
        for bf, stdin in programs:
            with self.subTest(bf=bf[:20]):
                self.check(bf, stdin)

    def test_nested_and_skipped_loops(self):
        programs = [
            "++[>++[>++[>+++<-]<-]<-]>>>.",                # nested, all taken
            "[+++.]",                                      # skipped at the start
            "[[[+++.]]]+.",                                # skipped with nested contents
            "+[-[+++.]]++.",                               # inner skipped, outer taken
            "++>+<[->[-<+>]<]>.",                          # loops that run once
            "+++[>+<[-]]>.",                               # nested clear
            "[]" * 50 + "+.",                              # many empty skipped loops
            "+[-[]]" + ".",                               # inner loop skipped at zero
            "++++[>++++[>++++<-]<-]>>[.-]",                # print the last cell down
        ]
        for bf in programs:
            with self.subTest(bf=bf[:30]):
                self.check(bf)

    def test_deep_nesting(self):
        n = 20000
        self.check("[" * n + "]" * n + "+++.")             # all skipped
        self.check("+" + "[" * 300 + "-" + "]" * 300 + "+.")  # taken once, unwinding 300 deep

    def test_loop_that_runs_many_times(self):
        self.check("+" * 200 + "[>+++++<-]>.")             # 200 iterations, wrapping
        self.check("-[>-<-]>.")                            # counts 255 down

    def test_eof_reads_zero(self):
        self.check(",.")                                   # no input at all
        self.check("+++,.")                                # the cell is overwritten by 0
        self.check(",.,.", b"x")
        self.check(",[.,]", b"")

    def test_output_is_flushed_before_reading(self):
        # The output buffer is written out before a read, so a prompt appears first.
        src = w("-[.-]" + ",.")                            # 255 bytes, then echo one input byte
        self.assertEqual(self.run_native(src, b"Z"), run_interpreter(src, b"Z"))

    def test_large_output(self):
        # 17 * 16 * 255 = 69,360 bytes: more than one 64 KiB output buffer.
        bf = "+" * 17 + "[>" + "+" * 16 + "[>-[.-]<-]<-]"
        out = self.run_native(w(bf))
        self.assertEqual(len(out), 69360)
        self.assertEqual(out, run_interpreter(w(bf)))

    def test_off_tape_is_an_error_at_run_time(self):
        for bf, before in (("+.<", b"\x01"), ("+." + ">" * 30000, b"\x01"), ("<", b"")):
            with self.subTest(bf=bf[:12]):
                res = self.run_exe(self.build(w(bf)))
                self.assertEqual(res.returncode, 1)
                self.assertEqual(res.stderr, MSG_TAPE)
                self.assertEqual(res.stdout, before)  # earlier output is kept
        # Exactly the first and last cells are fine.
        self.assertEqual(self.run_native(w(">" * 29999 + "+++.")), b"\x03")
        self.assertEqual(self.run_native(w("+++.>" + ">" * 29998 + "<" * 29999 + ".")), b"\x03\x03")

    def test_off_tape_inside_a_loop(self):
        res = self.run_exe(self.build(w("+[>+]")))
        self.assertEqual((res.returncode, res.stderr), (1, MSG_TAPE))
        res = self.run_exe(self.build(w("+[<]")))
        self.assertEqual((res.returncode, res.stderr), (1, MSG_TAPE))

    def test_examples_match_the_interpreter(self):
        for name, stdin in [("hello", b""), ("name", b""), ("digits", b""), ("cat", b"xyz"),
                            ("fibonacci", b""), ("sierpinski", b"")]:
            with self.subTest(example=name):
                with open(os.path.join(ROOT, "examples", name + ".benjamin"), encoding="utf-8") as f:
                    src = f.read()
                self.assertEqual(self.run_native(src, stdin), run_interpreter(src, stdin))

    def test_mandelbrot_matches_saved_output(self):
        with open(os.path.join(ROOT, "examples", "mandelbrot.benjamin"), encoding="utf-8") as f:
            out = self.run_native(f.read())
        with open(os.path.join(BOOT, "expected", "mandelbrot.out"), "rb") as f:
            self.assertEqual(out, f.read())

    def test_self_interpreter_runs_hello(self):
        with open(os.path.join(BOOT, "benjamini.benjamin"), encoding="utf-8") as f:
            interp = self.build(f.read())
        with open(os.path.join(ROOT, "examples", "hello.benjamin"), "rb") as f:
            prog = f.read()
        res = self.run_exe(interp, prog + b"!")
        self.assertEqual(res.stdout, run_interpreter(prog.decode("utf-8")))
        self.assertTrue(res.stdout.startswith(b"Hello World!"))

    # ---- front end

    def test_comments_and_noise_are_ignored(self):
        src = (
            "# Benjamin in a comment, and benjamin with no capitals\n"
            f"{w('+' * 65)} # benjamIn would print here\n"
            "benjamIn #Benjamin\n"
            "xbenjAminbenjamInbenjAmin!!benjamIn benjAmin\n"
        )
        self.assertEqual(self.run_native(src), run_interpreter(src))

    def test_commands_are_found_like_benjamin_py(self):
        for src in ("benj# x\namin benjAmin", "bbenjAmin benbenjAmin bEnjaBenjamin", "beNjaminbenjamiN",
                    "BENJAmin", "bEnJamin"):
            with self.subTest(src=src):
                try:
                    expected = "".join(op for op, _, _ in benjamin.tokenize(src))
                    benjamin.compile_program(src)
                    valid = True
                except benjamin.BenjaminError:
                    valid = False
                out = self.compile_bytes(src)
                tags = [out[i + 15] for i in range(PREFIX, len(out), BLOCK)]
                if valid:
                    ops = "".join("[]><+-.,"[t - 1] for t in tags[:-1])
                    self.assertEqual(ops, expected)
                else:
                    self.assertEqual(self.run_exe(self.build(src)).returncode, 1)

    # ---- compile errors show up when the executable starts

    def test_bad_capitalization(self):
        for bad in ("benjamin", "BENJAMIN", "BEnjamin", "benjAmiN", "BenjamiN"):
            with self.subTest(word=bad):
                with self.assertRaises(benjamin.BenjaminError):
                    benjamin.compile_program(bad)
                res = self.run_exe(self.build(f"{w('+.')} {bad} {w('+.')}"))
                self.assertEqual(res.returncode, 1)
                self.assertEqual(res.stderr, MSG_CAP)
                self.assertEqual(res.stdout, b"")  # nothing of the program ran

    def test_unmatched_loops(self):
        cases = [("+]", MSG_CLOSE), ("]", MSG_CLOSE), ("[]]", MSG_CLOSE), ("+.[", MSG_OPEN),
                 ("[[]", MSG_OPEN), ("+.[[]]]", MSG_CLOSE), ("[" * 300, MSG_OPEN), ("+" + "]" * 300, MSG_CLOSE)]
        for bf, msg in cases:
            with self.subTest(bf=bf[:12]):
                with self.assertRaises(benjamin.BenjaminError):
                    benjamin.compile_program(w(bf))
                res = self.run_exe(self.build(w(bf)))
                self.assertEqual(res.returncode, 1)
                self.assertEqual(res.stderr, msg)
                self.assertEqual(res.stdout, b"")

    def test_first_error_in_source_order_wins(self):
        res = self.run_exe(self.build(w("]") + " benjamin"))
        self.assertEqual(res.stderr, MSG_CLOSE)
        res = self.run_exe(self.build("benjamin " + w("]")))
        self.assertEqual(res.stderr, MSG_CAP)

    def test_program_too_large(self):
        # Hand-made file: 4.2 million blocks do not fit in the 64 MiB code segment.
        out = self.compile_bytes(w("+"))
        blocks = out[PREFIX:PREFIX + BLOCK]
        path = os.path.join(self.tmp.name, "toolarge")
        with open(path, "wb") as f:
            f.write(out[:PREFIX])
            f.write(blocks * 4_200_000)
        os.chmod(path, 0o755)
        res = self.run_exe(path)
        os.unlink(path)
        self.assertEqual(res.returncode, 1)
        self.assertEqual(res.stderr, b"benjamin: program too large\n")

    # ---- the compiler compiles itself

    def test_fixed_point_with_the_seed(self):
        """seed(source) == seed: compiling the compiler with itself gives the same file."""
        with open(SEED, "rb") as f:
            seed = f.read()
        with open(COMPILER_SRC, "rb") as f:
            source = f.read()
        stage2 = self.compile_bytes(source)
        self.assertEqual(stage2, seed, "bootstrap/benjaminelf.seed is stale; run bootstrap/native.sh with UPDATE_SEED=1")
        # And the executable made by the seed compiles the source to the same bytes again.
        path = os.path.join(self.tmp.name, "stage2")
        with open(path, "wb") as f:
            f.write(stage2)
        os.chmod(path, 0o755)
        again = subprocess.run([path], input=source, capture_output=True, check=True).stdout
        self.assertEqual(again, seed)

    @unittest.skipIf(SKIP_SLOW, "BENJAMIN_SKIP_SLOW is set")
    def test_seed_equals_what_benjamin_py_builds(self):
        """stage 1: benjamin.py running the compiler on its own source gives the seed."""
        with open(COMPILER_SRC, encoding="utf-8") as f:
            source = f.read()
        out = io.BytesIO()
        benjamin.Machine(stdin=io.BytesIO(source.encode()), stdout=out).run(benjamin.compile_program(source))
        with open(SEED, "rb") as f:
            self.assertEqual(out.getvalue(), f.read())


class GeneratorTests(unittest.TestCase):
    def test_committed_compiler_source_is_up_to_date(self):
        a = build_benjaminelf.build()
        expected = a.to_benjamin(header=build_benjaminelf.HEADER + "Cells: " + a.cell_map())
        with open(COMPILER_SRC, encoding="utf-8") as f:
            self.assertEqual(f.read(), expected)

    def test_generator_is_deterministic(self):
        self.assertEqual(build_benjaminelf.build().to_benjamin(), build_benjaminelf.build().to_benjamin())

    def test_compiler_source_is_valid_benjamin(self):
        with open(COMPILER_SRC, encoding="utf-8") as f:
            benjamin.compile_program(f.read())

    def test_block_templates(self):
        self.assertEqual(len(build_benjaminelf.PREFIX), build_benjaminelf.BLOCKS_OFF)
        self.assertEqual([b[15] for b in build_benjaminelf.BLOCKS], [1, 2, 3, 4, 5, 6, 7, 8])
        self.assertEqual(build_benjaminelf.BAD_BLOCK[15], 9)
        self.assertEqual(build_benjaminelf.STOP_BLOCK[15], 0xFF)
        for b in build_benjaminelf.BLOCKS + [build_benjaminelf.BAD_BLOCK, build_benjaminelf.STOP_BLOCK]:
            self.assertEqual(len(b), BLOCK)

    @unittest.skipUnless(shutil.which("nasm"), "nasm is not installed")
    def test_constants_match_nasm(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(build_benjaminelf.check_asm(), 0)


if __name__ == "__main__":
    unittest.main()
