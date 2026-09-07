"""Build a semantic code graph for a Python source tree using only ``ast``.

Two passes over every file:

1. **Collect** (:class:`_Collector`) creates nodes for modules, classes,
   functions/methods, attributes (class-level fields and ``self.x``
   assignments) and variables (module globals, parameters, locals), emits
   ``defines`` edges and fills the per-module import table.
2. **Resolve** (:class:`_Resolver`) walks expressions and emits ``calls``,
   ``inherits`` and ``references`` edges. Names are resolved through lexical
   scopes, the import table, ``self``/``cls``, ``super()`` and simple type
   annotations (``order: Order`` makes ``order.total`` resolve to
   ``Order.total``).

Resolution is best effort and needs no compiler or language server: whatever
cannot be tied to a node becomes an edge with ``resolved=False`` whose ``name``
is the text as written.
"""
from __future__ import annotations

import ast
import builtins
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .files import iter_python_files, read_text, relative_posix
from .model import Edge, Graph, Node

_BUILTIN_NAMES = frozenset(dir(builtins))
_SELF_NAMES = ("self", "cls")


@dataclass
class _ModuleInfo:
    """Parsed source file plus its module identity."""

    qualname: str
    file: str
    tree: ast.Module
    is_package: bool
    line_count: int


@dataclass
class _Tables:
    """Symbol tables shared by the two passes."""

    # scope qualname -> {simple name: qualname}
    bindings: dict[str, dict[str, str]] = field(default_factory=lambda: defaultdict(dict))
    # module qualname -> {local alias: imported qualname}
    imports: dict[str, dict[str, str]] = field(default_factory=lambda: defaultdict(dict))
    # variable/attribute qualname -> (annotation text, module qualname)
    annotations: dict[str, tuple[str, str]] = field(default_factory=dict)
    # function qualname -> (return annotation text, module qualname)
    returns: dict[str, tuple[str, str]] = field(default_factory=dict)
    # variable qualname -> ("name" | "call", text, scope qualname)
    assigned_from: dict[str, tuple[str, str, str]] = field(default_factory=dict)


def scoped_qualname(scope: Node, name: str) -> str:
    """Qualified name of ``name`` defined directly inside ``scope``.

    Mirrors Python's own ``__qualname__`` convention: things defined inside a
    function live under ``func.<locals>``.
    """
    if scope.is_callable:
        return f"{scope.qualname}.<locals>.{name}"
    return f"{scope.qualname}.{name}"


def _all_args(args: ast.arguments) -> list[ast.arg]:
    """Every parameter of a function in declaration order."""
    params = [*args.posonlyargs, *args.args]
    if args.vararg:
        params.append(args.vararg)
    params.extend(args.kwonlyargs)
    if args.kwarg:
        params.append(args.kwarg)
    return params


def _flatten_chain(expr: ast.expr) -> tuple[list[str], bool] | None:
    """Turn ``a.b.c`` into ``(["a", "b", "c"], False)``.

    A chain rooted at ``super()`` yields ``(["b", "c"], True)``. Anything more
    complex (calls, subscripts) returns ``None``.
    """
    parts: list[str] = []
    node = expr
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return parts[::-1], False
    is_super = (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "super"
        and parts
    )
    if is_super:
        return parts[::-1], True
    return None


def _short(text: str, limit: int = 60) -> str:
    """Truncate long expression text for edge names."""
    return text if len(text) <= limit else text[: limit - 3] + "..."


