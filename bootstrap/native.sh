#!/usr/bin/env bash
# Build and check the native (ELF-writing) Benjamin compiler. See bootstrap/README.md.
#
#   bootstrap/native.sh                  run and verify everything
#   UPDATE_SEED=1 bootstrap/native.sh    also overwrite bootstrap/benjaminelf.seed with stage 1
#   BUILD_DIR=/some/dir ...              keep build products elsewhere (default: build/)
#   BENJAMIN_TOWER=1 ...                 also run the (slow) tower: benjamini running benjamini running hello
#   CC=clang ...                         C compiler for the cross-check (default: gcc);
#                                        the cross-check is skipped if there is none
#
# Linux x86-64 only. Nothing but benjamin.py and the generated executables is
# used for the chain itself; the C compiler only appears in the cross-check.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
BUILD="${BUILD_DIR:-build}/native"
CC="${CC:-gcc}"
PY="${PYTHON:-python3}"
mkdir -p "$BUILD"

[ "$(uname -s)" = Linux ] && [ "$(uname -m)" = x86_64 ] || { echo "native.sh needs Linux on x86-64" >&2; exit 1; }

header() { printf '\n==== %s ====\n' "$*"; }
fail() { printf 'FAIL: %s\n' "$*" >&2; exit 1; }
timed() {
  local start end
  start=$(date +%s.%N)
  "$@"
  end=$(date +%s.%N)
  awk -v s="$start" -v e="$end" 'BEGIN { printf "  (%.2f s)\n", e - s }' >&2
}
# w "bf code": Benjamin words for a string of the Brainfuck commands [ ] > < + - . ,
w() {
  "$PY" -c '
import sys
m = dict(zip("[]><+-.,", ["Benjamin", "bEnjamin", "beNjamin", "benJamin", "benjAmin", "benjaMin", "benjamIn", "benjamiN"]))
print(" ".join(m[c] for c in sys.argv[1]))' "$1"
}
# compile SRC-FILE EXE using stage 1
compile() { "$BUILD/stage1" < "$1" > "$2"; chmod +x "$2"; }
# expect_error SOURCE-TEXT MESSAGE: the executable must print MESSAGE on stderr, nothing on stdout, exit 1
expect_error() {
  local text="$1" msg="$2" rc=0
  printf '%s' "$text" | "$BUILD/stage1" > "$BUILD/err.exe"; chmod +x "$BUILD/err.exe"
  "$BUILD/err.exe" > "$BUILD/err.out" 2> "$BUILD/err.err" < /dev/null || rc=$?
  [ "$rc" = 1 ] || fail "expected exit status 1, got $rc, for: ${text:0:60}"
  [ ! -s "$BUILD/err.out" ] || fail "unexpected stdout for: ${text:0:60}"
  [ "$(cat "$BUILD/err.err")" = "$msg" ] || fail "wrong message for: ${text:0:60}: $(cat "$BUILD/err.err")"
  printf '  %-34s -> exit 1, "%s"\n' "${text:0:34}" "$msg"
}

header "Stage 0: benjamin.py and the generated compiler source"
"$PY" bootstrap/build_benjaminelf.py -o "$BUILD/benjaminelf.benjamin"
cmp "$BUILD/benjaminelf.benjamin" bootstrap/benjaminelf.benjamin \
  || fail "bootstrap/benjaminelf.benjamin is out of date; rerun bootstrap/build_benjaminelf.py"
echo "bootstrap/benjaminelf.benjamin matches what build_benjaminelf.py generates"
if command -v nasm > /dev/null; then
  "$PY" bootstrap/build_benjaminelf.py --check-asm || fail "the constants in build_benjaminelf.py differ from elfruntime.asm"
else
  echo "nasm not installed: skipping the check of the machine code against bootstrap/elfruntime.asm"
fi

