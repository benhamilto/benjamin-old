# Benjamin

Benjamin is a Brainfuck-like esoteric programming language in which every
command is the word **benjamin**. The word has eight letters and Brainfuck has
eight commands, so each command is "benjamin" with exactly one capital letter.
Which letter is capitalized decides what the command does.

| Command    | Meaning                                                       | Brainfuck |
| ---------- | ------------------------------------------------------------- | :-------: |
| `Benjamin` | Begin loop: if the current cell is 0, jump past the matching `bEnjamin` | `[` |
| `bEnjamin` | End loop: if the current cell is not 0, jump back to the matching `Benjamin` | `]` |
| `beNjamin` | Move the pointer one cell right                               |    `>`    |
| `benJamin` | Move the pointer one cell left                                |    `<`    |
| `benjAmin` | Add 1 to the current cell                                     |    `+`    |
| `benjaMin` | Subtract 1 from the current cell                              |    `-`    |
| `benjamIn` | Output the current cell as a byte                             |    `.`    |
| `benjamiN` | Read a byte into the current cell (0 at end of input)         |    `,`    |

So a Benjamin program is the word "benjamin" over and over. This prints `A`
(65 `benjAmin`s, then `benjamIn`):

```
benjAmin benjAmin benjAmin benjAmin ... benjAmin benjamIn
```

Other rules:

- A "benjamin" with no capital letters, or more than one, is an error. This
  catches typos instead of silently doing nothing.
- `#` starts a comment that runs to the end of the line.
- Any other character is ignored. Commands can be separated by spaces,
  newlines or nothing at all: `benjAminbenjamIn` is two commands.
- The tape has 30,000 cells. Each cell is a byte that wraps around, so 255 + 1 is 0.
  Moving off either end of the tape is an error.

## Running it

You need Python 3.8 or later. There are no other dependencies.

```sh
python3 benjamin.py examples/hello.benjamin     # run a file
python3 benjamin.py -e 'benjAmin benjamIn'      # run code from the command line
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

`digits.benjamin` starts like this:

```
benjAmin benjAmin benjAmin benjAmin             # cell 0 = 8
benjAmin benjAmin benjAmin benjAmin
Benjamin                                        # repeat 8 times:
  beNjamin                                      #   go to cell 1
  benjAmin benjAmin benjAmin                    #   add 6
  benjAmin benjAmin benjAmin
  benJamin benjaMin                             #   back to cell 0, count down
bEnjamin                                        # cell 1 is now 48, the character '0'
...
```

## Tools

- `tools/bf2benjamin.py FILE.bf` translates a Brainfuck program into Benjamin.
  Each Brainfuck command becomes one word, and Brainfuck's free-text comments move behind `#`.
  Any Brainfuck program can become a Benjamin program this way.
- `tools/text2benjamin.py "some text"` generates a program that prints the text.

## Tests

```sh
python3 -m unittest discover tests
```

## How the interpreter works

`benjamin.py` runs in two steps:

1. **Compile.** It finds every "benjamin" (in any case), maps the position of
   its capital to a command, and pairs each `Benjamin` with its `bEnjamin`.
   Bad capitalization and unmatched loops are reported with line and column.
   It also folds runs such as four `benjAmin`s into one "add 4" step, and turns
   `Benjamin benjaMin bEnjamin` into "set to zero".
2. **Run.** A loop walks the compiled steps over a 30,000-byte tape.