# ---------------------------------------------------------------------------
# Pass 1: definitions
# ---------------------------------------------------------------------------
class _Collector(ast.NodeVisitor):
    """Create nodes, ``defines`` edges, bindings and import tables."""

    def __init__(self, graph: Graph, tables: _Tables, info: _ModuleInfo) -> None:
        self.graph = graph
        self.tables = tables
        self.info = info
        module = Node(
            qualname=info.qualname,
            kind="module",
            name=info.qualname.rsplit(".", 1)[-1],
            file=info.file,
            line=1,
            end_line=max(1, info.line_count),
        )
        self.stack: list[Node] = [graph.add_node(module)]

    @property
    def scope(self) -> Node:
        return self.stack[-1]

    def _enclosing_class(self) -> Node | None:
        for node in reversed(self.stack):
            if node.kind == "class":
                return node
        return None

    def _define(self, name: str, kind: str, node: ast.AST, owner: Node | None = None) -> Node:
        """Create (or fetch) the node for ``name`` inside ``owner``."""
        owner = owner or self.scope
        qualname = scoped_qualname(owner, name)
        existing = self.graph.nodes.get(qualname)
        if existing is not None:
            return existing
        line = getattr(node, "lineno", owner.line)
        created = Node(
            qualname=qualname,
            kind=kind,
            name=name,
            file=self.info.file,
            line=line,
            end_line=getattr(node, "end_lineno", None) or line,
            parent=owner.qualname,
        )
        self.graph.add_node(created)
        self.graph.add_edge(Edge("defines", owner.qualname, qualname, name, self.info.file, line))
        self.tables.bindings[owner.qualname][name] = qualname
        return created

    # -- imports --------------------------------------------------------------
    def visit_Import(self, node: ast.Import) -> None:
        table = self.tables.imports[self.info.qualname]
        for alias in node.names:
            if alias.asname:
                table[alias.asname] = alias.name
            else:
                top = alias.name.split(".")[0]
                table[top] = top

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        base = self._relative_base(node.level, node.module)
        table = self.tables.imports[self.info.qualname]
        for alias in node.names:
            if alias.name == "*":
                continue
            table[alias.asname or alias.name] = f"{base}.{alias.name}" if base else alias.name

    def _relative_base(self, level: int, module: str | None) -> str:
        """Absolute module name for a (possibly relative) ``from`` import."""
        if level == 0:
            return module or ""
        package = self.info.qualname if self.info.is_package else self.info.qualname.rpartition(".")[0]
        for _ in range(level - 1):
            package = package.rpartition(".")[0]
        if module:
            return f"{package}.{module}" if package else module
        return package

    # -- definitions ------------------------------------------------------------
    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        cls = self._define(node.name, "class", node)
        self.stack.append(cls)
        for stmt in node.body:
            self.visit(stmt)
        self.stack.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node)

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        kind = "method" if self.scope.kind == "class" else "function"
        func = self._define(node.name, kind, node)
        if node.returns is not None:
            self.tables.returns[func.qualname] = (ast.unparse(node.returns), self.info.qualname)
        self.stack.append(func)
        for arg in _all_args(node.args):
            param = self._define(arg.arg, "variable", arg)
            if arg.annotation is not None:
                self.tables.annotations[param.qualname] = (ast.unparse(arg.annotation), self.info.qualname)
        for stmt in node.body:
            self.visit(stmt)
        self.stack.pop()

    # -- bindings ---------------------------------------------------------------
    def visit_Assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            self._bind(target, node.value)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        bound = self._bind(node.target, node.value)
        if bound is not None:
            self.tables.annotations.setdefault(
                bound.qualname, (ast.unparse(node.annotation), self.info.qualname)
            )

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        self._bind(node.target, None)

    def visit_For(self, node: ast.For) -> None:
        self._bind(node.target, None)
        for stmt in [*node.body, *node.orelse]:
            self.visit(stmt)

    def visit_AsyncFor(self, node: ast.AsyncFor) -> None:
        self.visit_For(node)  # type: ignore[arg-type]

    def visit_With(self, node: ast.With) -> None:
        for item in node.items:
            if item.optional_vars is not None:
                self._bind(item.optional_vars, None)
        for stmt in node.body:
            self.visit(stmt)

    def visit_AsyncWith(self, node: ast.AsyncWith) -> None:
        self.visit_With(node)  # type: ignore[arg-type]

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.name:
            self._define(node.name, "variable", node)
        for stmt in node.body:
            self.visit(stmt)

    def visit_NamedExpr(self, node: ast.NamedExpr) -> None:
        self._bind(node.target, node.value)

    def _bind(self, target: ast.expr, value: ast.expr | None) -> Node | None:
        """Create the node an assignment target introduces, if any."""
        bound: Node | None = None
        if isinstance(target, ast.Name):
            kind = "attribute" if self.scope.kind == "class" else "variable"
            bound = self._define(target.id, kind, target)
        elif isinstance(target, ast.Attribute):
            owner = self._enclosing_class()
            is_self = isinstance(target.value, ast.Name) and target.value.id in _SELF_NAMES
            if is_self and owner is not None and self.scope.kind == "method":
                bound = self._define(target.attr, "attribute", target, owner=owner)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for elt in target.elts:
                self._bind(elt, None)
        elif isinstance(target, ast.Starred):
            return self._bind(target.value, None)
        if bound is not None and value is not None:
            self._record_origin(bound, value)
        return bound

    def _record_origin(self, bound: Node, value: ast.expr) -> None:
        """Remember what a variable was assigned from, for type inference."""
        if isinstance(value, ast.Name):
            origin = ("name", value.id, self.scope.qualname)
        elif isinstance(value, ast.Call):
            origin = ("call", ast.unparse(value.func), self.scope.qualname)
        else:
            return
        self.tables.assigned_from.setdefault(bound.qualname, origin)


