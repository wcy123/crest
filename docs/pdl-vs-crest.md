# PDL and CREST for dialect conversion

MLIR has a pattern language, PDL (written in its front end, PDLL), and CREST is a Scheme DSL for patterns. Both can write the
patterns of a dialect conversion. This page shows how each one does it, with the same example, and where they differ. It is about
how much each one has to touch in MLIR, and what a user writes and waits for. Sections 4 to 12 compare one technical dimension each,
and section 13 sums them up. Maturity and ecosystem are not compared. Section 11 measures what many patterns cost; the other sections
are not about speed.

How this was checked:

- The LLVM sources of `llvmorg-22.1.0` and `llvmorg-23.1.5`, and the history of the PDL conversion support.
- The Toy tutorial, Ch5, built against an LLVM 23 install, with `toy.print` and `toy.return` lowered by PDLL instead of C++. For
  18 test programs, with and without `-opt`, the output is the same as the C++ version.
- Small PDLL files compiled with the `mlir-pdll` of that install, and the same mistakes made in CREST and run with `scheme-mlir`.
  Where a block shows an error message, that program was run.
- The CREST binding `lib/Bindings/Transforms/DialectConversion.cpp` and the CREST manual.

Each code block has a label above it. **PDL** is PDLL, the PDL IR that `mlir-pdll` writes from it, or MLIR's own PDL code.
**CREST** is the Scheme DSL. **MLIR** is MLIR's textual generic form, shown as the reference. A CREST snippet whose lines look
like `%c = arith.constant ...` is the body of a `begin-mlir-code` form, shown without the wrapper. Those lines are op-forms of the
DSL, not Scheme expressions by themselves.

Every PDL snippet was compiled with `mlir-pdll`. The CREST snippets are from `docs/manual.md` and the samples, or were run.

## In short

| | PDL (PDLL) | CREST |
|---|---|---|
| Dialect conversion with a `TypeConverter` | yes, since LLVM 16 (so in 22 and 23), when MLIR is built with `MLIR_ENABLE_PDL_IN_PATTERNMATCH` (on by default) | yes, in 22 and 23 |
| The pattern is a `ConversionPattern` | no: the same driver runs it, but its class is not a `ConversionPattern` | yes |
| The operands the pattern sees | the original ones; it calls `convertValue` to get the converted ones | the converted ones (for the root op) |
| Where the type converter comes from | `PDLConversionConfig`, which sets a field inside the rewriter | the usual member of the `ConversionPattern`; also an argument of the Scheme procedure |
| What MLIR had to change | the pattern set, the pattern applicator, the frozen pattern set and the dialect conversion | nothing: CREST uses only public API |
| Helper functions | `convertValue`, `convertValues`, `convertType`, `convertTypes`; each piece of C++ logic is one more (7) | none for conversion |
| From the source to a running pattern | `.pdll` → PDL IR text in a C++ string → PDL module → PDL interpreter IR → bytecode, which MLIR's bytecode interpreter runs | the Scheme source is loaded by Chez Scheme when the program starts |
| After an edit | rebuild | run again (development mode) |
| Where mistakes show | many at build time; a missing helper at run time | at the first run, when the library is imported |
| A pattern does not match | silent; the matcher can be read as IR, and a trace of the interpreter needs an MLIR built with assertions (10.3) | `CREST_DEBUG_MATCH=1` prints the failed check, its source position and the op (10.3) |
| Many patterns on the same op | the matcher is merged: a test shared by patterns runs once, and an attribute value is one `switch` (11) | each pattern is tried in turn: about 0.7 µs per pattern per op (11) |
| A rewrite outside a pattern | not possible | possible |
| Regions in a created op | not possible; needs a C++ function | written with braces |
| Attributes in a created op | text (builtin attributes only), a value taken from the match, or a C++ function | any Scheme expression |
| Optional and variadic operands in a match | yes, for a registered op, through ODS and `operandSegmentSizes` | yes, with `operandSegmentSizes` on the op, registered or not |

## 1. The example: `toy.print` in Toy Ch5

Ch5 does not lower `toy.print`, but its operand changes from a tensor to a `memref`, so the op must be made again with the converted
operand. The conversion target says `toy.print` is legal only when its operand is not a tensor.

### In PDLL

```pdll
Pattern PrintOpLowering => replace op<toy.print>(input: Value)
                           with op<toy.print>(convertValue(input));
```

The pass builds its pattern set once, in `initialize`:

```cpp
RewritePatternSet patternList(context);
patternList.add<AddOpLowering, ConstantOpLowering, FuncOpLowering,
                MulOpLowering, TransposeOpLowering>(context);
registerConversionPDLFunctions(patternList);
populateGeneratedPDLLPatterns(patternList, PDLConversionConfig(/*converter=*/nullptr));
patterns = std::move(patternList);          // a FrozenRewritePatternSet
```

What the driver does for one `toy.print` (`DialectConversion.cpp`, `PatternApplicator.cpp`):

```
legalize(toy.print %t):                          # %t is a tensor, already replaced by a memref
  bytecode.match(op)                             # runs on the original op: input is %t
  bytecode.rewrite(rewriter, match):
      config.notifyRewriteBegin(rewriter)        # rewriterImpl.currentTypeConverter = &converter
      x2 = convertValue(input)                   # rewriter.getRemappedValue -> impl.remapValues
      replace the op with: toy.print(x2)
      config.notifyRewriteEnd(rewriter)          # currentTypeConverter = nullptr
  the new toy.print has a memref operand: legal
```

Three ways to get it wrong, all tried:

- The pattern is not added: the conversion fails with `failed to legalize operation 'toy.print'`.
- `convertValue(input)` is written as `input`: it fails the same way, because nothing converts the operand of a PDL pattern.
- `registerConversionPDLFunctions` is forgotten: `toyc-ch5` crashes with a segmentation fault and no message.

