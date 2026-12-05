#!/usr/bin/env bash
# Check the self-interpreter (bootstrap/benjamini.benjamin). See bootstrap/README.md.
#
#   bootstrap/selfinterp.sh             run the checks
#   BENJAMIN_SKIP_SLOW=1 ...            skip the tower (about 1.5 minutes)
#   BENJAMIN_MANDELBROT=1 ...           also try mandelbrot (hours; not part of the default run)
#   BUILD_DIR=/some/dir, CC=clang       as for bootstrap.sh
#
# Input to the interpreter is: program text, one `!`, the program's own input.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
BUILD="${BUILD_DIR:-build}"
CC="${CC:-gcc}"
PY="${PYTHON:-python3}"
mkdir -p "$BUILD"

header() { printf '\n==== %s ====\n' "$*"; }
fail() { printf 'FAIL: %s\n' "$*" >&2; exit 1; }
now() { date +%s.%N; }
since() { awk -v s="$1" -v e="$(now)" 'BEGIN { printf "%.2f", e - s }'; }
input_for() { if [ "$1" = cat ]; then printf 'xyz'; fi; }
# feed NAME: the example, a `!`, then its input
feed() { cat "examples/$1.benjamin"; printf '!'; input_for "$1"; }

header "Source: benjamini.benjamin is what build_benjamini.py generates"
"$PY" bootstrap/build_benjamini.py -o "$BUILD/benjamini.benjamin"
cmp "$BUILD/benjamini.benjamin" bootstrap/benjamini.benjamin \
  || fail "bootstrap/benjamini.benjamin is out of date; rerun bootstrap/build_benjamini.py"
echo "up to date"

header "Under benjamin.py: the self-interpreter runs the small examples"
for name in hello digits name cat fibonacci; do
  t=$(now)
  feed "$name" | "$PY" benjamin.py bootstrap/benjamini.benjamin > "$BUILD/$name.si.py.out"
  input_for "$name" | "$PY" benjamin.py "examples/$name.benjamin" > "$BUILD/$name.ref.out"
  cmp "$BUILD/$name.si.py.out" "$BUILD/$name.ref.out" || fail "$name: self-interpreter output differs from benjamin.py"
  printf '  %-12s ok (%s s)\n' "$name" "$(since "$t")"
done

header "Native: compile the self-interpreter with the compiler built from benjaminc.c"
"$CC" -O2 -o "$BUILD/seed" bootstrap/benjaminc.c
"$BUILD/seed" < bootstrap/benjamini.benjamin > "$BUILD/benjamini.c"
"$CC" -O2 -o "$BUILD/benjamini" "$BUILD/benjamini.c"
echo "built $BUILD/benjamini"

header "Native: every example through the self-interpreter"
for src in examples/*.benjamin; do
  name="$(basename "$src" .benjamin)"
  if [ "$name" = mandelbrot ] && [ "${BENJAMIN_MANDELBROT:-0}" != 1 ]; then
    echo "  mandelbrot   skipped (takes hours; BENJAMIN_MANDELBROT=1 to run it)"
    continue
  fi
  t=$(now)
  feed "$name" | "$BUILD/benjamini" > "$BUILD/$name.si.out"
  if [ "$name" = mandelbrot ]; then
    cmp "$BUILD/$name.si.out" bootstrap/expected/mandelbrot.out || fail "$name: differs from the saved output"
  else
    input_for "$name" | "$PY" benjamin.py "$src" > "$BUILD/$name.ref.out"
    cmp "$BUILD/$name.si.out" "$BUILD/$name.ref.out" || fail "$name: differs from benjamin.py"
  fi
  printf '  %-12s ok (%s s, %s bytes)\n' "$name" "$(since "$t")" "$(wc -c < "$BUILD/$name.si.out")"
done

header "Errors"
check_error() {
  local expected="$1" text="$2" got
  got="$(printf '%s' "$text" | "$BUILD/benjamini")"
  [ "$got" = "$expected" ] || fail "for input '$text' expected '$expected', got '$got'"
  printf '  ok: %s\n' "$expected"
}
check_error "benjamin: bad capitalization" 'benjAmin benjamin'
check_error "benjamin: bEnjamin (end loop) with no matching Benjamin" 'benjAmin bEnjamin'
check_error "benjamin: Benjamin (begin loop) with no matching bEnjamin" 'Benjamin'
check_error "benjamin: pointer moved off the tape" 'benJamin'

if [ "${BENJAMIN_SKIP_SLOW:-0}" = 1 ]; then
  header "Tower skipped (BENJAMIN_SKIP_SLOW=1)"
else
  header "Tower: native benjamini runs benjamini.benjamin, which runs hello.benjamin"
  # Layout: inner interpreter source ! hello source ! (hello needs no input)
  { cat bootstrap/benjamini.benjamin; printf '!'; cat examples/hello.benjamin; printf '!'; } > "$BUILD/tower.in"
  t=$(now)
  "$BUILD/benjamini" < "$BUILD/tower.in" > "$BUILD/tower.out"
  cmp "$BUILD/tower.out" "$BUILD/hello.ref.out" || fail "tower output differs from running hello directly"
  printf '  hello via two interpreters: ok (%s s)\n' "$(since "$t")"
fi

header "All self-interpreter checks passed"
