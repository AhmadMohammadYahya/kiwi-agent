#!/usr/bin/env python3
"""
micro-lisp: A minimal Lisp (Scheme-subset) interpreter from scratch in Python.
Features:
- Lexer & Parser (S-expressions, quoted lists, strings, comments)
- Lexical scoping with first-class closures
- Core special forms: quote, if, cond, define, set!, lambda, begin
- Standard mathematical and list manipulation primitives
- Interactive REPL and file execution runner
"""

import sys
import math
import operator as op


class Symbol(str):
    """Distinguishes Lisp symbols from string literals."""
    pass


class Env(dict):
    """An environment: a dict of {'var': val} pairs, with an outer Env."""

    def __init__(self, params=(), args=(), outer=None):
        super().__init__()
        self.update(zip(params, args))
        self.outer = outer

    def find(self, var):
        """Find the innermost Env where var appears."""
        if var in self:
            return self
        if self.outer is not None:
            return self.outer.find(var)
        raise NameError(f"Unbound symbol: '{var}'")


class Procedure:
    """A user-defined Scheme procedure with lexical closure."""

    def __init__(self, params, body, env):
        self.params = params
        self.body = body  # list of expressions (implicit begin)
        self.env = env

    def __call__(self, *args):
        # Handle rest arguments if any (e.g. (lambda (x . rest) ...)) or standard fixed arguments
        if len(args) != len(self.params):
            raise TypeError(
                f"Procedure expected {len(self.params)} arguments, got {len(args)}"
            )
        call_env = Env(self.params, args, self.env)
        result = None
        for expr in self.body:
            result = eval_lisp(expr, call_env)
        return result

    def __repr__(self):
        return f"<procedure ({' '.join(map(str, self.params))})>"


def standard_env() -> Env:
    """Create a standard environment populated with built-in procedures."""
    env = Env()

    # Math & comparisons
    env.update({
        '+': lambda *args: sum(args[1:], args[0]) if args else 0,
        '-': lambda x, *args: -x if not args else x - sum(args),
        '*': lambda *args: math.prod(args),
        '/': lambda x, *args: x / math.prod(args) if args else 1 / x,
        'modulo': op.mod,
        'abs': abs,
        'round': round,
        'min': min,
        'max': max,
        '<': lambda *args: all(args[i] < args[i+1] for i in range(len(args)-1)),
        '>': lambda *args: all(args[i] > args[i+1] for i in range(len(args)-1)),
        '<=': lambda *args: all(args[i] <= args[i+1] for i in range(len(args)-1)),
        '>=': lambda *args: all(args[i] >= args[i+1] for i in range(len(args)-1)),
        '=': lambda *args: all(args[i] == args[i+1] for i in range(len(args)-1)),
        'equal?': op.is_,
        'eq?': op.is_,
        'not': op.not_,
    })

    # List & pair operations
    def cons(x, y):
        if isinstance(y, list):
            return [x] + y
        return [x, y]

    env.update({
        'cons': cons,
        'car': lambda x: x[0] if isinstance(x, list) and len(x) > 0 else (_ for _ in ()).throw(IndexError("car requires non-empty list")),
        'cdr': lambda x: x[1:] if isinstance(x, list) and len(x) > 0 else (_ for _ in ()).throw(IndexError("cdr requires non-empty list")),
        'list': lambda *args: list(args),
        'null?': lambda x: x == [] or x is None,
        'pair?': lambda x: isinstance(x, list) and len(x) > 0,
        'list?': lambda x: isinstance(x, list),
        'length': lambda x: len(x) if isinstance(x, list) else (_ for _ in ()).throw(TypeError("length requires list")),
        'append': lambda *args: [item for lst in args for item in (lst if isinstance(lst, list) else [lst])],
        'reverse': lambda x: list(reversed(x)),
    })

    # Booleans & Constants
    env.update({
        '#t': True,
        '#f': False,
        'nil': [],
    })

    # I/O primitives
    def display(x):
        if isinstance(x, str) and not isinstance(x, Symbol):
            sys.stdout.write(x)
        else:
            sys.stdout.write(to_string(x))
        return None

    def print_fn(*args):
        formatted = " ".join(to_string(a) if isinstance(a, Symbol) or not isinstance(a, str) else a for a in args)
        print(formatted)
        return None

    env.update({
        'display': display,
        'newline': lambda: sys.stdout.write('\n'),
        'print': print_fn,
    })

    return env


