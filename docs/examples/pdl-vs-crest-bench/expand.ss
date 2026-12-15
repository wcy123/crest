;; usage: scheme-mlir expand.ss <library.sls>
;; Times the macro expansion of a pattern library alone, and expansion plus compilation plus definition (eval), in CPU milliseconds,
;; after one untimed expansion.
;; The libraries that it imports are loaded first, so they are not in the times.
(import (chezscheme))

(define (cpu-ms)
  (let ([t (current-time 'time-process)])
    (+ (* 1000.0 (time-second t)) (/ (time-nanosecond t) 1e6))))

(define form (call-with-input-file (car (command-line-arguments)) read))
(eval '(import (crest)))
(eval '(import (mlir IR Value) (mlir IR BuiltinAttributes) (mlir IR PatternMatch)))
(expand form)   ; a first expansion, not timed: it loads and initialises what the macros use
(define a (cpu-ms))
(expand form)
(define b (cpu-ms))
(eval form)
(define c (cpu-ms))
(printf "expand_ms=~a eval_ms=~a\n" (round (- b a)) (round (- c b)))