`toy.return` has no operand to convert: `Pattern ReturnOpLowering => replace op<toy.return>() with op<func.return>();`. The empty
parentheses matter. They make PDL test for exactly zero operands (`PredicateTree.cpp`), as the C++ `hasOperand()` check does.
`op<toy.return>` without parentheses leaves the operands free.

### In CREST

```scheme
(define-conversion-pattern (%%print-lower! op operands-ref rw tc)
  :if-match
    toy.print (%in)
  :rewrite op :with
    toy.print (%in))
```

`:if-match` sets `%in` from index 0 of `operands-ref`; the macro writes that code. `operands-ref` holds the converted operands. The
rewrite makes the new `toy.print` with `%in`. Nothing is registered by name.

## 2. Why PDL needs extra helpers

A native conversion pattern gets its operands as an argument. `ConversionPattern::matchAndRewrite(op, rewriter)` is `final`. Before
it calls your code, it sets `currentTypeConverter` from the pattern and converts the operands with `remapValues`. Your
`matchAndRewrite(op, operands, rewriter)` (the adaptor form in `OpConversionPattern`) receives the result.

A PDL pattern is not a `ConversionPattern`. `PDLByteCodePattern` derives from the bare `Pattern` (`lib/Rewrite/ByteCode.h`), and
`PatternApplicator` runs a PDL match with `bytecode->rewrite(...)`. Neither `matchAndRewrite` is called. So MLIR added two things:

- `PDLConversionConfig`. Its hooks set and clear `currentTypeConverter` through `rewriter.getImpl()`. (`getImpl()` is public, but
  `ConversionPatternRewriterImpl` is defined only in `DialectConversion.cpp`, where this code lives.)
- `convertValue(s)` and `convertType(s)`, which the pattern must call itself. They use the public
  `ConversionPatternRewriter::getRemappedValue(s)`, and `convertType` reads `currentTypeConverter`.

Three things follow:

- A PDL pattern has no `getTypeConverter()` and no `OpAdaptor`. If it does not call `convertValue`, it sees the original operands.
- `convertValue` casts the rewriter to `ConversionPatternRewriter`. That is right only because the conversion driver runs it.
- `getRemappedValues` asserts on a 1:N conversion (`DialectConversion.cpp:2265`).

## 3. How CREST does it

`SchemeConversionPattern` (`lib/Bindings/Transforms/DialectConversion.cpp`) is a `mlir::ConversionPattern`. With a type converter
it is built with `ConversionPattern(*typeConverter, opName, benefit, ctx)`. MLIR has already set `currentTypeConverter` and
converted the operands, as for any native pattern, when its `matchAndRewrite(op, operands, rewriter)` calls the Scheme procedure
with four things: `op`, the converted operands, a handle of the rewriter, and a handle of the type converter. Without a converter
(`:no-type-converter`) the second constructor is used, and the handle of the converter is `0`.

CREST uses no private MLIR API, and no change to MLIR was needed. The price is that it depends on the shape of the public
`ConversionPattern`: the binding overrides the `ArrayRef<Value>` form, and MLIR also has a 1:N form, `ArrayRef<ValueRange>`.

## 4. Syntax

The same op in MLIR's generic form, in PDLL (and the PDL IR that `mlir-pdll` makes from it), and in CREST.

### 4.1 An op with no operand: `arith.constant`

**MLIR: generic form**
```mlir
%c = "arith.constant"() <{value = 42 : index}> : () -> index
```

**PDL: PDLL**
```pdll
op<arith.constant> {value = attr<"42 : index">} -> (type<"index">)
```

**CREST**
```scheme
%c = arith.constant () (value : 42 :index) -> idx    ; idx: a Scheme variable whose value is an mlir::Type
```

### 4.2 An op with operands and an attribute: `arith.cmpi`

**MLIR: generic form**
```mlir
%r = "arith.cmpi"(%a, %b) <{predicate = 2 : i64}> : (i32, i32) -> i1
```

**PDL: PDLL**
```pdll
op<arith.cmpi>(a, b) {predicate = attr<"2 : i64">} -> (type<"i1">)
```

**PDL: the PDL IR that `mlir-pdll` writes from the PDLL above**
```mlir
%4 = attribute = 2 : i64
%5 = type : i1
%6 = operation "arith.cmpi"(%0, %1 : !pdl.value, !pdl.value) {"predicate" = %4} -> (%5 : !pdl.type)
```

**CREST**
```scheme
%r = arith.cmpi (%a %b) (predicate : 2 :i64) -> bool-ty    ; bool-ty: a Scheme variable whose value is an mlir::Type
%s = arith.addi (%a %b) -> ty                              ; ty: the same, e.g. the value of (mlir::Value::getType %a)
```

In `-> idx`, `idx` is not a keyword. It is a normal Scheme variable whose value is an `mlir::Type`, for example from
`(define idx (mlir::IndexType::get))`. So any type can be written there: a type made by a call, the type of an existing value, a
tensor type, a computed type (the manual, "Result types"). The `%` in a variable is part of its name: `c` and `%c` are two different
variables. The Toy samples write result variables without it.

### 4.3 An op with a region: `scf.for`

**MLIR: generic form**
```mlir
"scf.for"(%lb, %ub, %st) ({
^bb0(%iv: index):
  "scf.yield"() : () -> ()
}) : (index, index, index) -> ()
```

**PDL: PDLL**
```pdll
// no spelling: PDLL has no syntax for a region (6.2)
```

**CREST: the Ch6 lowering of `toy.print`**
```scheme
;; Scheme code runs inside the body
scf.for (lb ub st)
{ ^body ((iv : idx))
  (nest (cdr dims) (cons iv ivs))
  (when (pair? (cdr dims))
    (%%call-printf! loc ctx printf-ref (list nl)))
  scf.yield () :loc loc }
:loc loc
```

### 4.4 Summary: what a user has to know