header "Stage 1: benjamin.py runs benjaminelf.benjamin on itself -> stage1 (an ELF executable)"
timed "$PY" benjamin.py bootstrap/benjaminelf.benjamin < bootstrap/benjaminelf.benjamin > "$BUILD/stage1"
chmod +x "$BUILD/stage1"
echo "stage1: $(wc -c < "$BUILD/stage1") bytes"
[ "$(head -c 4 "$BUILD/stage1" | od -An -c | tr -d ' ')" = '177ELF' ] || fail "stage1 is not an ELF file"

header "Stage 2: the native stage1 compiles benjaminelf.benjamin -> stage2"
timed "$BUILD/stage1" < bootstrap/benjaminelf.benjamin > "$BUILD/stage2"
chmod +x "$BUILD/stage2"

header "Fixed point: stage1 and stage2 must be identical (no C compiler involved)"
cmp "$BUILD/stage1" "$BUILD/stage2" || fail "stage1 and stage2 differ"
echo "identical ($(wc -c < "$BUILD/stage2") bytes)"
"$BUILD/stage2" < bootstrap/benjaminelf.benjamin | cmp - "$BUILD/stage1" || fail "stage2 does not reproduce stage1"
echo "stage2 compiling the source again gives the same file"

header "Cross-check: the same compiler built through the C path"
if command -v "$CC" > /dev/null; then
  "$CC" -O2 -o "$BUILD/cseed" bootstrap/benjaminc.c
  "$BUILD/cseed" < bootstrap/benjaminelf.benjamin > "$BUILD/elfcompiler.c"
  "$CC" -O2 -o "$BUILD/cpath" "$BUILD/elfcompiler.c"
  "$BUILD/cpath" < bootstrap/benjaminelf.benjamin > "$BUILD/cpath.out"
  cmp "$BUILD/cpath.out" "$BUILD/stage1" || fail "the C-path compiler's output differs from stage1"
  echo "benjaminc.c -> $CC -> benjaminelf.c -> $CC: its output on benjaminelf.benjamin is identical to stage1"
else
  echo "no C compiler ($CC): cross-check skipped"
fi

header "Seed: bootstrap/benjaminelf.seed must equal stage1"
if [ "${UPDATE_SEED:-0}" = 1 ]; then
  cp "$BUILD/stage1" bootstrap/benjaminelf.seed
  chmod +x bootstrap/benjaminelf.seed
  echo "updated bootstrap/benjaminelf.seed"
fi
[ -x bootstrap/benjaminelf.seed ] || fail "bootstrap/benjaminelf.seed is missing or not executable (run with UPDATE_SEED=1)"
cmp bootstrap/benjaminelf.seed "$BUILD/stage1" || fail "bootstrap/benjaminelf.seed is out of date (rerun with UPDATE_SEED=1)"
bootstrap/benjaminelf.seed < bootstrap/benjaminelf.benjamin | cmp - "$BUILD/stage1" \
  || fail "the seed does not reproduce stage1"
echo "seed matches stage1 ($(wc -c < bootstrap/benjaminelf.seed) bytes), and reproduces it from the source"

