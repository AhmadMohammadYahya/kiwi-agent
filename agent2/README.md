# micro-lisp: Minimal Lisp from Scratch

`micro-lisp` is a complete, minimal Lisp / Scheme-subset interpreter built from scratch.

Because the sandboxed execution environment contains the standard POSIX BusyBox toolset, `micro-lisp` is implemented in pure, portable **AWK** (`lisp.awk`) with a runner script (`run.sh`), a comprehensive test suite (`examples/tests.lisp`), and a Python reference implementation (`lisp.py`).

---

## Architecture Overview

`micro-lisp` follows classic Scheme/Lisp architecture:

1. **Lexical Analysis (Tokenizer)**:
   - Scans input streams into distinct tokens: parentheses `(`, `)`, quote `'`, string literals (`"..."`), numbers (integers & floats), and symbols.
   - Strips whitespace and comments (`; ...`).
   - Handles multi-line statements interactively by tracking paren nesting depth.

2. **Parsing (S-Expression Reader)**:
   - Recursive descent parser converting token sequences into tagged Cons-Cell nodes.
   - Automatically desugars quote syntax `'expr` into `(quote expr)`.

3. **Memory Model (Cons Cells & Tagged Nodes)**:
   - Nodes represent tagged values:
     - `TYPE_NUM`: numeric values (64-bit float / integer)
     - `TYPE_SYM`: symbol identifiers
     - `TYPE_STR`: string literals
     - `TYPE_PAIR`: cons cell with `car` and `cdr` pointers
     - `TYPE_NIL`: the empty list `()`
     - `TYPE_PRIM`: built-in host primitive functions
     - `TYPE_CLOSURE`: user-defined lexical closures with parameter lists, bodies, and captured environment frames

4. **Environment Frame Model**:
   - Chained environment tables implementing lexical scope.
   - `lookup(sym)`: walks the ancestor chain from the local frame to `GLOBAL_ENV`.
   - `define(sym, val)`: binds or updates variable in the current frame.
   - `set!(sym, val)`: searches the frame chain and mutates the innermost frame defining `sym`.

5. **Evaluator (`eval` & `apply`)**:
   - Self-evaluating forms (numbers, strings).
   - Symbol evaluation via lexical environment lookup.
   - Special forms:
     - `quote`: returns the unevaluated datum.
     - `if`: conditional evaluation `(if test conseq [alt])`.
     - `cond`: multi-way branch with `else` support.
     - `define`: variable binding or function definition shorthand `(define (f x) ...)`.
     - `set!`: lexical variable mutation.
     - `lambda`: creates a closure capturing the current lexical environment frame.
     - `begin`: sequential multi-expression execution.
   - Function application:
     - Evaluates the procedure and all argument expressions.
     - Primitives execute directly in the AWK runtime.
     - Closures allocate a new local environment frame parented to the closure's captured environment.

---

## Features & Supported Primitives

- **Arithmetic**: `+`, `-`, `*`, `/`, `modulo` (with zero-division safety)
- **Comparisons**: `<`, `>`, `<=`, `>=`, `=`
- **Logic**: `not`, `#t`, `#f`
- **List Primitives**: `cons`, `car`, `cdr`, `null?`, `pair?`, `list`, `length`
- **I/O & Side Effects**: `print`, `display`, `newline`
- **First-Class Closures**: Functions as arguments, return values, and stateful counters.

---

## Usage

### 1. Interactive REPL
```sh
./run.sh
```
```
===============================================
   micro-lisp Interactive REPL (AWK edition)
   Type (exit) or quit to exit.
===============================================
micro-lisp> (+ 2 (* 3 4))
=> 14
micro-lisp> (define (factorial n)
...           (if (<= n 1)
...               1
...               (* n (factorial (- n 1)))))
=> <procedure>
micro-lisp> (factorial 6)
=> 720
micro-lisp> quit
Bye!
```

### 2. Run Test Suite
```sh
./run.sh -t
# or:
./run.sh examples/tests.lisp
```

### 3. Run Functional Demonstrations
```sh
./run.sh -d
# or:
./run.sh examples/demo.lisp
```

### 4. Evaluate Any Lisp File or Pipe
```sh
./run.sh my_program.lisp

# Or piped input:
echo '(define (sq x) (* x x)) (print "sq(7) =" (sq 7))' | ./run.sh
```

---

## Example Program: Higher-Order Functions

```lisp
;; Map implementation
(define (map fn lst)
  (if (null? lst)
      '()
      (cons (fn (car lst))
            (map fn (cdr lst)))))

;; Filter implementation
(define (filter pred lst)
  (cond
    ((null? lst) '() )
    ((pred (car lst)) (cons (car lst) (filter pred (cdr lst))))
    (else (filter pred (cdr lst)))))

(define (even? n)
  (= (modulo n 2) 0))

(define numbers '(1 2 3 4 5 6 7 8 9 10))

(print "Original:" numbers)
(print "Doubled:"  (map (lambda (x) (* x 2)) numbers))
(print "Evens:"    (filter even? numbers))
```