| | generic form | PDLL | CREST |
|---|---|---|---|
| operands | `(%a, %b)` | `(a, b)` | `(%a %b)` |
| attributes | `<{name = value}>` | `{name = attr<"text">}` | `(name : expr)` |
| result types | `: (operand types) -> type` | `-> (type<"i1">)`, a type written as text | `-> ty`, `ty` a Scheme variable holding any `mlir::Type` |
| regions | `({ ^bb0(%iv: index): ... })` | none | `{ ^body ((iv : idx)) ... }` |
| the result | `%r =` | a `let` variable | `%r =` |
| in a match | not applicable | the same expression | the same spelling, in `:if-match` |

PDLL is in the same family as the generic form: operands in parentheses, attributes in braces, result types after an arrow. It wraps
the pieces (`op<...>`, `attr<"...">`, `type<"...">`), a result is the value of a `let` and is not named in the op, and a region cannot
be written. CREST keeps the order of the generic form and the braces of a region, and an attribute, a type or an operand is a
Scheme expression, not text.

PDLL is a new language by design. Its manual calls it "a custom frontend language" for patterns, "designed from the ground up", and
explains why it does not use TableGen as the host language. So a user learns its grammar, and it is not C++, not TableGen, and not
MLIR's text form, though the op expression is modelled on that form. What a user has to know:

| | PDL | CREST |
|---|---|---|
| The pattern language | PDLL, a standalone language with its own parser | Scheme, with op-forms written as macros |
| Notations inside it | the MLIR syntax of attributes and types, as text in strings | the op-form notation, which follows the generic form but is not valid Scheme by itself |
| Notations around it | ODS TableGen, so that `mlir-pdll` knows the ops; C++ for every native constraint and rewrite and for registration; PDL IR text, to read what the tool wrote | none |

CREST has a notation to learn too (the flat op-form, the `:keyword` clauses, the `%` in names), and Lisp syntax is unfamiliar to many
people who write MLIR in C++. What differs is that its notation sits inside a general-purpose language, so all of Scheme is
available in a guard or a helper, and PDLL has to leave the language for C++.

## 5. Semantics

What a pattern means and what it is given.

**The operands.** A PDL pattern is not a `ConversionPattern`, so it sees the original operands, and it calls `convertValue` to get
the converted ones (section 2). A CREST conversion pattern is a `ConversionPattern`: the converted operands arrive as an argument
(section 3).

**What a name stands for.** `!pdl.value` and `!pdl.type` (`Value` and `Type` in PDLL) say what kind of thing a name is: a value, a type, an attribute, an
operation, or a range of them. They do not say which MLIR type it has: every operand of every `pdl.operation` prints as
`!pdl.value`, so, unlike the generic form (`: (i32, i32) -> i1`), the PDL IR says nothing about MLIR types.

In CREST a type is any Scheme value that holds an `mlir::Type` (4.2), and an attribute is any Scheme expression that returns an
`mlir::Attribute`. MLIR checks the MLIR types when the op is built, as it does for PDL (9).

### 5.1 Attributes in a created op

In PDL there are three sources of an attribute:

**PDL: PDLL**
```pdll
// 1. a constant, written as text
Pattern => replace op<foo.a> with op<foo.b> {value = attr<"42 : index">};

// 2. taken from the matched op: any attribute, with no text
Pattern => replace op<foo.a> {value = v: Attr} with op<foo.b> {value = v};

// 3. computed: a native rewrite, written in C++ and registered by name (registerRewriteFunction)
Rewrite ScaleAttr(a: Attr) -> Attr;
Pattern => replace op<foo.a> {value = v: Attr} with op<foo.b> {value = ScaleAttr(v)};
```

A `pdl.attribute` holds an `mlir::Attribute`, so PDL can use any attribute, but only sources 2 and 3 are free of text. A constant
(source 1) is text in the MLIR syntax, a second language inside a string, and `mlir-pdll` parses it when it compiles the file. The
stock tool does that in a context with no dialect registered (`MLIRContext mlirContext;` in `mlir-pdll.cpp`), and its code generator
loads only the PDL dialect (`MLIRGen.cpp`). So a constant can only be a builtin attribute. I tried 20 with the stock tool:

**PDL: PDLL**
```pdll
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

So "can PDL use an arbitrary attribute?" has two answers. From the match, or from C++, yes. As a constant written in the pattern, only a
builtin attribute: an attribute of any other dialect (`arith`, `llvm`, `gpu`, ...) has to come from the matched op or from a native function.

`mlir-pdll` parses the string as a separate source, so a mistake is reported at a place inside the string (the string is the file
name), not in the `.pdll` file:

**PDL: the errors of `mlir-pdll`**
```
attr<"42 :: index">                 loc("42 :: index":1:5): error: expected non-function type
attr<"#llvm.linkage<external>">     loc("#llvm.linkage<external>":1:7): error: #"llvm"<"linkage<external>"> : 'none' attribute created with unregistered dialect. If this is intended, ...
type<"indx">                        loc("indx":1:1): error: expected non-function type
```

After `mlir-pdll` the string is gone: the PDL IR has a real attribute (`%4 = attribute = 2 : i64`, in 4).

In CREST an attribute is a Scheme expression that returns an `mlir::Attribute`, or a shorthand such as `(value : 42 :index)`. CREST can
write the same text, with `mlir::parseAttribute`, for an attribute that has no shorthand. This is the Ch6 lowering:

**CREST: the Ch6 lowering**
```scheme
llvm.func ()
  (sym_name : "printf" :string)
  (function_type : (mlir::TypeAttr::get fnty))
  (linkage : (mlir::parseAttribute "#llvm.linkage<external>"))
  (CConv : (mlir::parseAttribute "#llvm.cconv<ccc>"))
  { }