def tokenize(chars: str) -> list[str]:
    """Convert a string of characters into a list of tokens."""
    tokens = []
    i = 0
    n = len(chars)

    while i < n:
        c = chars[i]

        # Skip whitespace
        if c.isspace():
            i += 1
            continue

        # Skip comments: ; up to newline
        if c == ';':
            while i < n and chars[i] != '\n':
                i += 1
            continue

        # Parentheses & quote shorthand
        if c in '()':
            tokens.append(c)
            i += 1
            continue

        if c == "'":
            tokens.append("'")
            i += 1
            continue

        # String literals: "hello world"
        if c == '"':
            start = i
            i += 1
            escaped = False
            str_chars = []
            while i < n:
                curr = chars[i]
                if escaped:
                    if curr == 'n':
                        str_chars.append('\n')
                    elif curr == 't':
                        str_chars.append('\t')
                    else:
                        str_chars.append(curr)
                    escaped = False
                elif curr == '\\':
                    escaped = True
                elif curr == '"':
                    i += 1
                    break
                else:
                    str_chars.append(curr)
                i += 1
            tokens.append(f'"{ "".join(str_chars) }"')
            continue

        # Atom (symbol or number)
        start = i
        while i < n and not chars[i].isspace() and chars[i] not in '();"':
            i += 1
        tokens.append(chars[start:i])

    return tokens


def atom(token: str):
    """Numbers become ints or floats; strings become Python str; every other token is a Symbol."""
    if token.startswith('"') and token.endswith('"'):
        return token[1:-1]
    if token == '#t':
        return True
    if token == '#f':
        return False
    try:
        return int(token)
    except ValueError:
        try:
            return float(token)
        except ValueError:
            return Symbol(token)


def read_from_tokens(tokens: list[str]):
    """Read an S-expression from a sequence of tokens."""
    if len(tokens) == 0:
        raise SyntaxError("Unexpected EOF while reading")

    token = tokens.pop(0)

    if token == '(':
        lst = []
        while tokens and tokens[0] != ')':
            lst.append(read_from_tokens(tokens))
        if not tokens:
            raise SyntaxError("Unexpected EOF: missing closing ')'")
        tokens.pop(0)  # pop ')'
        return lst
    elif token == ')':
        raise SyntaxError("Unexpected ')'")
    elif token == "'":
        # 'expr -> (quote expr)
        return [Symbol('quote'), read_from_tokens(tokens)]
    else:
        return atom(token)


def parse(program: str):
    """Parse one or more S-expressions from a string."""
    tokens = tokenize(program)
    expressions = []
    while tokens:
        expressions.append(read_from_tokens(tokens))
    return expressions


