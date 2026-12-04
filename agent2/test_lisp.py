#!/usr/bin/env python3
"""
Unit tests for micro-lisp.
"""

import unittest
from lisp import (
    Symbol,
    Env,
    standard_env,
    tokenize,
    parse,
    eval_lisp,
    eval_source,
    to_string,
)


class TestTokenizerAndParser(unittest.TestCase):
    def test_tokenize_primitives(self):
        tokens = tokenize("(+ 1 23 (* 4 5))")
        self.assertEqual(tokens, ["(", "+", "1", "23", "(", "*", "4", "5", ")", ")"])

    def test_tokenize_string_and_comments(self):
        code = """
        ; line comment
        (display "hello world") ; inline comment
        """
        tokens = tokenize(code)
        self.assertEqual(tokens, ["(", "display", '"hello world"', ")"])

    def test_quote_syntactic_sugar(self):
        parsed = parse("'foo")
        self.assertEqual(parsed, [[Symbol("quote"), Symbol("foo")]])

        parsed_list = parse("'(1 2 3)")
        self.assertEqual(parsed_list, [[Symbol("quote"), [1, 2, 3]]])

    def test_syntax_errors(self):
        with self.assertRaises(SyntaxError):
            parse("(+ 1 2")
        with self.assertRaises(SyntaxError):
            parse(")")


class TestEvaluatorCore(unittest.TestCase):
    def setUp(self):
        self.env = standard_env()

    def test_arithmetic(self):
        self.assertEqual(eval_source("(+ 1 2 3 4)", self.env), 10)
        self.assertEqual(eval_source("(- 10 3 2)", self.env), 5)
        self.assertEqual(eval_source("(* 2 3 4)", self.env), 24)
        self.assertEqual(eval_source("(/ 20 2 2)", self.env), 5.0)
        self.assertEqual(eval_source("(modulo 10 3)", self.env), 1)

    def test_booleans_and_comparisons(self):
        self.assertTrue(eval_source("(< 1 2 3 4)", self.env))
        self.assertFalse(eval_source("(< 1 3 2 4)", self.env))
        self.assertTrue(eval_source("(= 5 5 5)", self.env))
        self.assertFalse(eval_source("(= 5 4 5)", self.env))
        self.assertTrue(eval_source("(not #f)", self.env))
        self.assertFalse(eval_source("(not #t)", self.env))

    def test_if_and_cond(self):
        self.assertEqual(eval_source('(if (> 10 5) "yes" "no")', self.env), "yes")
        self.assertEqual(eval_source('(if (< 10 5) "yes" "no")', self.env), "no")

        cond_code = """
        (cond
          ((= 1 2) "first")
          ((= 2 2) "second")
          (else "third"))
        """
        self.assertEqual(eval_source(cond_code, self.env), "second")

    def test_define_and_set(self):
        eval_source("(define x 42)", self.env)
        self.assertEqual(eval_source("x", self.env), 42)

        eval_source("(set! x 100)", self.env)
        self.assertEqual(eval_source("x", self.env), 100)

    def test_function_definition_and_closures(self):
        # Shorthand definition
        eval_source("(define (square n) (* n n))", self.env)
        self.assertEqual(eval_source("(square 6)", self.env), 36)

        # Lexical closure state retention
        code = """
        (define (make-adder amount)
          (lambda (x) (+ x amount)))
        (define add5 (make-adder 5))
        (define add10 (make-adder 10))
        """
        eval_source(code, self.env)
        self.assertEqual(eval_source("(add5 20)", self.env), 25)
        self.assertEqual(eval_source("(add10 20)", self.env), 30)

    def test_closure_mutation(self):
        code = """
        (define (make-box val)
          (lambda (cmd . arg)
            (cond
              ((= cmd 1) val)                ; 1: get
              (else (set! val 999)))))        ; else: mutate
        """
        # Testing simple closure state with set!
        code = """
        (define (make-counter)
          (define n 0)
          (lambda ()
            (set! n (+ n 1))
            n))
        (define c (make-counter))
        """
        eval_source(code, self.env)
        self.assertEqual(eval_source("(c)", self.env), 1)
        self.assertEqual(eval_source("(c)", self.env), 2)
        self.assertEqual(eval_source("(c)", self.env), 3)

    def test_recursive_algorithms(self):
        fact_code = """
        (define (factorial n)
          (if (<= n 1)
              1
              (* n (factorial (- n 1)))))
        """
        eval_source(fact_code, self.env)
        self.assertEqual(eval_source("(factorial 5)", self.env), 120)
        self.assertEqual(eval_source("(factorial 6)", self.env), 720)

        fib_code = """
        (define (fib n)
          (if (< n 2)
              n
              (+ (fib (- n 1)) (fib (- n 2)))))
        """
        eval_source(fib_code, self.env)
        self.assertEqual(eval_source("(fib 7)", self.env), 13)

    def test_list_primitives(self):
        self.assertEqual(eval_source("(cons 1 '(2 3))", self.env), [1, 2, 3])
        self.assertEqual(eval_source("(car '(10 20 30))", self.env), 10)
        self.assertEqual(eval_source("(cdr '(10 20 30))", self.env), [20, 30])
        self.assertEqual(eval_source("(length '(1 2 3 4))", self.env), 4)
        self.assertEqual(eval_source("(append '(1 2) '(3 4))", self.env), [1, 2, 3, 4])
        self.assertEqual(eval_source("(reverse '(1 2 3))", self.env), [3, 2, 1])
        self.assertTrue(eval_source("(null? '())", self.env))
        self.assertFalse(eval_source("(null? '(1))", self.env))

    def test_unbound_variable_raises(self):
        with self.assertRaises(NameError):
            eval_source("non_existent_var", self.env)

    def test_calling_non_function_raises(self):
        with self.assertRaises(TypeError):
            eval_source("(42 1 2)", self.env)


class TestFormatting(unittest.TestCase):
    def test_to_string(self):
        self.assertEqual(to_string(True), "#t")
        self.assertEqual(to_string(False), "#f")
        self.assertEqual(to_string(None), "nil")
        self.assertEqual(to_string(42), "42")
        self.assertEqual(to_string("hello"), '"hello"')
        self.assertEqual(to_string(Symbol("foo")), "foo")
        self.assertEqual(to_string([1, 2, [3, 4]]), "(1 2 (3 4))")


if __name__ == "__main__":
    unittest.main()