# ---------------------------------------------------------------------------
# Symbol resolution shared by pass 2 and the type inferencer
# ---------------------------------------------------------------------------
class _Symbols:
    """Scope-aware name, member and type lookups over the collected tables."""

    def __init__(self, graph: Graph, tables: _Tables) -> None:
        self.graph = graph
        self.tables = tables
        self._types: dict[str, str | None] = {}

    def module_of(self, scope: str) -> str:
        """Qualname of the module that contains ``scope``."""
        current = scope
        while current in self.graph.nodes and self.graph.nodes[current].kind != "module":
            current = self.graph.nodes[current].parent or ""
        return current

    def lookup_name(self, name: str, scope: str) -> str | None:
        """Resolve a bare name from ``scope`` outward (class scopes are skipped
        unless they are the starting scope, as in Python)."""
        current: str | None = scope
        first = True
        while current:
            node = self.graph.nodes.get(current)
            if node is None:
                break
            if node.kind != "class" or first:
                found = self.tables.bindings.get(current, {}).get(name)
                if found:
                    return found
            first = False
            current = node.parent
        return self.tables.imports.get(self.module_of(scope), {}).get(name)

    def member(self, owner: str, name: str) -> str | None:
        """Resolve ``owner.name`` where ``owner`` is a qualname."""
        node = self.graph.nodes.get(owner)
        if node is None:  # external module or object: keep the dotted path
            return f"{owner}.{name}"
        if node.kind == "module":
            found = self.graph.member(owner, name)
            if found is not None:
                return found.qualname
            return self.tables.imports.get(owner, {}).get(name)
        if node.kind == "class":
            found = self.graph.member(owner, name)
            return found.qualname if found else None
        if node.kind in ("variable", "attribute"):
            typ = self.type_of(owner)
            return self.member(typ, name) if typ else None
        return None

    def resolve_chain(self, parts: list[str], scope: str, is_super: bool = False) -> str | None:
        """Resolve a dotted chain from ``scope`` to a qualname (or None)."""
        enclosing = self._enclosing_class(scope)
        remaining = parts
        if is_super:
            if enclosing is None:
                return None
            current = self._super_member(enclosing, parts[0])
            remaining = parts[1:]
        elif parts[0] in _SELF_NAMES and enclosing is not None and self._inside_method(scope):
            current = enclosing
            remaining = parts[1:]
        else:
            current = self.lookup_name(parts[0], scope)
            remaining = parts[1:]
        for part in remaining:
            if current is None:
                return None
            current = self.member(current, part)
        return current

    def type_of(self, qualname: str) -> str | None:
        """Best-effort static class type of a variable or attribute."""
        if qualname in self._types:
            return self._types[qualname]
        self._types[qualname] = None  # guard against cycles
        result = self._infer_type(qualname)
        self._types[qualname] = result
        return result

    def class_from_annotation(self, text: str, scope: str) -> str | None:
        """Resolve an annotation like ``Order`` or ``pkg.Order`` to a class."""
        try:
            expr = ast.parse(text, mode="eval").body
        except SyntaxError:
            return None
        chain = _flatten_chain(expr)
        if chain is None or chain[1]:
            return None
        found = self.resolve_chain(chain[0], scope)
        node = self.graph.nodes.get(found) if found else None
        return found if node is not None and node.kind == "class" else None

    # -- internals ----------------------------------------------------------
    def _infer_type(self, qualname: str) -> str | None:
        annotation = self.tables.annotations.get(qualname)
        if annotation is not None:
            return self.class_from_annotation(*annotation)
        origin = self.tables.assigned_from.get(qualname)
        if origin is None:
            return None
        kind, text, scope = origin
        if kind == "name":
            source = self.lookup_name(text, scope)
            return self.type_of(source) if source else None
        try:
            expr = ast.parse(text, mode="eval").body
        except SyntaxError:
            return None
        chain = _flatten_chain(expr)
        if chain is None:
            return None
        callee = self.resolve_chain(chain[0], scope, chain[1])
        node = self.graph.nodes.get(callee) if callee else None
        if node is None:
            return None
        if node.kind == "class":
            return node.qualname
        if node.is_callable and node.qualname in self.tables.returns:
            return self.class_from_annotation(*self.tables.returns[node.qualname])
        return None

    def _enclosing_class(self, scope: str) -> str | None:
        current: str | None = scope
        while current and current in self.graph.nodes:
            if self.graph.nodes[current].kind == "class":
                return current
            current = self.graph.nodes[current].parent
        return None

    def _inside_method(self, scope: str) -> bool:
        current: str | None = scope
        while current and current in self.graph.nodes:
            node = self.graph.nodes[current]
            if node.kind == "method":
                return True
            if node.kind == "class":
                return False
            current = node.parent
        return False

    def _super_member(self, cls: str, name: str) -> str | None:
        for base in self.graph.ancestors(cls):
            found = self.graph.member(base, name)
            if found is not None:
                return found.qualname
        return None