def eval_lisp(x, env: Env):
    """Evaluate an expression in an environment."""
    # Variable reference
    if isinstance(x, Symbol):
        return env.find(x)[x]

    # Constant literals (int, float, str, bool)
    if not isinstance(x, list):
        return x

    # Empty list evaluates to empty list
    if len(x) == 0:
        return []

    # Special forms
    head = x[0]

    # (quote exp)
    if head == 'quote':
        (_, exp) = x
        return exp

    # (if test conseq [alt])
    if head == 'if':
        if len(x) == 4:
            (_, test, conseq, alt) = x
        elif len(x) == 3:
            (_, test, conseq) = x
            alt = None
        else:
            raise SyntaxError("Malformed if statement")
        test_val = eval_lisp(test, env)
        # In Scheme, only #f is false
        if test_val is not False and test_val is not None:
            return eval_lisp(conseq, env)
        elif alt is not None:
            return eval_lisp(alt, env)
        return None

    # (cond (test1 exp1...) (test2 exp2...) (else expN...))
    if head == 'cond':
        for clause in x[1:]:
            if not isinstance(clause, list) or len(clause) < 2:
                raise SyntaxError(f"Malformed cond clause: {clause}")
            test = clause[0]
            if test == 'else' or eval_lisp(test, env) is not False:
                res = None
                for expr in clause[1:]:
                    res = eval_lisp(expr, env)
                return res
        return None

    # (define var exp) or (define (name args...) body...)
    if head == 'define':
        if isinstance(x[1], list):
            # Function shorthand: (define (fn-name . params) body...)
            fn_name = x[1][0]
            params = x[1][1:]
            body = x[2:]
            proc = Procedure(params, body, env)
            env[fn_name] = proc
            return proc
        else:
            var = x[1]
            exp = x[2]
            val = eval_lisp(exp, env)
            env[var] = val
            return val

    # (set! var exp)
    if head == 'set!':
        var = x[1]
        exp = x[2]
        val = eval_lisp(exp, env)
        env.find(var)[var] = val
        return val

    # (lambda (params...) body...)
    if head == 'lambda':
        params = x[1]
        body = x[2:]
        return Procedure(params, body, env)

    # (begin exp1 exp2 ...)
    if head == 'begin':
        result = None
        for exp in x[1:]:
            result = eval_lisp(exp, env)
        return result

    # Procedure call: (proc arg1 arg2 ...)
    proc = eval_lisp(x[0], env)
    args = [eval_lisp(arg, env) for arg in x[1:]]
    if callable(proc):
        return proc(*args)
    raise TypeError(f"'{to_string(x[0])}' is not a callable procedure")


def to_string(exp) -> str:
    """Convert a Python object back into a Lisp-readable string representation."""
    if exp is True:
        return "#t"
    if exp is False:
        return "#f"
    if exp is None:
        return "nil"
    if isinstance(exp, Symbol):
        return str(exp)
    if isinstance(exp, str):
        return f'"{exp}"'
    if isinstance(exp, list):
        return "(" + " ".join(to_string(x) for x in exp) + ")"
    return str(exp)


def eval_source(source: str, env: Env | None = None):
    """Parse and evaluate all expressions in a string source."""
    if env is None:
        env = standard_env()
    expressions = parse(source)
    last_res = None
    for expr in expressions:
        last_res = eval_lisp(expr, env)
    return last_res


def repl(prompt: str = "lisp> "):
    """Interactive Read-Eval-Print Loop with multiline balancing."""
    print("micro-lisp v1.0 — Type (exit) or Ctrl-D to quit.")
    env = standard_env()

    while True:
        try:
            line = input(prompt)
        except (EOFError, KeyboardInterrupt):
            print("\nExiting micro-lisp.")
            break

        # Check for quit/exit command
        if line.strip() in ("(exit)", "(quit)", "exit", "quit"):
            break

        buffer = line
        open_parens = buffer.count('(') - buffer.count(')')

        # Continue reading lines until parentheses balance
        while open_parens > 0:
            try:
                continuation = input("...   ")
                buffer += "\n" + continuation
                open_parens = buffer.count('(') - buffer.count(')')
            except (EOFError, KeyboardInterrupt):
                buffer = ""
                break

        if not buffer.strip():
            continue

        try:
            expressions = parse(buffer)
            for expr in expressions:
                val = eval_lisp(expr, env)
                if val is not None:
                    print(to_string(val))
        except Exception as e:
            print(f"Error: {e}")


def main():
    """Main CLI entrypoint."""
    if len(sys.argv) > 1:
        filepath = sys.argv[1]
        try:
            with open(filepath, 'r') as f:
                code = f.read()
            env = standard_env()
            eval_source(code, env)
        except Exception as e:
            print(f"Error executing {filepath}: {e}", file=sys.stderr)
            sys.exit(1)
    else:
        repl()


if __name__ == '__main__':
    main()
