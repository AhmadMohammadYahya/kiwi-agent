;;; =========================================================
;;; micro-lisp demo: Functional programming & lexical closures
;;; =========================================================

(print "----------------------------------------")
(print "  micro-lisp Functional Demonstrations  ")
(print "----------------------------------------")

;; 1. Basic Arithmetic & Definitions
(define pi 3.14159)
(define (circle-area r)
  (* pi (* r r)))

(print "Circle area (r=10):" (circle-area 10))

;; 2. Recursive Factorial
(define (factorial n)
  (if (<= n 1)
      1
      (* n (factorial (- n 1)))))

(print "Factorial of 5:" (factorial 5))
(print "Factorial of 10:" (factorial 10))

;; 3. Recursive Fibonacci
(define (fib n)
  (if (< n 2)
      n
      (+ (fib (- n 1)) (fib (- n 2)))))

(print "Fibonacci of 10:" (fib 10))

;; 4. Lexical Scoping & State Encapsulation (Closures)
;; Creates an independent counter with private state mutated by set!
(define (make-counter initial)
  (begin
    (define count initial)
    (lambda ()
      (begin
        (set! count (+ count 1))
        count))))

(define c1 (make-counter 0))
(define c2 (make-counter 100))

(print "c1 tick 1:" (c1))
(print "c1 tick 2:" (c1))
(print "c1 tick 3:" (c1))
(print "c2 tick 1:" (c2))
(print "c1 tick 4:" (c1))

;; 5. Higher-Order List Operations (map, filter)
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

(define numbers '(1 2 3 4 5 6 7 8 9 10))
(print "Original numbers:" numbers)

;; Double each number using map & lambda
(define doubled (map (lambda (x) (* x 2)) numbers))
(print "Doubled:" doubled)

;; Filter even numbers
(define (even? n)
  (= (modulo n 2) 0))

(define evens (filter even? numbers))
(print "Evens:" evens)

(print "----------------------------------------")
(print "Demonstration completed successfully!")
(print "----------------------------------------")
