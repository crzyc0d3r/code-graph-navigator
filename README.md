# code-graph-navigator

A small, dependency-free demonstration of **why coding agents burn tokens
finding where a change belongs, and how a semantic code graph fixes it**.

An agent armed only with `grep` has to open every file that contains a word,
read enough context to decide whether each hit is the thing it was looking
for, and still misses the code that is structurally connected to its target
but shares no words with the query. `codegraph` parses a Python tree with the
standard-library `ast` module (no compiler, no language server, no index
server) and builds a graph whose nodes are modules, classes, functions,
methods, attributes and variables, and whose edges are `defines`, `calls`,
`inherits` and `references`. Every node and edge carries a file path and line
number, so a query result is directly a list of "open this file at this
line" instructions.

The repository contains:

* the `codegraph` package (builder, queries, text-search baseline, CLI),
* `sample_project/`, a seven-file toy checkout app engineered to trigger the
  three failure modes of text search,
* `tests/` exercising the graph on the sample project.

## The three failure modes of text search

| # | Failure mode | Example in `sample_project` | What the graph does instead |
|---|---|---|---|
| 1 | **One name, many irrelevant hits.** The word appears in docstrings, string literals, comments and unrelated code. | `total` appears 15 times in 3 files; only 5 of those lines involve the field `Order.total`. | `references` edges point at the resolved entity; docstrings and strings are never edges. |
| 2 | **Same name, different identity.** Two things share a name and text search fuses them. | `orders.process(order, gateway)` and `events.process(event)`; the field `Order.total` and three unrelated locals called `total`. | Each entity has a qualified name (`orders.Order.total` vs `orders.apply_discount.<locals>.total`); references are grouped by identity. |
| 3 | **Connected code that shares no words with the query.** Implementations of an interface, callbacks, aliased imports. | `SandboxStripeGateway` never mentions `PaymentGateway` (it inherits through `StripeGateway`); `PaypalGateway(Base)` imports the interface as `Base`; `send_receipt` is registered on an event bus and never called by name. | `inherits` edges are followed transitively and through aliases; `find_callers` returns nothing for the callback and points at the registration site instead. |

The `compare` command quantifies the difference. It runs a whole-word text
search and the graph query for the same name, then estimates how much source
an agent would have to read in each case: for text search, a 40-line window
around every hit (overlapping windows merged, characters / 4 = tokens); for
the graph, the exact definition spans and two lines around each use.

```text
$ python -m codegraph compare sample_project --name total
"total"                                  text search  code graph
matched lines / graph facts                       15          12
distinct identities                      1 (assumed)           4
facts on lines without the word  0 (by construction)           0
files to open                                      3           3
lines to read                                    119          29
estimated tokens to read                         981         277

graph facts:
  attribute sample_project.orders.Order.total  (orders.py:28)
      app.py:56                references order.total                  in main
      orders.py:33             references self.total                   in Order.add
      orders.py:42             references order.total                  in apply_discount
      orders.py:49             references order.total                  in process
  variable sample_project.orders.apply_discount.<locals>.total  (orders.py:42)
      orders.py:43             references total                        in apply_discount
      orders.py:44             references total                        in apply_discount
  variable sample_project.app.send_receipt.<locals>.total  (app.py:31)
      app.py:32                references total                        in send_receipt
  variable sample_project.events.process.<locals>.total  (events.py:42)
      events.py:43             references total                        in process
```

```text
$ python -m codegraph compare sample_project --name PaymentGateway
"PaymentGateway"                         text search  code graph
matched lines / graph facts                       12          14
distinct identities                      1 (assumed)           1
facts on lines without the word  0 (by construction)           2
files to open                                      5           5
lines to read                                    203         107
estimated tokens to read                       1,528         834

graph facts:
  class sample_project.gateway.PaymentGateway  (gateway.py:17)
      ...
      paypal_gateway.py:12     inherits   Base                         in PaypalGateway
      stripe_gateway.py:9      inherits   PaymentGateway               in StripeGateway
  implementation sample_project.paypal_gateway.PaypalGateway  (paypal_gateway.py:12, depth 1, inherits as 'Base')
  implementation sample_project.stripe_gateway.StripeGateway  (stripe_gateway.py:9, depth 1)
  implementation sample_project.stripe_gateway.SandboxStripeGateway  (stripe_gateway.py:27, depth 2)
```

The "facts on lines without the word" row is failure mode 3 made visible:
two of the three implementations live on lines that a search for
`PaymentGateway` can never match.

