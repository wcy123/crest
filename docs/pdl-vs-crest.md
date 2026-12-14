<!--
Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
Licensed under the MIT License.
-->
# PDL and CREST for dialect conversion

**Date:** 2026-12-01
**Document Type:** Tech Note
**Status:** Draft
**Related:** [architecture.md](architecture.md), [manual.md](manual.md), [README.md](../README.md)

## Contents

- [Overview](#overview)
- [Analysis](#analysis)
  - [1. Mechanism](#1-mechanism)
  - [2. Syntax](#2-syntax)
  - [3. Semantics](#3-semantics)
  - [4. Features](#4-features)
  - [5. Extensibility and flexibility](#5-extensibility-and-flexibility)
  - [6. Static checks](#6-static-checks)
  - [7. Usability](#7-usability)
  - [8. Performance with many patterns (measured)](#8-performance-with-many-patterns-measured)
  - [9. Dependencies and fit with MLIR](#9-dependencies-and-fit-with-mlir)
- [Conclusion](#conclusion)
- [Related Documents](#related-documents)

## Overview

[PDL](https://mlir.llvm.org/docs/Dialects/PDLOps/), written in its front end [PDLL](https://mlir.llvm.org/docs/PDLL/), and CREST can
both write the patterns of a [dialect conversion](https://mlir.llvm.org/docs/DialectConversion/). This note compares them on technical
dimensions: mechanism, syntax, semantics, features, extensibility, static checks, usability, performance with many patterns and dependencies.

Method:

- Sources of LLVM `llvmorg-22.1.0` and `llvmorg-23.1.5`, and the history of PDL conversion support.
- The Toy tutorial Ch5, built against an LLVM 23 install, with `toy.print` and `toy.return` lowered by PDLL instead of C++. For 18
  test programs, with and without `-opt`, the output equals the C++ version.
- Small PDLL files compiled with `mlir-pdll` of that install, and the same mistakes made in CREST and run with `scheme-mlir`.
  Every output block below was produced by running the program.
- A [benchmark](examples/pdl-vs-crest-bench/README.md) for many patterns, on a boot-mode CREST build; it reproduces the tables of [section 8](#8-performance-with-many-patterns-measured) with one command.

## Analysis

### 1. Mechanism

#### 1.1 The example: `toy.print` in Toy Ch5

Ch5 does not lower `toy.print`, but its operand changes from a tensor to a `memref`, so the op must be made again with the converted
operand. The conversion target marks `toy.print` legal only when its operand is not a tensor.

```pdll
// PDLL
Pattern PrintOpLowering => replace op<toy.print>(input: Value)
                           with op<toy.print>(convertValue(input));
```

**The pass builds its pattern set once**
```cpp
// C++
RewritePatternSet patternList(context);
patternList.add<AddOpLowering, ConstantOpLowering, FuncOpLowering,
                MulOpLowering, TransposeOpLowering>(context);
registerConversionPDLFunctions(patternList);
populateGeneratedPDLLPatterns(patternList, PDLConversionConfig(/*converter=*/nullptr));
patterns = std::move(patternList);          // a FrozenRewritePatternSet
```

```scheme
;; CREST (Scheme)
(define-conversion-pattern (%%print-lower! op operands-ref rw tc)
  :if-match
    toy.print (%in)
  :rewrite op :with
    toy.print (%in))
```

The CREST pattern registers nothing by name and needs no change to the pass. The PDL pattern needs `registerConversionPDLFunctions` and
`PDLConversionConfig` in the pass (section 1.3).

#### 1.2 From source to a running pattern

| Phase | PDL | CREST |
|---|---|---|
| Build | `mlir-pdll` writes the pattern as PDL IR text in a C++ string, and the C++ build compiles it into the program | in [development mode](manual.md#development-mode-default) nothing: the `.sls` file is not built |
| Program start | the program parses the text, converts it to PDL interpreter IR and builds the bytecode | Chez Scheme loads the library; each `define-conversion-pattern` becomes one native `ConversionPattern` |
| Each op | the bytecode interpreter matches the op, then rewrites it | the patterns of the op's name run their Scheme guards and rewrite |

#### 1.3 What PDL needs to run in a conversion

A PDL pattern is not a `ConversionPattern`: its class derives from the bare `Pattern`, and the pattern applicator runs it through the
bytecode. `ConversionPattern::matchAndRewrite`, which sets `currentTypeConverter` and remaps the operands, is never called, so MLIR
added two things:

- `PDLConversionConfig`. Its hooks set and clear `currentTypeConverter` through the rewriter's implementation object, which is
  defined only in the dialect conversion source.
- `convertValue(s)` and `convertType(s)`, which the pattern calls itself. They use the public
  `ConversionPatternRewriter::getRemappedValue(s)`, and `convertType` reads `currentTypeConverter`.

Consequences:

- A PDL pattern has no `getTypeConverter()` and no `OpAdaptor`. Without `convertValue` it sees the original operands.
- `convertValue` casts the rewriter to `ConversionPatternRewriter`, which is right only because the conversion driver runs it.
- `getRemappedValues` asserts on a 1:N conversion.

#### 1.4 What CREST needs

`SchemeConversionPattern` is a `mlir::ConversionPattern`, so MLIR sets `currentTypeConverter` and converts the operands as for any
native pattern. The Scheme procedure receives `op`, the converted operands, a handle of the rewriter and a handle of the type
converter ([manual: dialect conversion pass](manual.md#dialect-conversion-pass)). CREST uses public MLIR API only. It depends on the
shape of the public `ConversionPattern`: the binding overrides the `ArrayRef<Value>` form, and MLIR also has a 1:N form,
`ArrayRef<ValueRange>`.

### 2. Syntax

The same ops in the generic form, in PDLL and in CREST.

```mlir
// MLIR generic form
%c = "arith.constant"() <{value = 42 : index}> : () -> index
%r = "arith.cmpi"(%a, %b) <{predicate = 2 : i64}> : (i32, i32) -> i1
"scf.for"(%lb, %ub, %st) ({
^bb0(%iv: index):
  "scf.yield"() : () -> ()
}) : (index, index, index) -> ()
```

```pdll
// PDLL
op<arith.constant> {value = attr<"42 : index">} -> (type<"index">)
op<arith.cmpi>(a, b) {predicate = attr<"2 : i64">} -> (type<"i1">)
// scf.for: no spelling, PDLL has no syntax for a region (section 4.2)
```

**The PDL IR that `mlir-pdll` writes for `arith.cmpi`**
```mlir
// PDL IR (pdl dialect, MLIR textual form)
%4 = attribute = 2 : i64
%5 = type : i1
%6 = operation "arith.cmpi"(%0, %1 : !pdl.value, !pdl.value) {"predicate" = %4} -> (%5 : !pdl.type)
```

The `scf.for` in the CREST block is shortened from the Ch6 lowering of `toy.print`.

```scheme
;; CREST op-forms (the body of a begin-mlir-code form)
%c = arith.constant () (value : 42 :index) -> idx    ; idx: a Scheme variable whose value is an mlir::Type
%r = arith.cmpi (%a %b) (predicate : 2 :i64) -> bool-ty
scf.for (lb ub st)
{ ^body ((iv : idx))
  (nest (cdr dims) (cons iv ivs))                    ; Scheme code runs inside the body
  scf.yield () :loc loc }
```

| | generic form | PDLL | CREST |
|---|---|---|---|
| operands | `(%a, %b)` | `(a, b)` | `(%a %b)` |
| attributes | `<{name = value}>` | `{name = attr<"text">}` | `(name : expr)` |
| result types | `: (operand types) -> type` | `-> (type<"i1">)`, a type written as text | `-> ty`, `ty` a Scheme variable holding any `mlir::Type` ([manual](manual.md#result-types)) |
| regions | `({ ^bb0(%iv: index): ... })` | none | `{ ^body ((iv : idx)) ... }` |
| the result | `%r =` | a `let` variable | `%r =` |
| in a match | not applicable | the same expression | the same spelling, in `:if-match` |

PDLL is a new language by design: its documentation calls it "a custom frontend language", "designed from the ground up". The op
expression is modelled on the generic form; the rest is a grammar of its own, not C++ and not TableGen.

| Notations a user must know | PDL | CREST |
|---|---|---|
| The pattern language | PDLL, a standalone language with its own parser | Scheme, with op-forms written as macros |
| Notations inside it | the MLIR syntax of attributes and types, as text in strings | the op-form notation: it follows the generic form and is not valid Scheme by itself ([manual: op-form syntax](manual.md#op-form-syntax)) |
| Notations around it | [ODS](https://mlir.llvm.org/docs/DefiningDialects/Operations/) TableGen, so that `mlir-pdll` knows the ops; C++ for native constraints and rewrites and for registration; PDL IR text, to read what the tool wrote | none |

### 3. Semantics

**What a name stands for.** `!pdl.value` and `!pdl.type` (`Value` and `Type` in PDLL) say what kind of thing a name is: a value, a
type, an attribute, an operation or a range of them. They do not say which MLIR type it has: every operand of every `pdl.operation`
prints as `!pdl.value`, so the PDL IR says nothing about MLIR types. In CREST a type is any Scheme value that holds an
`mlir::Type`, and an attribute is any Scheme expression that returns an `mlir::Attribute`. In both, MLIR checks the MLIR types when the
op is built (section 6).

**Attributes in a created op.** PDL has three sources of an attribute:

```pdll
// PDLL
// 1. a constant, written as text
Pattern => replace op<foo.a> with op<foo.b> {value = attr<"42 : index">};

// 2. taken from the matched op: any attribute, with no text
Pattern => replace op<foo.a> {value = v: Attr} with op<foo.b> {value = v};

// 3. computed: a native rewrite in C++ (section 5)
Rewrite ScaleAttr(a: Attr) -> Attr;
Pattern => replace op<foo.a> {value = v: Attr} with op<foo.b> {value = ScaleAttr(v)};
```

A `pdl.attribute` holds an `mlir::Attribute`, but a constant (source 1) is text in the MLIR syntax: a second language inside a string,
parsed by `mlir-pdll` when it compiles the file. The stock `mlir-pdll` parses it in a context with no dialect registered, and its
code generator loads only the PDL dialect. A constant can therefore only be a builtin attribute. Twenty were tried:

```pdll
// PDLL
// accepted: builtin attributes (14 tried)
attr<"42 : i64">    attr<"1.5e+00 : f32">    attr<"\"text\"">    attr<"[1, 2, 3]">    attr<"{a = 1 : i32}">
attr<"array<i32: 1, 2>">    attr<"dense<[1, 2]> : tensor<2xi32>">    attr<"affine_map<(d0) -> (d0 + 1)>">
attr<"affine_set<(d0) : (d0 >= 0)>">    attr<"unit">    attr<"@sym">    attr<"i32">
attr<"sparse<[[0]], [1.0]> : tensor<2xf32>">
attr<"dense_resource<blob1> : tensor<2xf32>">     // accepted as text; only the name of the resource is there, not its data

// refused: attributes of other dialects (6 of 6 tried)
attr<"#arith.overflow<nsw>">    attr<"#arith.fastmath<fast>">    attr<"#vector.kind<add>">
attr<"#llvm.linkage<external>">    attr<"#gpu.address_space<global>">    attr<"#dlti.dl_spec<>">
// error: 'none' attribute created with unregistered dialect
```

PDL can use an arbitrary attribute from the match (source 2) or from C++ (source 3). As a constant written in the pattern, only a
builtin attribute works.

`mlir-pdll` parses the string as a separate source, so an error is located inside the string, which is reported as the file name:

**Output of `mlir-pdll`**
```
attr<"42 :: index">                 loc("42 :: index":1:5): error: expected non-function type
attr<"#llvm.linkage<external>">     loc("#llvm.linkage<external>":1:7): error: #"llvm"<"linkage<external>"> : 'none' attribute created with unregistered dialect. If this is intended, ...
type<"indx">                        loc("indx":1:1): error: expected non-function type
```

In CREST an attribute is a Scheme expression that returns an `mlir::Attribute`, or a shorthand such as `(value : 42 :index)`
([manual: attributes](manual.md#attributes)). An attribute with no shorthand can be written as text with `mlir::parseAttribute`:

```scheme
;; CREST op-forms (the body of a begin-mlir-code form)
llvm.func ()
  (sym_name : "printf" :string)
  (function_type : (mlir::TypeAttr::get fnty))
  (linkage : (mlir::parseAttribute "#llvm.linkage<external>"))
  (CConv : (mlir::parseAttribute "#llvm.cconv<ccc>"))
  { }
```

### 4. Features

#### 4.1 A rewrite outside a pattern

PDL: not possible. The `pdl.rewrite` op is allowed only inside `pdl.pattern` (`HasParent`), and the PDLL documentation says "All PDLL
rewrites must be defined within the `rewrite` section of the pattern".

CREST: possible. `begin-mlir-code` works wherever a builder is installed ([manual: supplying the builder](manual.md#supplying-the-builder)).
The Toy front end uses it with no pattern anywhere:

```scheme
;; CREST (Scheme)
(define (%%mlir-gen-literal expr)
  (let* ([loc   (%%loc (literal-expr:loc expr))]
         [dims  (literal-expr:dims expr)]
         [data  (%%collect-data expr)]
         [type  (mlir::RankedTensorType::get dims (mlir::Float64Type::get))]
         [attr  (mlir::DenseElementsAttr::get<f64> type data)])
    (begin-mlir-code
        r = toy.constant () (value : attr) :loc loc)))
```

#### 4.2 Regions in a created op

PDL cannot add a region: `pdl.operation` has operands, attributes and result types as fields, and no other op of the `pdl` dialect
makes or moves a region. A pattern that creates an op whose ODS has a region compiles, and the new op has no body.

In the Toy Ch5 build, an `affine.for` created with all its attributes and no region is rejected by the verifier:

```pdll
// PDLL
Pattern MakeLoop with benefit(10) => replace op<toy.print>(input: Value)
    with op<affine.for> {lowerBoundMap = attr<"affine_map<() -> (0)>">,
                         upperBoundMap = attr<"affine_map<() -> (4)>">,
                         step = attr<"1 : index">,
                         operandSegmentSizes = attr<"array<i32: 0, 0, 0>">};
```

**Output of `toyc-ch5` (exit status 4)**
```
<input>:3:3: error: 'affine.for' op requires one region
<input>:3:3: note: see current operation: "affine.for"() <{lowerBoundMap = affine_map<() -> (0)>, operandSegmentSizes = array<i32: 0, 0, 0>, step = 1 : index, upperBoundMap = affine_map<() -> (4)>}> : () -> ()
```

An op with a region is created by a native C++ rewrite that the pattern calls (`Rewrite BuildLoop(x: Value) -> Op;`, section 5).

CREST writes one brace for each region ([manual: regions](manual.md#regions)):

```scheme
;; CREST op-forms (the body of a begin-mlir-code form)
op = scf.if (%cond)
     { a = my.compute_a (%x) -> !i32
       scf.yield (%a) }
     { b = my.compute_b (%y) -> !i32
       scf.yield (%b) }
     -> !i32
```

Limit: CREST has no syntax to branch from one block to another (`cf.br () ^exit`).

#### 4.3 Optional and variadic operands in a match

**The ODS definition of an op with a required, an optional and a variadic operand (the shape of `hip.dequantize_linear`)**
```tablegen
// TableGen (ODS)
def DQOp : My_Op<"dq", [AttrSizedOperandSegments]> {
  let arguments = (ins AnyType:$x, Optional<AnyType>:$zp, Variadic<AnyType>:$rest);
  let results = (outs AnyType:$out);
}
```

In PDL the groups come from the ODS definition, so `mlir-pdll` must know the op:

```pdll
// PDLL
op<my.dq>(x: Value, zp: ValueRange, rest: ValueRange)    // compiles: zp is a range of 0 or 1
op<my.dq>(x: Value, zp: Value,      rest: ValueRange)    // compiles: zp must have exactly one value
op<my.dq>(x: Value, rest: ValueRange)                    // error: invalid number of operand groups for `my.dq`; expected 3, but got 2
```

At run time the bytecode finds a group in `operandSegmentSizes` when the op has the trait `AttrSizedOperandSegments`, which only a
registered op has; otherwise it takes the last group as the range. A group written as one `Value` must have exactly one value, or
the bytecode returns a null pointer. `SameVariadicOperandSize` is not supported.

In CREST, `(:optional ...)` and `(:variadic ...)` go in the operand list. The op needs an `operandSegmentSizes` attribute but does not
need to be registered (the hip-fusion tests run with `-allow-unregistered-dialect`). See
[manual: optional operands](manual.md#optional-operands) and [variadic operands](manual.md#variadic-operands).

```scheme
;; CREST op-forms (the body of a begin-mlir-code form)
%dq = hip.dequantize_linear (%ctx %x %scale (:optional %zp) %init)
:then-let ([zp (if (unbound-value? %zp) 0 (extract-zp %zp))])      ; absent: %zp is the absent value

%op = my.op (%x (:optional %y) (:variadic %z))                     ; required, optional, variadic; %z is a Scheme list
%op = my.op (%x (:optional %a %b) %y)                              ; two optional slots
```

### 5. Extensibility and flexibility

**PDL: logic that PDLL cannot say is C++.** A native constraint or rewrite can carry its C++ body inside the `.pdll`:

**A native constraint and rewrite with C++ inside `[{ }]`**
```pdll
// PDLL
Constraint HasEvenK(op: Op) [{
  auto i = op->getAttrOfType<mlir::IntegerAttr>("k");
  return mlir::success(i && i.getInt() % 2 == 0);
}];
Rewrite MakeDone(op: Op) -> Op [{
  return rewriter.create(op->getLoc(), mlir::OperationName("demo.done", op->getContext()).getIdentifier(), {}, op->getResultTypes());
}];
Pattern Even {
  let root = op<demo.root> -> (t: Type);
  HasEvenK(root);
  rewrite root with { replace root with MakeDone(root); };
}
```

`mlir-pdll -x=cpp` copies each body into a static function and registers it in the constructor of the generated pattern:

**What `mlir-pdll -x=cpp` writes (shortened)**
```cpp
// C++
static ::llvm::LogicalResult HasEvenKPDLFn(::mlir::PatternRewriter &rewriter, ::mlir::Operation * op) { ... }
static ::mlir::Operation * MakeDonePDLFn(::mlir::PatternRewriter &rewriter, ::mlir::Operation * op) { ... }
  ...
    registerConstraintFunction("HasEvenK", HasEvenKPDLFn);
    registerRewriteFunction("MakeDone", MakeDonePDLFn);
```

A function declared without a body (`Rewrite BuildLoop(x: Value) -> Op;`, or `convertValue` in Ch5) is registered by the C++ program
under the same name (section 6 shows a mismatch). In both forms the logic is C++ in the program's build, so a change needs a rebuild.

**PDL: sharing.** `Constraint` and `Rewrite` functions can be used by many patterns. A pattern takes no parameter and PDLL has no
macro, so N similar patterns are written N times, or the `.pdll` is generated by another program:

```pdll
// PDLL
Pattern P(x: Attr) => replace op<demo.a> -> (t: Type) with op<demo.done> -> (t);   // error: expected `{` or `=>` to start pattern body
#define P(n) Pattern n => replace op<demo.a> -> (t: Type) with op<demo.done> -> (t);   // error: unknown directive `#define`
```

**CREST: any Scheme procedure, and macros.** A guard can call a procedure that the user defines, and a macro can define a family of
patterns. This library was run on three ops (`demo.a` with `k = 2`, `demo.a` with `k = 3`, `demo.b` with `k = 4`):

```scheme
;; CREST (Scheme)
(define (even-k? op)
  (even? (mlir::IntegerAttr::getValue (mlir::Operation::getAttr op "k"))))

(define-syntax define-done-pattern
  (syntax-rules ()
    [(_ name root-op)
     (define-rewrite-pattern (name op rewriter)
       :if-match %out = root-op ()
         :where (even-k? op)
       :then-let ([!t (mlir::Value::getType %out)])
       :rewrite %out :with r = demo.done () -> !t)]))

(define-done-pattern PA demo.a)
(define-done-pattern PB demo.b)
```

**Output of `crest-opt` on the three ops**
```mlir
// output of crest-opt, MLIR generic form
%0 = "demo.done"() : () -> i32
%1 = "demo.a"() {k = 3 : i64} : () -> i32
%2 = "demo.done"() : () -> i32
```

**Beyond patterns.** PDL is a language for patterns. CREST also defines dialects with their ops, types and hooks
([`define-dialect`](manual.md#7-define-dialect-reference)) and passes ([`define-pass`](manual.md#define-pass--passes-written-in-scheme)).
The Toy dialect of this repository is written that way. A C++ function with no CREST binding needs a binding first, which is C++
([manual: custom C++ bindings](manual.md#11-extending-with-custom-c-bindings)).

**Flexibility at match and rewrite time.**

| | PDL | CREST |
|---|---|---|
| A test on the matched IR | the checks of the matcher (operation name, operand and result counts, a type, an attribute value, equality); any other test is a native C++ constraint | any Scheme expression in [`:where`](manual.md#where-guard) |
| A value computed at match time | a native C++ constraint or rewrite | [`:then-let`](manual.md#then-let), any Scheme expression |
| Which ops the rewrite creates | written out in the rewrite section; PDLL has no `if` and no `for` (`undefined reference to 'if'`) | decided by Scheme code: loops and `when` run inside the body of an op (the nested loops in section 2) |

The PDLL documentation states the reason for the PDL column: "the PDL IR abstraction only contains limited support for control
flow".

### 6. Static checks

PDL catches a wrong kind when `mlir-pdll` compiles the file, and a wrong MLIR type only when the op is built and verified. CREST
catches a wrong kind when the op is built, and a wrong MLIR type in the same way as PDL.

**A wrong kind: PDL**
```pdll
// PDLL
op<arith.cmpi>(a, type<"i32">) {predicate = attr<"2 : i64">} -> (type<"i1">)
// mlir-pdll: error: unable to convert expression of type `Type` to the expected type of `ValueRange`
```

**A wrong kind: CREST**
```scheme
;; CREST op-forms (the body of a begin-mlir-code form)
%c = arith.constant () (value : 42 :index) -> "not a type"
;; Scheme error: invalid foreign-procedure argument ("not a type")
```

**A wrong MLIR type (an `arith.cmpi` whose result is `f32`): PDL**
```pdll
// PDLL
op<arith.cmpi>(a, a) {predicate = attr<"2 : i64">} -> (type<"f32">)
```

**A wrong MLIR type: CREST (then `(mlir::Operation::verify? module)`)**
```scheme
;; CREST op-forms (the body of a begin-mlir-code form)
%r = arith.cmpi (%a %a) (predicate : 2 :i64) -> f32
```

Both compile or build. The MLIR verifier rejects both with the same message (`scheme-mlir` prints it and `verify?` returns `#f`):

```
error: 'arith.cmpi' op result #0 must be bool-like, but got 'f32'
```

**Names of ops and attributes are checked by neither.** `mlir-pdll` compiled a misspelled attribute name on an op that ODS defines,
and an op name that does not exist in a dialect it knows, without a warning:

```pdll
// PDLL
Pattern => replace op<my.loop>(x: Value) with op<my.loop>(x) {bogus = attr<"1 : i64">};   // compiles; my.loop has no `bogus`
Pattern => replace op<my.nonexistent>(x: Value) with x;                                  // compiles
Pattern => replace op<my.loop>(x: Value) with y;                                         // error: undefined reference to `y`
```

**An unbound variable is checked by both, before any IR is processed:** by `mlir-pdll` when it compiles, and by CREST when the library
is imported:

**Output of `crest-opt` for an unbound `zz` inside a pattern**
```
error: Failed to import Scheme library: passes/macro-demo2: Exception: attempt to reference unbound identifier zz at line 18, char 39 of ...
```

PDL's checks happen when the program is built. CREST's happen at the first import of the library, so a pattern whose library is
never loaded is never checked ([README: what you give up](../README.md#what-you-give-up)). PDL also checks the kind of an expression and the
number of operand groups (section 4.3).

**Names that must match in PDL.** A native function declared in the `.pdll` without a body, such as `convertValue`, is registered by
C++ under a string, and nothing checks that the two agree before the pattern runs. In the Ch5 experiment:

| Mistake | Result |
|---|---|
| a `Rewrite convertValu(v: Value) -> Value;` that C++ never registered | `toyc-ch5` aborts at run time, exit status 134, `LLVM ERROR: SmallVector unable to grow` |
| `convertValue` left out of the pattern | `failed to legalize operation 'toy.print'` |
| `registerConversionPDLFunctions` forgotten | segmentation fault, exit status 139 |
| the pattern not added to the pattern set | `failed to legalize operation 'toy.print'` |
| a misspelled name at a call in the `.pdll` | `mlir-pdll`: `undefined reference` |

### 7. Usability

#### 7.1 From an edit to a result

PDL: run `mlir-pdll`, build, run. CREST: run. In [development mode](manual.md#development-mode-default) the `.sls` files are
loaded from `CREST_PATH` when the program starts; in [boot mode](manual.md#boot-mode-embedded) the files are inside the binary, and a
change needs a rebuild.

#### 7.2 Where an error is reported

| | PDL | CREST |
|---|---|---|
| A mistake in the pattern text | `mlir-pdll`, at the line and column of the `.pdll` (`<file>.pdll:25:36: error: invalid number of operand groups for 'toy.print'; expected 1, but got 2`) | the first import of the library, with the file, line and column of an unbound name |
| A mistake in the text of an attribute or type | at a place inside the string, which is the "file" (section 3) | not applicable: an attribute is a Scheme expression |
| A wrong kind | `mlir-pdll`: `unable to convert expression of type 'Type' to the expected type of 'ValueRange'` | a Scheme error when the op is built: `invalid foreign-procedure argument ("not a type")` |
| The verifier rejects a created op | at the op that was replaced (`<input>:3:3`) | at the line of the op-form in the pattern file (`loc("<pattern file>":29:26)`); `:loc` overrides it ([manual: source locations](manual.md#source-locations-on-emitted-ops)) |

#### 7.3 A pattern should match and does not

Test: the `toy.print` pattern of Ch5, changed so that it cannot match, run on a program with `print`. Both versions fail the same way,
because the op stays illegal. Output of `toyc-ch5` and of `crest-opt`:

```
error: failed to legalize operation 'toy.print' that was explicitly marked illegal: "toy.print"(%5) : (tensor<2xf64>) -> ()
```

This message names neither the pattern that was tried nor the check that failed.

**CREST: the pattern asks for a second operand; run with [`CREST_DEBUG_MATCH=1`](manual.md#crest_debug_match1)**
```scheme
;; CREST (Scheme)
(define-conversion-pattern (%%print-lower! op operands-ref rw tc)
  :if-match
    toy.print (%in %extra)
  :rewrite op :with
    toy.print (%in))
```

Output of `crest-opt` with `CREST_DEBUG_MATCH=1`:

```
[warning] <pattern file>:260:22: [%%print-lower!] :bind-argument-operand FAILED: (if (< 1 (crest::CArrayRef::size operands-ref)) ...
```

Each failed check is one line: the pattern, the file, line and column of the form, and the check that failed, written as the code that
ran. For a wrong op and for a false `:where`, a second line shows the op it looked at. These two come from the `hip-qadd-fusion`
pattern, which has several ops and conditions (output of `crest-opt` with `CREST_DEBUG_MATCH=1`):

```
[warning] <pattern file>:83:7: [hip-qadd-fusion] :check-op FAILED: (and (string=? (mlir::Operation::getName (vector-ref all-operations 5)) "hip.add") ...)
[warning]   actual: %11 = "hip.sub"(%arg0, %7, %9, %10) : (!hip.context, tensor<1x128x32xf32>, ...) -> tensor<1x128x32xf32>
```
```
[warning] <pattern file>:76:16: [hip-qadd-fusion] :check-where FAILED: (mlir::DenseElementsAttr::isSplat ...)
[warning]   actual: %0 = "hip.constant"() {value = dense<[2.500000e-01, 5.000000e-01]> : tensor<2xf32>} : () -> tensor<f32>
```

The variable is read on every run; no rebuild is needed. Every pattern prints, so a large pass prints many lines; filter by the pattern
name in brackets. A guard is Scheme, so `(begin (display (list "k-even?" (even-k? op))) (newline) (even-k? op))` in a `:where` printed
`(k-even? #t)` or `(k-even? #f)` once for each op the pattern was tried on.

**PDL: the same pattern, with the operand required to be `f32` (the operand is `tensor<2xf64>`)**
```pdll
// PDLL
Pattern PrintOpLowering => replace op<toy.print>(input: Value<type<"f32">>)
                           with op<toy.print>(convertValue(input));
```

`mlir-pdll` accepts it, and `toyc-ch5` prints only the message above; `PrintOpLowering` is not in the output. A wrong operand count is
different: `mlir-pdll` refuses `op<toy.print>(a: Value, b: Value)` with
`error: invalid number of operand groups for 'toy.print'; expected 1, but got 2`, because it knows the op from ODS.

What PDL offers to find the failed check:

- **Read the matcher.** `mlir-pdll -x=mlir` writes the PDL IR, and `mlir-opt -convert-pdl-to-pdl-interp` turns it into the matcher that
  MLIR runs, one function for all the patterns. The check that fails here is visible in it:

  ```mlir
  // PDL interpreter IR (pdl_interp dialect), from mlir-opt -convert-pdl-to-pdl-interp
  pdl_interp.switch_operation_name of %arg0 to ["toy.print", "toy.return"](^bb2, ^bb6) -> ^bb1
  ^bb2:
    pdl_interp.check_operand_count of %arg0 is 1 -> ^bb3, ^bb1
  ...
  ^bb4:
    %1 = pdl_interp.get_value_type of %0 : !pdl.type
    pdl_interp.check_type %1 is f32 -> ^bb5, ^bb1
  ^bb5:
    pdl_interp.record_match @rewriters::@PrintOpLowering(%0, %arg0 : ...) ...
  ```

  The matcher shows what is checked, not which check failed for the op in the program; that is worked out by hand.
- **Trace the interpreter.** The bytecode executor logs each step (`Executing CheckOperationName`, `* Found`, `* Expected`) with `LDBG`
  under the debug type `pdl-bytecode`. `LDBG` is compiled only when `NDEBUG` is not defined, so the release install used here has no
  such option: `mlir-opt -debug-only=pdl-bytecode` prints `Unknown command line argument`. It needs an MLIR built with assertions.
  The `RecordMatch` step prints the benefit and the location, not the name of the pattern.

#### 7.4 Editor support

MLIR installs `mlir-pdll-lsp-server` next to `mlir-pdll`. The PDLL documentation gives tooling as a reason for a custom language: "a
very robust and modern toolset ... including code completion, signature help". This repository has no language server for CREST.

### 8. Performance with many patterns (measured)

PDL merges the matchers of all its patterns into one tree. CREST makes one native pattern for each `define-rewrite-pattern`, and MLIR
finds the native patterns of an op by the op's name. The benchmark measures two costs as the number of patterns N grows:

- **Creation time:** the time to create the N patterns, before the first op. It does not include the start of the interpreter or the
  loading of the boot file. For PDL that is parsing the PDL IR text, converting it to bytecode and registering it. For CREST it is
  creating the pattern set, after the library is available: from the `.sls` source, where making the library available means
  expanding and compiling it, or from the boot file of the executable, where the library is already compiled.
- **Per-op time:** the time to match and rewrite one op.

Three scenarios are measured: scenario 0 for the creation time, scenarios 1 and 2 for the per-op time. Each scenario below is complete:
what it is, the files the benchmark generates for N = 3, how it is measured, and its results. All times are CPU time (user plus
system), the median of 5 runs, because the machine may be loaded by other work.

#### 8.1 Scenario 0: create N patterns, apply none

N is the number of patterns, `Pj` for j = 0 ... N-1. The N patterns are created and nothing is applied: no op is matched or
rewritten, so only the creation time is measured. The patterns are the same as in scenario 1 (section 8.2), shown here for N = 3, because creating them does not depend on how
they are told apart.

**PDL:** the patterns are written in PDLL. `mlir-pdll` writes them as PDL IR text, which is part of the executable. At run time the
generated code parses the text, registers it and converts it to bytecode. This is what is timed (the host program of the benchmark
does it, shortened here):

```pdll
// PDLL
Pattern P0 => replace op<demo.op0> -> (t: Type) with op<demo.done> -> (t);
Pattern P1 => replace op<demo.op1> -> (t: Type) with op<demo.done> -> (t);
Pattern P2 => replace op<demo.op2> -> (t: Type) with op<demo.done> -> (t);
```

```cpp
// C++
OwningOpRef<ModuleOp> pdlModule = parseSourceFile<ModuleOp>(patternFile, &ctx);   // parse the PDL IR text
RewritePatternSet patterns(&ctx);
patterns.add(PDLPatternModule(std::move(pdlModule)));                              // register it
FrozenRewritePatternSet frozen(std::move(patterns));                               // convert it to bytecode
```

**CREST:** the patterns are in a library, `(passes create)`. From source, making the library available expands and compiles it. From the
boot file, the library was expanded and compiled when the executable was built, and no `.sls` file is read at run time. In both, the
program then creates the pattern set, one callable and one registration for each pattern:

```scheme
;; CREST (Scheme)
;; the library (passes create): in the .sls source, or compiled into the boot file
(define-rewrite-pattern (P0 op rewriter)
  :if-match %out = demo.op0 ()
  :then-let ([!t (mlir::Value::getType %out)])
  :rewrite %out :with r = demo.done () -> !t)
;; P1 and P2 are the same with demo.op1 and demo.op2
(define (create-patterns ctx)
  (with-RewritePatternSet set (ctx :rewrite-patterns (("demo.op0" P0 1) ("demo.op1" P1 1) ("demo.op2" P2 1))) #t))
```

**How it is measured.** The creation time is the time to create the N patterns, before the first op. It does not include the start of
the interpreter or the loading of the boot file.

- **PDL:** inside the running host program, from before the PDL IR text of the patterns is parsed until the pattern set is registered and
  converted to bytecode. The PDLL is compiled with `mlir-pdll -x=mlir`; the parse of the input is not in the time.
- **CREST from source:** the library is read from a `.sls` file. Inside one Scheme program, from before the library is loaded (macro
  expansion and compilation) until the pattern set is created.
- **CREST from the boot file:** the library is compiled into the boot image of the executable when the executable is built, so macro
  expansion and compilation are not in the time. At run time there is no `.sls` file (the benchmark moves the source away) and
  `CREST_PATH` is empty. Inside the running program: the creation of the pattern set. Loading the boot file is part of the start of
  the process and is not in the time; for information the benchmark also reports how much the embedded patterns add to the process
  start. The CREST build must be a boot-mode build (`CREST_EMBED_SCHEME_BOOT=ON`); the script refuses any other.

**Results.** Creation time, CPU time in milliseconds:

| N | PDL | CREST: from source | CREST: from the boot file |
|---|---|---|---|
| 10 | 2.1 | 40 | 0.0 |
| 100 | 7.8 | 785 | 0.2 |
| 400 | 25.2 | 5320 | 1.0 |

- **From source** takes about 13 ms for each pattern, and almost all of it is macro expansion: for 400 patterns expansion alone takes
  5562 ms, and expansion, compilation and definition together 5665 ms (the median of three runs, after one untimed expansion). It is
  paid at every run.
- **From the boot file** has no macro expansion at run time, because it was done when the executable was built, and the creation of
  the pattern set is 1 ms for 400 patterns.
- **PDL** parses and converts its IR text at run time: 25 ms for 400 patterns.

Not in the creation time: the embedded patterns make the boot image 740 KB larger (about 1.8 KB for each pattern) and add 3, 16 and 58
ms to the start of the process for N = 10, 100 and 400. That is the cost of loading the boot file, and it is paid whether or not the
patterns are used.

#### 8.2 Scenario 1: N patterns on N different root ops

N is the number of patterns, `Pj` for j = 0 ... N-1. Pattern `Pj` has root op `demo.opj`, and the input has ops `demo.op0` ... `demo.opN-1`. Each op has exactly one candidate pattern,
which matches at once, so the scenario measures the fixed cost of finding, matching and rewriting, and whether it grows with N.

```pdll
// PDLL
Pattern P0 => replace op<demo.op0> -> (t: Type) with op<demo.done> -> (t);
Pattern P1 => replace op<demo.op1> -> (t: Type) with op<demo.done> -> (t);
Pattern P2 => replace op<demo.op2> -> (t: Type) with op<demo.done> -> (t);
```

```scheme
;; CREST (Scheme)
(define-rewrite-pattern (P0 op rewriter)
  :if-match %out = demo.op0 ()
  :then-let ([!t (mlir::Value::getType %out)])
  :rewrite %out :with r = demo.done () -> !t)
;; P1 and P2 are the same with demo.op1 and demo.op2
(apply-patterns module-op ctx :patterns (("demo.op0" P0 1) ("demo.op1" P1 1) ("demo.op2" P2 1)))
```

```mlir
// MLIR generic form: the input
%v0 = "demo.op0"() : () -> i32
%v1 = "demo.op1"() : () -> i32
%v2 = "demo.op2"() : () -> i32
%v3 = "demo.op0"() : () -> i32
%v4 = "demo.op1"() : () -> i32
%v5 = "demo.op2"() : () -> i32
```

- **Both systems** find the pattern by the op's name: PDL in its combined matcher, CREST in MLIR's table of patterns keyed by root op
  name. Scenario 1 is therefore the baseline for scenario 2: the cost of an op whose pattern is found at once.

**Input.** For a given M, the input is `func.func @f()` whose body is M ops, then `return`. The i-th op, for i = 0 ... M-1, with
k = i mod N, is

```mlir
// MLIR generic form
%v_i = "demo.op<k>"() : () -> i32       // no operand, one result of type i32; <k> is the number k
```

The dialect `demo` is not registered; the tools run with unregistered dialects allowed. Each of the N root ops occurs M / N times, so every
op has exactly one candidate pattern, and every op is rewritten once (M = 6 in the example above).

**How it is measured.** Every pattern replaces its root op with a `demo.done` op of the same result type. The per-op time is the slope of the CPU time between M = 2000 and M = 20000, so one-time costs drop out.

- **PDL:** inside a C++ host program, around `applyPatternsGreedily`. The PDLL is compiled with `mlir-pdll -x=mlir` and the host loads
  the PDL IR text.
- **CREST:** inside the Scheme pass, around the `apply-patterns` call, which creates the pattern set and calls
  `applyPatternsGreedily`, the same MLIR call as in the PDL host. Creating the pattern set does not depend on M, so it drops out of
  the slope. The pass runs in a host program of a boot-mode build (`CREST_EMBED_SCHEME_BOOT=ON`; the script refuses any other). The
  parsing, verifying and printing of the module are not in the time on either side.
- Every run rewrote all M ops in both systems (the program checks the count).

**Results.** Time to match and rewrite one op, in microseconds:

| N | PDL | CREST |
|---|---|---|
| 10 | 0.8 | 2.4 |
| 100 | 1.0 | 3.2 |
| 400 | 1.4 | 4.0 |

PDL grows slowly with N (0.8 to 1.4 µs from N = 10 to N = 400) and CREST from 2.4 to 4.0 µs.

#### 8.3 Scenario 2: N patterns on one root op, told apart by an attribute

N is the number of patterns, `Pj` for j = 0 ... N-1. All patterns have root op `demo.root`. Pattern `Pj` matches only when the attribute `k` of the op is `j`, and the input ops carry `k = 0 ... N-1`
in turn. Each op matches one pattern, and which one is decided by a value, not by the op name, so the scenario measures the cost of a
pattern that is tried and fails.

```pdll
// PDLL
Pattern P0 => replace op<demo.root> {k = attr<"0 : i64">} -> (t: Type) with op<demo.done> -> (t);
Pattern P1 => replace op<demo.root> {k = attr<"1 : i64">} -> (t: Type) with op<demo.done> -> (t);
Pattern P2 => replace op<demo.root> {k = attr<"2 : i64">} -> (t: Type) with op<demo.done> -> (t);
```

```scheme
;; CREST (Scheme)
(define-rewrite-pattern (P0 op rewriter)
  :if-match %out = demo.root ()
    :where (num= 0 (mlir::IntegerAttr::getValue (:attr "k")))
  :then-let ([!t (mlir::Value::getType %out)])
  :rewrite %out :with r = demo.done () -> !t)
;; P1 and P2 are the same with 1 and 2
(apply-patterns module-op ctx :patterns (("demo.root" P0 1) ("demo.root" P1 1) ("demo.root" P2 1)))
```

```mlir
// MLIR generic form: the input
%v0 = "demo.root"() {k = 0 : i64} : () -> i32
%v1 = "demo.root"() {k = 1 : i64} : () -> i32
%v2 = "demo.root"() {k = 2 : i64} : () -> i32
%v3 = "demo.root"() {k = 0 : i64} : () -> i32
%v4 = "demo.root"() {k = 1 : i64} : () -> i32
%v5 = "demo.root"() {k = 2 : i64} : () -> i32
```

- **PDL:** the combined matcher checks the op name once, reads the attribute once, and goes straight to the pattern for that value.
  The work for an op does not depend on N.
- **CREST:** the N patterns have the same root op, so MLIR tries them in turn, `P0`, `P1` and so on, until one matches. An op with
  `k = j` fails `j` patterns before `Pj` matches, so an op sees (N - 1) / 2 failed attempts on average. With `CREST_DEBUG_MATCH=1`,
  N = 5 and 10 ops gave 20 failed attempts, which is 2 × (0 + 1 + 2 + 3 + 4).

The per-op time of scenario 2 is therefore the fixed cost of scenario 1 plus (N - 1) / 2 failed attempts.

**Input.** For a given M, the input is `func.func @f()` whose body is M ops, then `return`. The i-th op, for i = 0 ... M-1, with
k = i mod N, is

```mlir
// MLIR generic form
%v_i = "demo.root"() {k = <k> : i64} : () -> i32       // no operand, one result of type i32; the attribute k is the number k
```

The dialect `demo` is not registered; the tools run with unregistered dialects allowed. Each value of k occurs M / N times, so every op
is matched by exactly one pattern, the `Pj` with j = k, and every op is rewritten once (M = 6 in the example above).

**How it is measured.** Every pattern replaces its root op with a `demo.done` op of the same result type. The per-op time is the slope of the CPU time between M = 2000 and M = 20000, so one-time costs drop out.

- **PDL:** inside a C++ host program, around `applyPatternsGreedily`. The PDLL is compiled with `mlir-pdll -x=mlir` and the host loads
  the PDL IR text.
- **CREST:** inside the Scheme pass, around the `apply-patterns` call, which creates the pattern set and calls
  `applyPatternsGreedily`, the same MLIR call as in the PDL host. Creating the pattern set does not depend on M, so it drops out of
  the slope. The pass runs in a host program of a boot-mode build (`CREST_EMBED_SCHEME_BOOT=ON`; the script refuses any other). The
  parsing, verifying and printing of the module are not in the time on either side.
- Every run rewrote all M ops in both systems (the program checks the count).

**Results.** Time to match and rewrite one op, in microseconds:

| N | PDL | CREST |
|---|---|---|
| 10 | 0.9 | 6.8 |
| 100 | 0.9 | 58.8 |
| 400 | 0.9 | 278.9 |

PDL stays at 0.9 µs or less. CREST grows with N because of the failed attempts. Taking scenario 1 as the fixed cost, a failed attempt
costs (58.8 - 3.2) / 49.5 = 1.1 µs at N = 100 and (278.9 - 4.0) / 199.5 = 1.4 µs at N = 400.

#### 8.4 Limits

The patterns are small and alike in shape; the ops are unregistered, in one input, on one machine, which was loaded by other work
(CPU time was used for that reason). The per-op times of both systems are timed in the running program around the same MLIR call,
`applyPatternsGreedily`, but in different host programs. The added process start of the embedded patterns is a difference between two
processes, with about 6 ms of spread between runs. The CREST times are for a boot-mode build.

### 9. Dependencies and fit with MLIR

- **PDL code inside MLIR.** The pattern set, the pattern applicator, `FrozenRewritePatternSet` and the dialect conversion each have PDL
  code (the pattern header holds a PDL member, a constructor, and `add` and `insert` overloads for it), behind
  `MLIR_ENABLE_PDL_IN_PATTERNMATCH`; with the option off the header has stub classes. A PDL pattern is not a `ConversionPattern`
  (section 1.3).
- **An interpreter on both sides.** PDL runs its patterns in the bytecode interpreter. A program that uses PDL links `MLIRRewritePDL`,
  `MLIRPDLToPDLInterp` and the two PDL dialects, all part of MLIR. CREST's interpreter is Chez Scheme, an extra dependency, with a
  binding layer between Scheme and the C++ of MLIR.
- **The PDLL documentation names this dependency.** It lists "a new language dependency on the users of MLIR (many of which may not
  want/need such a dependency otherwise)" as a cost of embedding the pattern language in another language.
- **CREST uses public API only.** No change to MLIR was needed (section 1.4).

## Conclusion

| Dimension | PDL (PDLL) | CREST |
|---|---|---|
| Conversion with a `TypeConverter` | yes since LLVM 16, with `MLIR_ENABLE_PDL_IN_PATTERNMATCH` (on by default); not a `ConversionPattern`; needs `convertValue` helpers | yes; a `ConversionPattern`; converted operands as an argument (1) |
| Syntax | a new language; attributes and types are text in strings (2) | Scheme; an op is a form, an attribute a Scheme expression (2) |
| Semantics | a name has a kind, not an MLIR type; attribute constants are builtin attributes only (3) | any Scheme value (3) |
| Regions in a created op | no; C++ (4.2) | braces (4.2) |
| Rewrite outside a pattern | no (4.1) | yes (4.1) |
| Optional and variadic operands | registered ops, through ODS (4.3) | registered or not (4.3) |
| Extensibility | C++ in the program's build; shared `Constraint` and `Rewrite` functions; no macro, no pattern parameter (5) | any Scheme procedure and macro; dialects and passes (5) |
| Flexibility | the checks of the matcher; no `if`, no `for` (5) | any Scheme expression in a guard and a rewrite (5) |
| Static checks | wrong kind, operand count, unbound name; at build time; misspelled op or attribute names not caught (6) | unbound name at the first import; misspelled op or attribute names not caught (6) |
| After an edit | `mlir-pdll`, build, run (7.1) | run, in development mode (7.1) |
| Error locations | `.pdll` line; inside the string for attribute text (7.2) | pattern file line; wrong kind is `invalid foreign-procedure argument` (7.2) |
| A pattern does not match | silent; matcher readable as IR; interpreter trace needs an assertions build (7.3) | `CREST_DEBUG_MATCH=1` prints the failed check and the op (7.3) |
| Editor | `mlir-pdll-lsp-server` (7.4) | none (7.4) |
| Many patterns, one root op | flat per op: 0.9 µs at N = 400 (8) | 279 µs per op at N = 400, about 1.4 µs for each failed attempt (8) |
| Many patterns, different root ops | 1.4 µs per op at N = 400 (8) | 4.0 µs per op at N = 400 (8) |
| Creating 400 patterns | 25 ms at run time (8) | from the boot file: 1 ms; from source: 5.3 s, almost all macro expansion (8) |
| Dependencies | MLIR only, with the PDL interpreter inside it (9) | Chez Scheme and a binding layer (9) |
| Change to MLIR | PDL code in the pattern classes (9) | none (9) |

Where the findings point:

- Patterns that replace an op with ops that have no regions and no computed attributes, where a rebuild per edit is acceptable: PDL
  does this with no extra dependency, and when patterns on one root op differ in an attribute value its per-op time did not grow
  with their number (section 8).
- Patterns that create regions, compute attributes, need guards that PDLL cannot say, or are written as a family by a macro: PDL needs
  C++ for each, while CREST writes them in Scheme.
- A conversion that needs the converted operands without helper calls: CREST passes them as an argument.

Limits of this analysis: PDL was exercised on two Toy Ch5 patterns (`toy.print`, `toy.return`) and on small probes; the benchmark is
synthetic.

## Related Documents

- [architecture.md](architecture.md) - CREST layers and its own comparison with PDLL and DRR
- [manual.md](manual.md) - reference for the CREST DSL, debugging and deployment
- [README.md](../README.md) - short comparison table and what CREST gives up
- [examples/pdl-vs-crest-bench](examples/pdl-vs-crest-bench/README.md) - benchmark scripts behind section 8
- [PDLL](https://mlir.llvm.org/docs/PDLL/) and [Dialect Conversion](https://mlir.llvm.org/docs/DialectConversion/) - MLIR references
