;; Run by a scheme-mlir whose boot image holds the library (passes create) (see embedded.py).
;; Prints create_ms=<CPU milliseconds of creating the pattern set>; the library is already loaded, so nothing is read or expanded.
(import (chezscheme))
(eval '(import (passes create)))
(display "create_ms=")
(display ((eval 'create-patterns-ms)))
(newline)