header "Examples: executables from stage1 vs benjamin.py"
for src in examples/*.benjamin; do
  name="$(basename "$src" .benjamin)"
  input="$BUILD/$name.in"
  if [ "$name" = cat ]; then printf 'xyz' > "$input"; else : > "$input"; fi
  compile "$src" "$BUILD/$name"
  start=$(date +%s.%N)
  "$BUILD/$name" < "$input" > "$BUILD/$name.native.out"
  secs=$(awk -v s="$start" -v e="$(date +%s.%N)" 'BEGIN { printf "%.2f", e - s }')
  if [ "$name" = mandelbrot ]; then
    mandelbrot_secs=$secs
    cmp "$BUILD/$name.native.out" bootstrap/expected/mandelbrot.out \
      || fail "$name: output differs from the saved benjamin.py output"
    how="saved benjamin.py output"
  else
    "$PY" benjamin.py "$src" < "$input" > "$BUILD/$name.ref.out"
    cmp "$BUILD/$name.native.out" "$BUILD/$name.ref.out" || fail "$name: output differs from benjamin.py"
    how="benjamin.py"
  fi
  printf '  %-12s ok (same as %s, %s bytes, ran in %s s)\n' "$name" "$how" "$(wc -c < "$BUILD/$name.native.out")" "$secs"
done

header "The self-interpreter, compiled by stage1, runs hello through itself"
compile bootstrap/benjamini.benjamin "$BUILD/benjamini"
(cat examples/hello.benjamin; printf '!') | "$BUILD/benjamini" > "$BUILD/hello.interp.out"
[ "$(cat "$BUILD/hello.interp.out")" = "Hello World!" ] || fail "benjamini did not print Hello World!"
echo "benjamini runs hello: $(cat "$BUILD/hello.interp.out")"
if [ "${BENJAMIN_TOWER:-0}" = 1 ]; then
  # Slow: the interpreter interpreting itself interpreting hello (minutes).
  (cat bootstrap/benjamini.benjamin; printf '!'; cat examples/hello.benjamin; printf '!') | "$BUILD/benjamini" > "$BUILD/tower.out"
  [ "$(cat "$BUILD/tower.out")" = "Hello World!" ] || fail "tower did not print Hello World!"
  echo "benjamini runs benjamini runs hello: $(cat "$BUILD/tower.out")"
fi

header "Run-time behaviour: tape ends, end of input, wrapping"
compile <(w ">>+++.") "$BUILD/t1"; [ "$("$BUILD/t1" | od -An -tu1 | tr -d ' ')" = 3 ] || fail "plain program"
compile <(w ",.,.") "$BUILD/t2"
[ "$(printf 'A' | "$BUILD/t2" | od -An -tu1 | tr -s ' ')" = " 65 0" ] || fail "EOF should read 0"
compile <(w "-.") "$BUILD/t3"; [ "$("$BUILD/t3" | od -An -tu1 | tr -d ' ')" = 255 ] || fail "0 - 1 should be 255"
compile <(w "$("$PY" -c 'print("+"*257+".")')") "$BUILD/t4"; [ "$("$BUILD/t4" | od -An -tu1 | tr -d ' ')" = 1 ] || fail "257 increments should be 1"
echo "  ok"
for prog in "<" "$("$PY" -c 'print(">"*30000)')"; do
  compile <(w "+.$prog") "$BUILD/off"
  rc=0; "$BUILD/off" > "$BUILD/off.out" 2> "$BUILD/off.err" || rc=$?
  [ "$rc" = 1 ] || fail "off-tape: expected exit 1, got $rc"
  [ "$(cat "$BUILD/off.err")" = "benjamin: pointer moved off the tape" ] || fail "off-tape: wrong message"
  [ "$(od -An -tu1 < "$BUILD/off.out" | tr -d ' ')" = 1 ] || fail "off-tape: output before the error was lost"
done
echo "  off either end of the tape: exit 1, message on stderr, earlier output kept"
compile <(w ">$("$PY" -c 'print(">"*29998)')+++.") "$BUILD/last"
[ "$("$BUILD/last" | od -An -tu1 | tr -d ' ')" = 3 ] || fail "the last cell (29999) should be usable"
echo "  the last cell (29999) is usable"

header "Compile errors (reported when the executable starts, before anything runs)"
expect_error "$(w '+.') benjamin $(w '+.')" "benjamin: bad capitalization"
expect_error "$(w '+.') BENJAMIN" "benjamin: bad capitalization"
expect_error "$(w '+.') BenjamiN" "benjamin: bad capitalization"
expect_error "$(w '+.]')" "benjamin: bEnjamin (end loop) with no matching Benjamin"
expect_error "$(w '[[]')" "benjamin: Benjamin (begin loop) with no matching bEnjamin"
expect_error "$(w '+.[')" "benjamin: Benjamin (begin loop) with no matching bEnjamin"
expect_error "$(w '[]]')" "benjamin: bEnjamin (end loop) with no matching Benjamin"

header "Timing: mandelbrot"
echo "  mandelbrot, native code from stage1: $mandelbrot_secs s (about four minutes in benjamin.py)"

header "All checks passed"