The effect grows with the code base. Running the tool on its own repository:

```text
$ python -m codegraph compare . --name name
"name"                                   text search  code graph
matched lines / graph facts                      138         104
distinct identities                      1 (assumed)          22
facts on lines without the word  0 (by construction)           0
files to open                                     14          11
lines to read                                  1,496         291
estimated tokens to read                      14,777       3,388
```

## Code map

```text
code-graph-navigator/
├── codegraph/
│   ├── __init__.py       # public API: build_graph, Graph, Node, Edge
│   ├── __main__.py       # `python -m codegraph`
│   ├── model.py          # Node / Edge dataclasses and the Graph container (dict adjacency,
│   │                     #   member lookup through base classes, JSON round trip)
│   ├── files.py          # discover .py files, relative paths, tolerant file reading
│   ├── builder.py        # two-pass AST analysis:
│   │                     #   _Collector  -> nodes, `defines` edges, bindings, import tables
│   │                     #   _Symbols    -> scope-aware name/member lookup + type inference
│   │                     #   _Resolver   -> `calls`, `inherits`, `references` edges
│   ├── queries.py        # find_definitions / find_references / find_callers /
│   │                     #   find_implementations / find_overrides / impact
│   ├── textsearch.py     # the baseline: grep-style hits + reading-cost (token) estimate
│   ├── compare.py        # runs both approaches for one name and renders the table
│   └── cli.py            # argparse front end: build | query | compare
├── sample_project/       # toy checkout app (see below)
│   ├── gateway.py        # PaymentGateway interface + Receipt
│   ├── stripe_gateway.py # StripeGateway(PaymentGateway), SandboxStripeGateway(StripeGateway)
│   ├── paypal_gateway.py # `from .gateway import PaymentGateway as Base`; PaypalGateway(Base)
│   ├── orders.py         # Order (field `total`), apply_discount (local `total`), process(order, gateway)
│   ├── events.py         # EventBus (invokes handlers by reference), process(event) (unrelated)
│   └── app.py            # wiring, send_receipt callback, another local `total`
├── tests/
│   ├── conftest.py       # builds the sample graph once per session
│   ├── test_builder.py   # node kinds, locations, inheritance, resolution rules, JSON round trip
│   ├── test_queries.py   # implementations, overrides, callers, impact, identities, callbacks
│   └── test_compare.py   # text vs graph cost, invisible facts, CLI smoke test
├── pytest.ini
├── requirements.txt      # pytest only; runtime is standard library
└── .gitignore
```

How the pieces fit: `cli.py` calls `builder.build_graph`, which parses every
file once and runs `_Collector` over all trees before `_Resolver` (so
cross-module names are known when references are resolved). `queries.py`
only reads the finished `Graph`. `compare.py` combines `queries` with
`textsearch` and turns both result sets into line ranges whose characters
are counted by `textsearch.reading_cost`.

```mermaid
flowchart LR
    SRC[".py files"] --> P["ast.parse (per file)"]
    P --> C["_Collector<br/>nodes, defines, bindings, imports"]
    C --> T["_Tables<br/>symbol tables"]
    T --> S["_Symbols<br/>scope lookup, member lookup,<br/>type inference"]
    P --> R["_Resolver<br/>calls / inherits / references"]
    S --> R
    C --> G[(Graph<br/>nodes + adjacency)]
    R --> G
    G --> Q["queries.py<br/>defs, refs, callers, impls,<br/>overrides, impact"]
    Q --> CLI["cli.py query"]
    SRC --> TS["textsearch.py<br/>grep + 40-line windows"]
    TS --> CMP["compare.py<br/>reading-cost table"]
    Q --> CMP
    CMP --> CLI2["cli.py compare"]
    G --> J["build --out graph.json"]
```

### How resolution works (best effort, no compiler)

* **Scopes** follow Python's rules: locals, then enclosing functions, then
  the module (class bodies are skipped from inside methods), then the
  module's import table (`from .gateway import PaymentGateway as Base` maps
  `Base` to `sample_project.gateway.PaymentGateway`).
* **`self.x` / `cls.x`** resolve against the enclosing class and its bases.
* **`super().m()`** resolves to the nearest base class defining `m`.
* **Types** come from annotations (`order: Order` makes `order.total`
  resolve to `Order.total`), constructor calls (`bus = EventBus()`), return
  annotations (`receipt = orders.process(...)` is a `Receipt`) and simple
  propagation (`self.gateway = gateway`).