```

## 6. Features

Three things a pattern may or may not do.

### 6.1 Can a rewrite be used outside a pattern?

PDL: no. A rewrite exists only inside a pattern.

**PDL: the definition in MLIR's `PDLOps.td`**
```tablegen
def PDL_RewriteOp : PDL_Op<"rewrite", [
     Terminator, HasParent<"pdl::PatternOp">, NoTerminator, NoRegionArguments,
     SingleBlock, AttrSizedOperandSegments, ...
```

**PDL: PDLL**
```pdll
// A named rewrite is a function, but only the rewrite section of a pattern can call it
Rewrite BuildFooOp(value: Value) -> Op {
  return op<my_dialect.foo>(value);
}
Pattern {
  replace op<my_dialect.old_op>(input: Value) with BuildFooOp(input);
}
```

The PDLL manual says: "All PDLL rewrites must be defined within the `rewrite` section of the pattern". The code that runs a rewrite is
in `lib/Rewrite/ByteCode.h`, which is not an installed header.

CREST: yes. `begin-mlir-code` works wherever a builder is installed. This is the Toy front end, with no pattern anywhere:

**CREST: the Toy front end**
```scheme
(define (%%mlir-gen-literal expr)
  (let* ([loc   (%%loc (literal-expr:loc expr))]
         [dims  (literal-expr:dims expr)]
         [data  (%%collect-data expr)]
         [type  (mlir::RankedTensorType::get dims (mlir::Float64Type::get))]
         [attr  (mlir::DenseElementsAttr::get<f64> type data)])
    (begin-mlir-code
        r = toy.constant () (value : attr) :loc loc)))
```

And this is a dialect hook that MLIR calls when a fold returns an attribute (the struct case of Ch7 is left out):

**CREST: a dialect hook**
```scheme
(:materialize-constant (builder value type loc)
  (with-current-OpBuilder builder
    (mlir::Value::getDefiningOp
     (begin-mlir-code
         r = toy.constant () (value : value) :loc loc -> type))))
```

Outside a pattern you install the builder yourself with `(with-current-OpBuilder b ...)`, or you make one with
`(with-OpBuilder b (mlir::OpBuilder::atBlockEnd block) ...)`. With no builder, `begin-mlir-code` raises `no active builder` at its
first op.

### 6.2 Regions in a created op

PDL cannot add a region. `pdl.operation`, the op that creates an op, has these fields, and no region:

**PDL: the definition in MLIR's `PDLOps.td`**
```tablegen
let arguments = (ins OptionalAttr<StrAttr>:$opName,
                     Variadic<PDL_InstOrRangeOf<PDL_Value>>:$operandValues,
                     Variadic<PDL_Attribute>:$attributeValues,
                     StrArrayAttr:$attributeValueNames,
                     Variadic<PDL_InstOrRangeOf<PDL_Type>>:$typeValues);
```

No other op of the `pdl` dialect makes or moves a region (`pattern`, `operand`, `operands`, `attribute`, `type`, `types`,
`result`, `results`, `range`, `replace`, `erase`, `rewrite`, `apply_native_constraint`, `apply_native_rewrite`).

The pattern below does not add a region. It shows what happens when an op whose ODS has a region is created: PDLL accepts it, and
the new op has no body.

**PDL: PDLL**
```pdll
// my.loop has `region SizedRegion<1>:$body` in ODS. The new my.loop gets no body:
Pattern => replace op<my.loop>(x: Value) with op<my.loop>(x);
```

**PDL: the PDL IR that `mlir-pdll` writes from the PDLL above**
```mlir
%3 = operation "my.loop"(%0 : !pdl.value)      // no region: the bytecode builds an OperationState without one
```

Run in the Toy Ch5 build, with an `affine.for` that has all its attributes and no region, the verifier rejects it:

**PDL: PDLL**
```pdll
Pattern MakeLoop with benefit(10) => replace op<toy.print>(input: Value)
    with op<affine.for> {lowerBoundMap = attr<"affine_map<() -> (0)>">,
                         upperBoundMap = attr<"affine_map<() -> (4)>">,
                         step = attr<"1 : index">,
                         operandSegmentSizes = attr<"array<i32: 0, 0, 0>">};
```

**PDL: what `toyc-ch5` prints (exit status 4)**
```
print.toy:3:3: error: 'affine.for' op requires one region
print.toy:3:3: note: see current operation: "affine.for"() <{lowerBoundMap = affine_map<() -> (0)>, operandSegmentSizes = array<i32: 0, 0, 0>, step = 1 : index, upperBoundMap = affine_map<() -> (4)>}> : () -> ()
```

The way to get an op with a region in PDL is C++. A native rewrite creates the op and its body, and the pattern only calls it:

**PDL: PDLL**
```pdll
Rewrite BuildLoop(x: Value) -> Op;      // written in C++ and registered by name: it creates my.loop and fills in its body
Pattern => replace op<my.loop>(x: Value) with BuildLoop(x);
```

**PDL: the PDL IR that `mlir-pdll` writes from the PDLL above**
```mlir
%3 = apply_native_rewrite "BuildLoop"(%0 : !pdl.value) : !pdl.operation
```

CREST writes one brace for each region, `^label` for a block, block arguments (written, or a computed list), and `:move-region` to
keep an existing body:

**CREST**
```scheme
op = scf.if (%cond)
     { a = my.compute_a (%x) -> !i32
       scf.yield (%a) }
     { b = my.compute_b (%y) -> !i32
       scf.yield (%b) }
     -> !i32

func.func ()
  (sym_name : (mlir::Operation::getAttr op "sym_name"))
  (:move-region op)
```

Limit: CREST has no syntax yet to branch from one block to another (`cf.br () ^exit`).

### 6.3 Optional and variadic operands in a match

The op in ODS has a required, an optional and a variadic operand (the shape of `hip.dequantize_linear`):

**Both: the ODS definition of the op**
```tablegen
def DQOp : My_Op<"dq", [AttrSizedOperandSegments]> {
  let arguments = (ins AnyType:$x, Optional<AnyType>:$zp, Variadic<AnyType>:$rest);
  let results = (outs AnyType:$out);
}
```

In PDL the groups come from the ODS definition, so `mlir-pdll` must know the op:

**PDL: PDLL**
```pdll
op<my.dq>(x: Value, zp: ValueRange, rest: ValueRange)    // compiles: zp is a range of 0 or 1
op<my.dq>(x: Value, zp: Value,      rest: ValueRange)    // compiles: zp must have exactly one value
op<my.dq>(x: Value, rest: ValueRange)                    // error: invalid number of operand groups for `my.dq`; expected 3, but got 2
```

At run time the bytecode finds a group in `operandSegmentSizes` when the op has the trait `AttrSizedOperandSegments`, which only a
registered op has. Otherwise it takes the last group as the range. A group written as one `Value` must have exactly one value, or the
bytecode returns a null pointer (`executeGetOperandsResults` in `ByteCode.cpp`). `SameVariadicOperandSize` is not supported (a
`FIXME` in the same function).

In CREST `(:optional ...)` and `(:variadic ...)` go in the operand list. The op needs an `operandSegmentSizes` attribute, but it does
not need to be registered (the hip-fusion tests run with `-allow-unregistered-dialect`).

**CREST**
```scheme
%dq = hip.dequantize_linear (%ctx %x %scale (:optional %zp) %init)
:then-let ([zp (if (unbound-value? %zp) 0 (extract-zp %zp))])      ; absent: %zp is the absent value

%op = my.op (%x (:optional %y) (:variadic %z))                     ; required, optional, variadic; %z is a Scheme list
%op = my.op (%x (:optional %a %b) %y)                              ; two optional slots
```

## 7. Extensibility

How a user adds logic that the language does not have, shares parts between patterns, and goes beyond patterns.

**PDL: logic that PDLL cannot say is C++.** A native constraint or rewrite can carry its C++ body inside the `.pdll` file:

**PDL: PDLL, with C++ inside `[{ }]`**
```pdll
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

**PDL: what `mlir-pdll -x=cpp` writes (shortened)**
```cpp
static ::llvm::LogicalResult HasEvenKPDLFn(::mlir::PatternRewriter &rewriter, ::mlir::Operation * op) { ... }
static ::mlir::Operation * MakeDonePDLFn(::mlir::PatternRewriter &rewriter, ::mlir::Operation * op) { ... }
  ...
    registerConstraintFunction("HasEvenK", HasEvenKPDLFn);
    registerRewriteFunction("MakeDone", MakeDonePDLFn);
```

A function declared without a body (`Rewrite BuildLoop(x: Value) -> Op;`, or `convertValue` in the Ch5 experiment) is registered by the
C++ program under the same name (9 shows what a mismatch does). In both forms the logic is C++ and is compiled in the build of the
program, so a change needs a rebuild.

**PDL: sharing.** `Constraint` and `Rewrite` functions can be used by many patterns. A pattern cannot take a parameter, and PDLL has
no macro, so N similar patterns are written N times, or the `.pdll` is written by another program:

**PDL: PDLL**
```pdll
Pattern P(x: Attr) => replace op<demo.a> -> (t: Type) with op<demo.done> -> (t);   // error: expected `{` or `=>` to start pattern body
#define P(n) Pattern n => replace op<demo.a> -> (t: Type) with op<demo.done> -> (t);   // error: unknown directive `#define`
```

**CREST: any Scheme procedure, and macros.** A guard can call a procedure that the user defines, and a macro can define a family of
patterns. This library was run on three ops (`demo.a` with `k = 2`, `demo.a` with `k = 3`, `demo.b` with `k = 4`):

**CREST**
```scheme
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

**CREST: the result**
```mlir
%0 = "demo.done"() : () -> i32
%1 = "demo.a"() {k = 3 : i64} : () -> i32
%2 = "demo.done"() : () -> i32
```

**Beyond patterns.** PDL is a language for patterns. CREST is a language for the whole of an MLIR tool: `define-dialect` defines a
dialect with its ops, types and hooks (`docs/manual.md`, section 7), and a pass is a Scheme library with `define-pass-entry-point`
(section 6). The Toy dialect of this repository is written that way.

**The limit in CREST.** A C++ function that has no CREST binding needs one first: a binding is C++ (`lib/Bindings`), and Scheme calls it
(`docs/manual.md`, section 11).

## 8. Flexibility

What a pattern can do while it matches and while it rewrites.

| | PDL | CREST |
|---|---|---|
| A test on the matched IR | the checks of the matcher (operation name, operand and result counts, a type, an attribute value, equality); any other test is a native C++ constraint | any Scheme expression in `:where` |
| A value computed at match time | a native C++ constraint or rewrite | `:then-let`, with any Scheme expression |
| Which ops the rewrite creates | written out in the rewrite section; PDLL has no `if` and no `for` (`undefined reference to 'if'`) | decided by Scheme code: loops and `when` run inside the body of an op (the nested loops of 4.3) |
| Looking at it while it runs | in C++ | `display` in a guard prints |

MLIR's own PDLL documentation gives the reason for the first row: "the PDL IR abstraction only contains limited support for control
flow" (`mlir/docs/PDLL.md`).

The freedom has a price. A PDL matcher is made of known checks, so MLIR merges the checks of different patterns, and section 11
shows what that saves. A CREST guard is any code, so MLIR cannot merge it, and the patterns of one root op are tried in turn.

## 9. Static checks: which mistakes are caught, and when

What a name stands for is in section 5. So PDL catches a wrong kind when `mlir-pdll` compiles the file, and a wrong MLIR type only when the op is built and verified.
CREST catches a wrong kind when the op is built, and a wrong MLIR type in the same way as PDL.

**A wrong kind: PDL**
```pdll
op<arith.cmpi>(a, type<"i32">) {predicate = attr<"2 : i64">} -> (type<"i1">)
// mlir-pdll: error: unable to convert expression of type `Type` to the expected type of `ValueRange`
```

**A wrong kind: CREST**
```scheme
%c = arith.constant () (value : 42 :index) -> "not a type"
;; Scheme error: invalid foreign-procedure argument ("not a type")
```

**Three wrong MLIR types: PDL (a PDLL pattern that replaces the `toy.print` of `print.toy`)**
```pdll
op<arith.cmpi>(a, a) {predicate = attr<"2 : i64">} -> (type<"f32">)     // a is an i32 constant: the result must be i1
op<arith.cmpi>(a, b) {predicate = attr<"2 : i64">} -> (type<"i1">)      // a is an i32 constant, b an i64 one
op<arith.cmpi>(a, a) {predicate = attr<"2 : i64">} -> (type<"i1">)      // a is an f32 constant
```

**Three wrong MLIR types: CREST (then `(mlir::Operation::verify? module)`)**
```scheme
%r = arith.cmpi (%a %a) (predicate : 2 :i64) -> f32            ; a is an i32 constant
%r = arith.cmpi (%a %b) (predicate : 2 :i64) -> i1             ; a is an i32 constant, b an i64 one
%r = arith.cmpi (%a %a) (predicate : 2 :i64) -> i1             ; a is an f32 constant
```

Both compile or build. The verifier of MLIR then rejects each one, with the same three messages (here as `toyc-ch5` prints them,
exit status 4; `scheme-mlir` prints the same text and `verify?` returns `#f`):

```
error: 'arith.cmpi' op result #0 must be bool-like, but got 'f32'
error: 'arith.cmpi' op requires all operands to have the same type
error: 'arith.cmpi' op operand #0 must be signless-non-zero-bitwidth-integer-like, but got 'f32'
```

The location differs. The PDL error is at the Toy op that was replaced (`print.toy:3:3`). The CREST error is, by default, at the
line of the op-form in the `.sls` file (`loc("c1.sls":29:26)`); `:loc` overrides it.

Mistakes in names are caught by neither, as far as ops and attributes go. `mlir-pdll` compiled a misspelled attribute name on an op
that ODS defines, and an op name that does not exist in a dialect it knows, without a warning:

**PDL: PDLL**
```pdll
Pattern => replace op<my.loop>(x: Value) with op<my.loop>(x) {bogus = attr<"1 : i64">};   // compiles; my.loop has no `bogus`
Pattern => replace op<my.nonexistent>(x: Value) with x;                                  // compiles
Pattern => replace op<my.loop>(x: Value) with y;                                         // error: undefined reference to `y`
```

An unbound variable is caught by both, before any IR is processed: by `mlir-pdll` when it compiles, and by CREST when the library is
imported, with the file, line and column:

**CREST: what `crest-opt` prints for an unbound `zz` inside a pattern**
```
error: Failed to import Scheme library: passes/macro-demo2: Exception: attempt to reference unbound identifier zz at line 18, char 39 of ...
```

So the checks before a run are alike. PDL's happen when the program is built, and CREST's when it starts. PDL also checks the kind of
an expression (9, above) and the number of operand groups (6.3).

**Names that must match in PDL.** A native function declared in the `.pdll` without a body, such as `convertValue`, is registered by
C++ under a string. Nothing checks that the two agree before the pattern runs. This was tried in the Ch5 experiment: a `Rewrite
convertValu(v: Value) -> Value;` that C++ never registered made `toyc-ch5` abort at run time, exit status 134, with
`LLVM ERROR: SmallVector unable to grow`. Leaving `convertValue` out of the pattern gives `failed to legalize operation 'toy.print'`,
and forgetting `registerConversionPDLFunctions` was a segmentation fault (exit status 139). A misspelled name at a call, in the
`.pdll`, is caught by `mlir-pdll` (`undefined reference`).

**When CREST finds its mistakes.** At the first import of the library, not at build time: a pattern that is never run is not
checked until its library is loaded.

## 10. Usability

What a user does from an edit to a result, how errors are reported, and how a pattern that does not match is diagnosed.

### 10.1 From an edit to a result

**PDL.** `mlir-pdll -x=cpp` writes `ToyLowering.h.inc`, with the pattern as PDL IR text in a C++ string. The C++ build compiles it into
the program. At run time the generated constructor parses that text (`parseSourceString`), `FrozenRewritePatternSet` converts the
module to PDL interpreter IR (`convertPDLToPDLInterp`) and builds the bytecode (`PDLByteCode`), and the `pdl` and `pdl_interp`
dialects must be loaded for this. After an edit: run `mlir-pdll`, build, run.

**CREST.** In development mode the `.sls` files are loaded from `CREST_PATH` when the program starts. After an edit: run. In boot mode
the files are inside the binary, and a change needs a rebuild (`docs/manual.md`, section 10).

### 10.2 Where an error is reported

| | PDL | CREST |
|---|---|---|
| A mistake in the pattern text | `mlir-pdll`, at the line and column of the `.pdll` (`ToyLowering.pdll:25:36: error: invalid number of operand groups for 'toy.print'; expected 1, but got 2`) | the first import of the library, with the file, line and column of an unbound name (9) |
| A mistake in the text of an attribute or type | at a place inside the string, which is the "file" (5.1) | not applicable: an attribute is a Scheme expression |
| A wrong kind | `mlir-pdll`: `unable to convert expression of type 'Type' to the expected type of 'ValueRange'` | a Scheme error when the op is built: `invalid foreign-procedure argument ("not a type")` (9) |
| The verifier rejects a created op | at the op that was replaced (`print.toy:3:3`) | at the line of the op-form in the `.sls` (`loc("c1.sls":29:26)`); `:loc` overrides it (9) |

CREST's message for a wrong kind is the rougher of the two: it names a foreign-procedure argument, not the op-form.

### 10.3 A pattern should match and does not: what do you see?

The test is the `toy.print` pattern of Ch5, changed so that it cannot match, and run on `print.toy`. Both versions fail in the same
way, because the op stays illegal and the conversion reports it:

```
error: failed to legalize operation 'toy.print' that was explicitly marked illegal: "toy.print"(%5) : (tensor<2xf64>) -> ()
```

That message does not say which pattern was tried, or which check failed.

**CREST: the same pattern asking for a second operand, run with `CREST_DEBUG_MATCH=1`**
```scheme
(define-conversion-pattern (%%print-lower! op operands-ref rw tc)
  :if-match
    toy.print (%in %extra)
  :rewrite op :with
    toy.print (%in))
```
```
[warning] toy/ch5/lower-to-affine.sls:260:22: [%%print-lower!] :bind-argument-operand FAILED: (if (< 1 (crest::CArrayRef::size operands-ref)) ...
```

Each failed check is one line: the pattern, the file, line and column of the form, and the check that failed, written as the code
that ran. For an op that is not the expected one, and for a `:where` that is false, a second line shows the op it looked at. These two come
from the `hip-qadd-fusion` pattern (`samples/passes/hip-fusion/qadd.sls`), which has several ops and conditions:

```
[warning] samples/passes/hip-fusion/qadd.sls:83:7: [hip-qadd-fusion] :check-op FAILED: (and (string=? (mlir::Operation::getName (vector-ref all-operations 5)) "hip.add") ...)
[warning]   actual: %11 = "hip.sub"(%arg0, %7, %9, %10) : (!hip.context, tensor<1x128x32xf32>, ...) -> tensor<1x128x32xf32>
```
```
[warning] samples/passes/hip-fusion/qadd.sls:76:16: [hip-qadd-fusion] :check-where FAILED: (mlir::DenseElementsAttr::isSplat ...)
[warning]   actual: %0 = "hip.constant"() {value = dense<[2.500000e-01, 5.000000e-01]> : tensor<2xf32>} : () -> tensor<f32>
```

The variable is read on every run; no rebuild is needed. Every pattern prints, so a large pass prints many lines; filter by the pattern
name in brackets.

**PDL: the same pattern, with the operand required to be `f32` (the operand is `tensor<2xf64>`)**
```pdll
Pattern PrintOpLowering => replace op<toy.print>(input: Value<type<"f32">>)
                           with op<toy.print>(convertValue(input));
```

`mlir-pdll` accepts it, and `toyc-ch5` prints only the message above. The name `PrintOpLowering` is not in the output. A wrong
operand count is different: `mlir-pdll` itself refuses `op<toy.print>(a: Value, b: Value)` with
`error: invalid number of operand groups for 'toy.print'; expected 1, but got 2`, because it knows the op from ODS.

What PDL offers to find the failed check:

- **Read the matcher.** `mlir-pdll -x=mlir ToyLowering.pdll` writes the PDL IR, and `mlir-opt -convert-pdl-to-pdl-interp` turns it into the
  matcher that MLIR runs, one function for all the patterns. The line that fails here is visible in it:

  ```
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

  This shows what the matcher checks. It does not show which check failed for the op in your program: for that, work out the checks by
  hand against the op.
- **Trace the interpreter.** `ByteCode.cpp` logs each step (`Executing CheckOperationName`, `* Found`, `* Expected`) with `LDBG`,
  under the debug type `pdl-bytecode`. `LDBG` is compiled only when `NDEBUG` is not defined (`llvm/Support/DebugLog.h`), so the
  install used here, a release build, does not have it: `mlir-opt -debug-only=pdl-bytecode` answers `Unknown command line argument`.
  It needs an MLIR built with assertions. The log lines are steps of the bytecode; the `RecordMatch` step prints the benefit and the
  location, not the name of the pattern.

So the difference is in what is there when something goes wrong. A CREST pattern reports its own failed check, at its source
position, in an ordinary build, switched on by a variable. A PDL pattern is seen through the matcher it was converted to, and a
trace of that matcher needs a different build of MLIR.

CREST has one more tool, because a guard is Scheme: `(begin (display (list "k-even?" (even-k? op))) (newline) (even-k? op))` in a
`:where` printed `(k-even? #t)` or `(k-even? #f)` once for each op the pattern was tried on. `CREST_DEBUG_MATCH` is described in
`docs/manual.md`, section 8.

### 10.4 Editor support

MLIR installs `mlir-pdll-lsp-server` next to `mlir-pdll` (both are in `bin/` of the LLVM install used here). The PDLL design document gives
tooling as a reason for a custom language: "a very robust and modern toolset ... including code completion, signature help"
(`mlir/docs/PDLL.md`). This repository has no language server for CREST; its files are Scheme, and `scheme-format` (Emacs) is one of
its pre-commit hooks.

## 11. What many patterns cost (measured)

PDL merges the matchers of all its patterns into one tree. CREST makes one native pattern for each `define-rewrite-pattern`, and
MLIR finds the native patterns of an op by the op's name. These are the two ways to spend time, so each was measured with patterns
that do nothing but replace the op with a `demo.done` op.

What was run (`docs/examples/pdl-vs-crest-bench`):

- **Scenario 1: N patterns, N different root ops** (`demo.op0` ... `demo.opN`). Each op has one pattern.
- **Scenario 2: N patterns, one root op `demo.root`**, told apart by an attribute `k = 0 ... N-1`.
- **Input:** M ops, spread evenly over the patterns. Every run rewrote all M ops, in both systems (the program checks the count).
- **PDL:** the PDLL file is compiled by `mlir-pdll -x=mlir`; a small C++ program (`pdlbench.cpp`) loads that PDL IR, freezes the
  pattern set and calls `applyPatternsGreedily`. "Freeze" is the time to convert and build the bytecode.
- **CREST:** `crest-opt` with a pass that calls `apply-patterns`; the time is the whole process, including the start of Scheme and the
  load of the library.
- **Per op:** the slope of the time between M = 2000 and M = 8000, so the one-time costs drop out. The median of 3 runs.

**Time to match and rewrite one op, in microseconds**

| | N | PDL | CREST |
|---|---|---|---|
| Scenario 1 (different root ops) | 10 | 0.8 | 5.7 |
| | 100 | 1.0 | 3.2 |
| | 400 | 1.4 | 13.8 |
| Scenario 2 (one root op) | 10 | 0.8 | 9.9 |
| | 100 | 0.9 | 61.9 |
| | 400 | 0.9 | 295.5 |

In scenario 1 neither grows much with N: MLIR looks the patterns up by the root op's name, and CREST's patterns are found the same
way. In scenario 2 CREST grows with N, about 0.7 µs for each pattern that is tried and fails (62 µs for 100, 296 µs for 400), because
all N patterns have the same root op and each one is tried in turn. PDL stays at 0.9 µs: its matcher tests the op name once, reads the
attribute once, and picks the pattern with one `switch_attribute` (seen in the output of `mlir-opt -convert-pdl-to-pdl-interp`).

**One-time cost before the first op, in milliseconds (scenario 1, M = 200)**

| N | PDL: freeze | CREST: whole process |
|---|---|---|
| 1 pattern that never matches | 0.2 | 416 |
| 10 | 0.3 | 442 |
| 100 | 1.8 | 1052 |
| 400 | 6.8 | 5011 |

CREST's number includes about 0.4 s for the start of the process and the load of one pattern, and then about 11 ms for each more
pattern. It is paid at every run: for 400
patterns a second run, and a run with an empty `CREST_SCHEME_BINARY_DIR`, took the same 4.9 s, and no compiled file was written. The PDL number leaves out what came before the run: the C++ build of the program, `mlir-pdll`, and
the start of the process.

Read these with the limits in mind:

- The patterns are small and the same in shape; a real pattern does more work per op, in both systems.
- The ops are unregistered, in one input, on one machine; the two sides are timed by different harnesses, so compare the shape
  (how it grows with N), not the absolute numbers of one column with the other.
- Scenario 2 is the best case for PDL: the patterns differ only in one attribute value, which its matcher merges into one `switch`.
- The one-time cost of CREST was measured in development mode, the default, where the library is loaded from its source.

To repeat it: build `pdlbench` with the CMake file next to it (`-DMLIR_DIR=<llvm install>/lib/cmake/mlir`), then
`WORK=/tmp/bench PDLBENCH=<path to pdlbench> LLVM_INSTALL=<llvm install> CREST_BUILD_DIR=<crest build> python3 run.py 2 100`.

## 12. Dependencies and fit with MLIR

- **PDL code inside MLIR.** The pattern set, `PatternApplicator`, `FrozenRewritePatternSet` and the dialect conversion each have PDL
  code (`PatternMatch.h` holds a PDL member, a constructor, and `add` and `insert` overloads for it). It all sits behind
  `MLIR_ENABLE_PDL_IN_PATTERNMATCH`; with the option off the header has stub classes. The pattern is not a `ConversionPattern`
  (section 2).
- **An interpreter on both sides.** PDL runs its patterns in an interpreter: `ByteCode.cpp` holds the executor of the bytecode, and a
  program that uses PDL links `MLIRRewritePDL`, `MLIRPDLToPDLInterp` and the two PDL dialects. That interpreter is part of MLIR, so it
  adds no dependency to a program that already uses MLIR. CREST's interpreter is Chez Scheme, a dependency of its own, with a binding
  layer between Scheme and the C++ of MLIR.
- **The cost of that dependency is known to MLIR's authors.** The PDLL design document gives it as a reason not to embed the pattern
  language in another language: it "could also mean enforcing a new language dependency on the users of MLIR (many of which may not
  want/need such a dependency otherwise)" (`mlir/docs/PDLL.md`). That is what CREST asks of its users.
- **CREST uses public API only.** No change to MLIR was needed. The price is that CREST depends on the shape of the public
  `ConversionPattern`: the binding overrides the `ArrayRef<Value>` form, and MLIR also has a 1:N form, `ArrayRef<ValueRange>`
  (section 3).

## 13. Summary by dimension

Each row says what was found, with the section that shows it. No scores: the rows are not of equal weight, and which one matters
depends on the project.

| Dimension | PDL (PDLL) | CREST |
|---|---|---|
| **Syntax** | a new language, like neither C++ nor TableGen; attributes and types are text in strings (4) | Scheme; an op is written as a form, an attribute as a Scheme expression (4) |
| **Semantics** | a name has a kind, not an MLIR type; the pattern sees the original operands; attribute constants are builtin attributes only (5, 5.1) | any Scheme value; the converted operands arrive as an argument (5) |
| **Features** | no region in a created op (6.2); no rewrite outside a pattern (6.1); optional and variadic operands for a registered op (6.3) | regions with braces; a rewrite anywhere a builder is installed; optional and variadic operands, registered or not (6) |
| **Extensibility** | C++ for any logic, in the build of the program; shared parts are `Constraint` and `Rewrite` functions; no macro, no parameter for a pattern (7) | any Scheme procedure and macro; also dialects and passes (7) |
| **Flexibility** | the checks of the matcher; no `if` and no `for` (8) | any Scheme expression in a guard and in the rewrite (8) |
| **Static checks** | wrong kind, wrong operand count, unbound name; at build time. A misspelled op or attribute name is not caught (9) | an unbound name, at the first import. A misspelled op or attribute name is not caught (9) |
| **Usability: an edit** | `mlir-pdll`, build, run (10.1) | run, in development mode (10.1) |
| **Usability: errors** | at the `.pdll` line; inside the string for an attribute text (10.2) | at the `.sls` line; a wrong kind is a rough message (10.2) |
| **Usability: no match** | silent; read the matcher as IR; an interpreter trace needs MLIR built with assertions (10.3) | `CREST_DEBUG_MATCH=1` prints the failed check and the op (10.3) |
| **Usability: editor** | `mlir-pdll-lsp-server` (10.4) | none of its own (10.4) |
| **Scalability: one root op** | the matcher is merged; flat per op (11) | tried in turn; about 0.7 µs per pattern per op (11) |
| **Scalability: different root ops** | found by op name; flat per op (11) | found by op name; flat per op (11) |
| **Scalability: start-up** | milliseconds for the freeze (11) | seconds for 400 patterns, paid at every run (11) |
| **Dependencies** | none beyond MLIR; an interpreter inside MLIR (12) | Chez Scheme and a binding layer (12) |
| **Fit with the MLIR API** | PDL code in MLIR's pattern classes; not a `ConversionPattern` (2, 12) | public API only; a real `ConversionPattern` (3, 12) |
