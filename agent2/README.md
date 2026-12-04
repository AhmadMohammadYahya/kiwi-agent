# micro-lisp: Minimal Lisp from Scratch

`micro-lisp` is a complete, minimal Lisp / Scheme-subset interpreter built from scratch.

Because the sandboxed execution environment contains the standard POSIX BusyBox toolset, `micro-lisp` is implemented in pure, portable **AWK** (`lisp.awk`) with a runner script (`run.sh`) and reference implementation (`lisp.py`).

---

## Features

- **Lexer & Parser**: Recursive descent S-expression parser supporting nested lists, numbers (integers & floats), strings (`"hello"`), symbols, quote abbreviations (`'expr` -> `(quote expr)`), and inline comments (`; ...`).
- **Data Model**: Cons-cell AST with tagged nodes:
  - Numbers, Strings, Symbols, Pairs (Cons cells), Nil (`()`), Primitives, Closures.
- **Environment**: Lexically scoped chained environments supporting variable lookup, binding (`define`), and mutation (`set!`).
- **First-Class Functions**: `lambda` closures capturing their lexical definition environment.
- **Special Forms**:
  - `(quote <expr>)` or `'<expr>`
  - `(if <test> <conseq> [alt])`
  - `(cond (<test> <expr>...) ... (else <expr>...))`
  - `(define <var> <expr>)` and `(define (<name> . <params>) . <body>)`
  - `(set! <var> <expr>)`
  - `(lambda (<params>) . <body>)`
  - `(begin <expr1> <expr2> ...)`
- **Standard Primitives**:
  - Math: `+`, `-`, `*`, `/`, `modulo`
  - Logic & Comparison: `<`, `>`, `<=`, `>=`, `=`, `not`
  - List operations: `cons`, `car`, `cdr`, `null?`, `pair?`, `list`, `length`
  - I/O: `print`, `display`, `newline`

---

## Running micro-lisp

### Run Test Suite
```sh
./run.sh examples/tests.lisp
```

### Run Functional Demo
```sh
./run.sh examples/demo.lisp
```

### Run an Inline Expression
```sh
echo '(define (sq x) (* x x)) (print "sq(7) =" (sq 7))' | ./run.sh
```

### Interactive REPL
```sh
./run.sh
```

---

## Example Program

```lisp
;; Higher-order functions
(define (map fn lst)
  (if (null? lst)
      '()
      (cons (fn (car lst))
            (map fn (cdr lst)))))

(define (filter pred lst)
  (cond
    ((null? lst) '())
    ((pred (car lst)) (cons (car lst) (filter pred (cdr lst))))
    (else (filter pred (cdr lst)))))

(define (even? n)
  (= (modulo n 2) 0))

(define numbers '(1 2 3 4 5 6 7 8 9 10))

(print "Doubled:" (map (lambda (x) (* x 2)) numbers))
(print "Evens:"   (filter even? numbers))
```
