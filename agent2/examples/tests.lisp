;;; Minimal Lisp Test Suite
(define pass-count 0)
(define fail-count 0)

(define (assert-equal name actual expected)
  (if (= actual expected)
      (begin
        (set! pass-count (+ pass-count 1))
        (print "[PASS]" name))
      (begin
        (set! fail-count (+ fail-count 1))
        (print "[FAIL]" name "- expected:" expected "got:" actual))))

(print "Running micro-lisp test suite...")

;; 1. Arithmetic
(assert-equal "addition" (+ 1 2 3 4) 10)
(assert-equal "subtraction" (- 20 5 3) 12)
(assert-equal "multiplication" (* 2 3 4 5) 120)
(assert-equal "division" (/ 100 2 2) 25)
(assert-equal "modulo" (modulo 17 5) 2)

;; 2. Comparisons
(assert-equal "comparison <" (< 1 2) #t)
(assert-equal "comparison >" (> 5 10) #f)
(assert-equal "comparison <=" (<= 5 5) #t)
(assert-equal "comparison >=" (>= 4 5) #f)
(assert-equal "comparison =" (= 42 42) #t)

;; 3. Conditionals
(assert-equal "if true" (if (< 1 2) 100 200) 100)
(assert-equal "if false" (if (> 1 2) 100 200) 200)
(assert-equal "cond branch"
  (cond
    ((= 1 2) 'first)
    ((= 2 3) 'second)
    ((= 3 3) 300)
    (else 'default))
  300)

;; 4. Closures and State
(define (make-adder x)
  (lambda (y) (+ x y)))
(define add10 (make-adder 10))
(assert-equal "closure" (add10 25) 35)

;; 5. Recursion
(define (factorial n)
  (if (<= n 1)
      1
      (* n (factorial (- n 1)))))
(assert-equal "recursion factorial" (factorial 6) 720)

;; 6. List operations
(define lst (list 10 20 30))
(assert-equal "car" (car lst) 10)
(assert-equal "cdr car" (car (cdr lst)) 20)
(assert-equal "length" (length lst) 3)
(assert-equal "null? empty" (null? '()) #t)
(assert-equal "null? non-empty" (null? lst) #f)

;; Summary
(print "----------------------------------------")
(print "Tests Completed!")
(print "Passed:" pass-count)
(print "Failed:" fail-count)
(print "----------------------------------------")
