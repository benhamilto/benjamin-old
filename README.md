# Benjamin

Benjamin is a Brainfuck-like esoteric programming language. Its eight
commands are the eight letters of its name. The name has two `n`s, so case
tells them apart: lowercase `n` moves right and uppercase `N` moves left.

| Command | Mnemonic      | Meaning                                                   | Brainfuck |
| :-----: | ------------- | --------------------------------------------------------- | :-------: |
|   `B`   | **B**egin     | If the current cell is 0, jump past the matching `e`      |    `[`    |
|   `e`   | **e**nd       | If the current cell is not 0, jump back to the matching `B` |  `]`    |
|   `n`   | **n**ext      | Move the pointer one cell right                           |    `>`    |
|   `N`   | (capital = back) | Move the pointer one cell left                         |    `<`    |
|   `a`   | **a**dd       | Add 1 to the current cell                                 |    `+`    |
|   `m`   | **m**inus     | Subtract 1 from the current cell                          |    `-`    |
|   `j`   | **j**ot       | Output the current cell as a byte                         |    `.`    |
|   `i`   | **i**nput     | Read a byte into the current cell (0 at end of input)     |    `,`    |

Other rules:

- Commands are case-sensitive. `A`, `E`, `M` and so on are not commands.
- `#` starts a comment that runs to the end of the line. Comments are needed
  because ordinary English is full of `a`, `e`, `i`, `m` and `n`.
- Any other character is ignored.
- The tape has 30,000 cells. Each cell is a byte that wraps around, so 255 + 1 is 0.
  Moving off either end of the tape is an error.

The word `Benjamin` is itself a valid program: an empty loop, then
"move right, print, add, subtract, read, move right".

## Running it

You need Python 3.8 or later. There are no other dependencies.

```sh
python3 benjamin.py examples/hello.benjamin     # run a file
python3 benjamin.py -e 'aaaaaaaaBnaaaaaaNmenj'  # run code from the command line (prints 0)
echo hi | python3 benjamin.py examples/cat.benjamin
python3 benjamin.py                             # start the REPL (:tape, :reset, :help, :quit)
```

## Examples

| File | What it does |
| ---- | ------------ |
| `examples/digits.benjamin` | Prints `0123456789`. Written by hand with comments, so it's the best one to read first. |
| `examples/name.benjamin` | Prints `Benjamin`. |
| `examples/hello.benjamin` | Prints `Hello World!`. |
| `examples/cat.benjamin` | Echoes one byte of input. |
| `examples/fibonacci.benjamin` | Prints the Fibonacci numbers below 100. |
| `examples/sierpinski.benjamin` | Draws a Sierpinski triangle in ASCII. |
| `examples/mandelbrot.benjamin` | Draws the Mandelbrot set. It takes about 4 minutes in this interpreter. |

Here is `digits.benjamin`:

```
aaaaaaaa              # cell 0 = 8
B                     # repeat 8 times:
  n aaaaaa            #   cell 1 += 6
  N m                 #   cell 0 -= 1
e                     # cell 1 is now 48, the character '0'

n n aaaaaaaaaa        # cell 2 = 10, the loop counter
B                     # repeat 10 times:
  N j a               #   print cell 1, then move on to the next digit
  n m                 #   count down
e

aaaaaaaaaa j          # cell 2 = 10 again, which is a newline: print it
```

## Tools

- `tools/bf2benjamin.py FILE.bf` translates a Brainfuck program into Benjamin.
  It keeps the layout and moves Brainfuck's free-text comments behind `#`.
  Any Brainfuck program can become a Benjamin program this way.
- `tools/text2benjamin.py "some text"` generates a program that prints the text.

## Tests

```sh
python3 -m unittest discover tests
```

## How the interpreter works

`benjamin.py` runs in two steps:

1. **Compile.** It strips comments and pairs each `B` with its `e`, reporting
   unmatched ones with line and column. It also folds runs such as `aaaa` into
   one "add 4" step and turns the idiom `Bme` into "set to zero".
2. **Run.** A loop walks the compiled steps over a 30,000-byte tape.