# ---------------------------------------------------------------------------
# Pass 2: relations
# ---------------------------------------------------------------------------
class _Resolver(ast.NodeVisitor):
    """Emit ``calls``, ``inherits`` and ``references`` edges for one module."""

    def __init__(self, graph: Graph, info: _ModuleInfo, symbols: _Symbols) -> None:
        self.graph = graph
        self.info = info
        self.symbols = symbols
        self.stack: list[Node] = [graph.nodes[info.qualname]]
        self.comprehension_names: list[set[str]] = []

    @property
    def scope(self) -> Node:
        return self.stack[-1]

    # -- edge helpers -----------------------------------------------------------
    def _edge(self, kind: str, target: str | None, name: str, node: ast.AST, source: str | None = None) -> None:
        resolved = target is not None and target in self.graph.nodes
        self.graph.add_edge(
            Edge(
                kind=kind,
                source=source or self.scope.qualname,
                target=target if target is not None else f"?{name}",
                name=_short(name),
                file=self.info.file,
                line=getattr(node, "lineno", self.scope.line),
                resolved=resolved,
            )
        )

    def _resolve_expr(self, expr: ast.expr) -> str | None:
        chain = _flatten_chain(expr)
        if chain is None:
            return None
        parts, is_super = chain
        if not is_super and self._is_comprehension_local(parts[0]):
            return None
        return self.symbols.resolve_chain(parts, self.scope.qualname, is_super)

    def _is_comprehension_local(self, name: str) -> bool:
        return any(name in names for names in self.comprehension_names)

    def _is_unshadowed_builtin(self, name: str) -> bool:
        if name not in _BUILTIN_NAMES or self._is_comprehension_local(name):
            return False
        return self.symbols.lookup_name(name, self.scope.qualname) is None

    # -- scopes -----------------------------------------------------------------
    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        cls = self.graph.nodes[scoped_qualname(self.scope, node.name)]
        for base in node.bases:
            self._edge("inherits", self._resolve_expr(base), ast.unparse(base), base, source=cls.qualname)
        for keyword in node.keywords:
            self.visit(keyword.value)
        for decorator in node.decorator_list:
            self.visit(decorator)
        self.stack.append(cls)
        for stmt in node.body:
            self.visit(stmt)
        self.stack.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node)

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        func = self.graph.nodes[scoped_qualname(self.scope, node.name)]
        for decorator in node.decorator_list:
            self.visit(decorator)
        for default in [*node.args.defaults, *node.args.kw_defaults]:
            if default is not None:
                self.visit(default)
        for arg in _all_args(node.args):
            if arg.annotation is not None:
                self.visit(arg.annotation)
        if node.returns is not None:
            self.visit(node.returns)
        self.stack.append(func)
        for stmt in node.body:
            self.visit(stmt)
        self.stack.pop()

    def visit_Lambda(self, node: ast.Lambda) -> None:
        self.comprehension_names.append({arg.arg for arg in _all_args(node.args)})
        self.visit(node.body)
        self.comprehension_names.pop()

    def _visit_comprehension(self, node: ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp) -> None:
        names: set[str] = set()
        for gen in node.generators:
            names.update(n.id for n in ast.walk(gen.target) if isinstance(n, ast.Name))
        self.comprehension_names.append(names)
        self.generic_visit(node)
        self.comprehension_names.pop()

    visit_ListComp = _visit_comprehension
    visit_SetComp = _visit_comprehension
    visit_GeneratorExp = _visit_comprehension
    visit_DictComp = _visit_comprehension

    # -- imports ------------------------------------------------------------------
    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self._edge("references", alias.name, alias.name, node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        table = self.symbols.tables.imports.get(self.info.qualname, {})
        for alias in node.names:
            if alias.name == "*":
                continue
            target = table.get(alias.asname or alias.name)
            self._edge("references", target, alias.name, node)

    # -- expressions ----------------------------------------------------------------
    def visit_Call(self, node: ast.Call) -> None:
        chain = _flatten_chain(node.func)
        simple_builtin = isinstance(node.func, ast.Name) and self._is_unshadowed_builtin(node.func.id)
        if not simple_builtin:
            self._edge("calls", self._resolve_expr(node.func), ast.unparse(node.func), node)
        if chain is None:
            # ``make().x()`` / ``d[k]()``: the call edge already names the
            # callee, so only look inside its base expression.
            self.visit(node.func.value if isinstance(node.func, ast.Attribute) else node.func)
        for arg in node.args:
            self.visit(arg)
        for keyword in node.keywords:
            self.visit(keyword.value)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if _flatten_chain(node) is None:
            # e.g. ``payload["x"].total`` or ``make().total``: keep the text,
            # then look inside the base expression for further references.
            self._edge("references", None, ast.unparse(node), node)
            self.visit(node.value)
            return
        self._edge("references", self._resolve_expr(node), ast.unparse(node), node)

    def visit_Name(self, node: ast.Name) -> None:
        if not isinstance(node.ctx, ast.Load) or self._is_unshadowed_builtin(node.id):
            return
        self._edge("references", self._resolve_expr(node), node.id, node)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------
def module_name(root: Path, path: Path) -> str:
    """Dotted module name of ``path`` relative to ``root``.

    If ``root`` is itself a package (has ``__init__.py``) its name is used as
    the prefix, so ``sample_project/orders.py`` becomes ``sample_project.orders``.
    """
    base = root if root.is_dir() else root.parent
    parts = list(path.relative_to(base).with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    if (base / "__init__.py").exists():
        parts.insert(0, base.name)
    return ".".join(parts) or base.name


def parse_modules(root: Path) -> list[_ModuleInfo]:
    """Parse every Python file under ``root``; unparsable files are skipped."""
    infos: list[_ModuleInfo] = []
    for path in iter_python_files(root):
        source = read_text(path)
        try:
            tree = ast.parse(source, filename=str(path))
        except SyntaxError as exc:  # pragma: no cover - depends on input tree
            print(f"codegraph: skipping {path}: {exc}", file=sys.stderr)
            continue
        infos.append(
            _ModuleInfo(
                qualname=module_name(root, path),
                file=relative_posix(path, root),
                tree=tree,
                is_package=path.name == "__init__.py",
                line_count=source.count("\n") + 1,
            )
        )
    return infos


def build_graph(root: str | Path) -> Graph:
    """Parse ``root`` (a directory or a single file) and return its graph."""
    root_path = Path(root).resolve()
    infos = parse_modules(root_path)
    graph = Graph()
    tables = _Tables()
    for info in infos:
        _Collector(graph, tables, info).visit(info.tree)
    symbols = _Symbols(graph, tables)
    for info in infos:
        _Resolver(graph, info, symbols).visit(info.tree)
    return graph