* Anything else becomes an edge with `resolved=False` that keeps the text as
  written, so nothing is silently dropped.

## Running it

Requires Python 3.10+. There are no runtime dependencies; `pytest` is only
needed for the tests.

```bash
pip install -r requirements.txt

# 1. build: summary of what was extracted (optionally save as JSON)
python -m codegraph build sample_project
python -m codegraph build sample_project --out graph.json --dump

# 2. query
python -m codegraph query sample_project --defs process
python -m codegraph query sample_project --refs total
python -m codegraph query sample_project --impls PaymentGateway
python -m codegraph query sample_project --overrides charge
python -m codegraph query sample_project --callers sample_project.gateway.PaymentGateway.charge
python -m codegraph query sample_project --callers sample_project.app.send_receipt
python -m codegraph query sample_project --impact sample_project.stripe_gateway.StripeGateway.charge
python -m codegraph query sample_project --graph graph.json --impls PaymentGateway   # reuse a saved graph

# 3. compare text search with the graph
python -m codegraph compare sample_project --name total
python -m codegraph compare sample_project --name PaymentGateway
python -m codegraph compare . --name name --context 40

# the toy app itself
python -m sample_project.app --gateway paypal

# tests
python -m pytest -q
```

## Sample output

```text
$ python -m codegraph query sample_project --impls PaymentGateway
implementations of 'PaymentGateway' (3):
  depth 1  sample_project.paypal_gateway.PaypalGateway        paypal_gateway.py:12  (inherits as 'Base')
  depth 1  sample_project.stripe_gateway.StripeGateway        stripe_gateway.py:9
  depth 2  sample_project.stripe_gateway.SandboxStripeGateway stripe_gateway.py:27

$ python -m codegraph query sample_project --overrides charge
overrides of 'charge' (3):
  sample_project.paypal_gateway.PaypalGateway.charge paypal_gateway.py:20     overrides PaymentGateway.charge
  sample_project.stripe_gateway.StripeGateway.charge stripe_gateway.py:18     overrides PaymentGateway.charge
  sample_project.stripe_gateway.SandboxStripeGateway.charge stripe_gateway.py:36     overrides StripeGateway.charge

$ python -m codegraph query sample_project --impact sample_project.stripe_gateway.StripeGateway.charge
impact of changing 'sample_project.stripe_gateway.StripeGateway.charge' (4 transitive callers):
  depth 1  sample_project.orders.process                      orders.py:47             via gateway.charge at line 49
  depth 2  sample_project.app.checkout                        app.py:35                via orders.process at line 37
  depth 3  sample_project.app.main                            app.py:45                via checkout at line 57
  depth 4  sample_project.app                                 app.py:1                 via main at line 61

$ python -m codegraph query sample_project --callers sample_project.app.send_receipt
callers of 'sample_project.app.send_receipt' (0):
  no direct calls, but 1 reference(s) pass it around (callback?):
  app.py:52                  references send_receipt                   in main

$ python -m codegraph build sample_project
nodes.module              7
nodes.class               9
nodes.function            7
nodes.method             16
nodes.attribute          20
nodes.variable           55
edges.defines           107
edges.calls              38
edges.inherits            4
edges.references        138
edges.unresolved         44
```

Note that `impact` follows the override chain: `orders.process` calls
`gateway.charge` on the *interface* type, and the graph still reports it as
impacted by a change to the Stripe implementation. Pass `--no-dispatch` to
see only literal call edges.

## Limitations

* Python only, static analysis only. Dynamic dispatch through dictionaries
  (`GATEWAYS[kind]()`), `getattr`, decorators that rewrite functions, and
  monkey-patching are out of reach; such call sites appear as unresolved
  edges with their source text so they can still be searched.
* Type inference is intentionally shallow (annotations, constructor calls,
  return annotations, direct propagation). It does not understand generics,
  `Optional`, unions or container element types.
* The token estimate is a rule of thumb (characters / 4) meant to compare
  the two approaches, not to predict a specific tokenizer.

Related open-source projects that go much further in the same direction:
[tree-sitter](https://github.com/tree-sitter/tree-sitter) for fast multi-language
parsing, [Jedi](https://github.com/davidhalter/jedi) for Python static
analysis, and [Sourcegraph's SCIP](https://github.com/sourcegraph/scip) for a
production code-intelligence index format.
