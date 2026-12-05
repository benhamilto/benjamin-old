#!/usr/bin/env bash
# Run the whole bootstrapping chain and check it. See bootstrap/README.md.
#
#   bootstrap/bootstrap.sh              run and verify everything
#   UPDATE_SEED=1 bootstrap/bootstrap.sh   also overwrite bootstrap/benjaminc.c with the new stage 1 C
#   BUILD_DIR=/some/dir bootstrap/bootstrap.sh   keep build products elsewhere (default: build/)
#   CC=clang bootstrap/bootstrap.sh     use another C compiler (default: gcc)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
BUILD="${BUILD_DIR:-build}"
CC="${CC:-gcc}"
PY="${PYTHON:-python3}"
mkdir -p "$BUILD"

header() { printf '\n==== %s ====\n' "$*"; }
fail() { printf 'FAIL: %s\n' "$*" >&2; exit 1; }
# Print the wall-clock seconds taken by a command to stderr as "  (N s)".
timed() {
  local start end
  start=$(date +%s.%N)
  "$@"
  end=$(date +%s.%N)
  awk -v s="$start" -v e="$end" 'BEGIN { printf "  (%.2f s)\n", e - s }' >&2
}

header "Stage 0: benjamin.py (the Python interpreter) and the generated compiler source"
"$PY" bootstrap/build_benjaminc.py -o "$BUILD/benjaminc.benjamin"
cmp "$BUILD/benjaminc.benjamin" bootstrap/benjaminc.benjamin \
  || fail "bootstrap/benjaminc.benjamin is out of date; rerun bootstrap/build_benjaminc.py"
echo "bootstrap/benjaminc.benjamin matches what build_benjaminc.py generates"

header "Stage 1: benjamin.py runs benjaminc.benjamin on itself -> stage1.c"
timed "$PY" benjamin.py bootstrap/benjaminc.benjamin < bootstrap/benjaminc.benjamin > "$BUILD/stage1.c"
wc -c "$BUILD/stage1.c"
"$CC" -O2 -o "$BUILD/stage1" "$BUILD/stage1.c"
echo "built $BUILD/stage1"

header "Stage 2: the native stage1 compiles benjaminc.benjamin -> stage2.c"
timed "$BUILD/stage1" < bootstrap/benjaminc.benjamin > "$BUILD/stage2.c"

header "Fixed point: stage1.c and stage2.c must be identical"
cmp "$BUILD/stage1.c" "$BUILD/stage2.c" || fail "stage1.c and stage2.c differ"
echo "identical ($(wc -c < "$BUILD/stage2.c") bytes)"

header "Seed: bootstrap/benjaminc.c must equal stage1.c"
if [ "${UPDATE_SEED:-0}" = 1 ]; then
  cp "$BUILD/stage1.c" bootstrap/benjaminc.c
  echo "updated bootstrap/benjaminc.c"
fi
cmp bootstrap/benjaminc.c "$BUILD/stage1.c" \
  || fail "bootstrap/benjaminc.c is out of date (rerun with UPDATE_SEED=1)"
"$CC" -O2 -o "$BUILD/seed" bootstrap/benjaminc.c
"$BUILD/seed" < bootstrap/benjaminc.benjamin | cmp - "$BUILD/stage1.c" \
  || fail "the compiler built from the seed does not reproduce stage1.c"
echo "seed matches, and the compiler built from it reproduces stage1.c"

header "Examples: native compiler output vs benjamin.py"
# cat echoes one byte, so give it input. Other examples read nothing.
# mandelbrot takes minutes under benjamin.py, so it is compared with a saved
# output (bootstrap/expected/mandelbrot.out, made by benjamin.py).
for src in examples/*.benjamin; do
  name="$(basename "$src" .benjamin)"
  input="$BUILD/$name.in"
  if [ "$name" = cat ]; then printf 'xyz' > "$input"; else : > "$input"; fi
  "$BUILD/stage1" < "$src" > "$BUILD/$name.c"
  "$CC" -O2 -o "$BUILD/$name" "$BUILD/$name.c"
  "$BUILD/$name" < "$input" > "$BUILD/$name.native.out"
  if [ "$name" = mandelbrot ]; then
    cmp "$BUILD/$name.native.out" bootstrap/expected/mandelbrot.out \
      || fail "$name: native output differs from the saved benjamin.py output"
    how="saved benjamin.py output"
  else
    "$PY" benjamin.py "$src" < "$input" > "$BUILD/$name.ref.out"
    cmp "$BUILD/$name.native.out" "$BUILD/$name.ref.out" || fail "$name: native output differs from benjamin.py"
    how="benjamin.py"
  fi
  printf '  %-12s ok (same as %s, %s bytes)\n' "$name" "$how" "$(wc -c < "$BUILD/$name.native.out")"
done

header "All checks passed"
