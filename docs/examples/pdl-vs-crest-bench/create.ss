;; Times the creation of the patterns of the library (passes create) inside one process: loading the library, then creating the
;; pattern set (one callable and one registration for each pattern). The start of the interpreter is not in it.
;; Prints create_ms=<CPU milliseconds>. Needs CREST_PATH to contain the benchmark's crest directory and the scheme directory.
(import (chezscheme) (mlir IR DialectRegistry) (mlir IR MLIRContext) (crest support with))

(define (cpu-ms)
  (let ([t (current-time 'time-process)])
    (+ (* 1000.0 (time-second t)) (/ (time-nanosecond t) 1e6))))

(define start (cpu-ms))
(eval '(import (passes create)))
(define create (eval 'create-patterns))
(with* ((with-DialectRegistry registry ())
        (with-MLIRContext ctx (registry)))
  (with-current-MLIRContext ctx
    (create ctx)
    (display "create_ms=")
    (display (- (cpu-ms) start))
    (newline)))
