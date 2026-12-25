"""Static AST analyzer for FastAPI routes, dependencies, and call graphs."""

from __future__ import annotations

import ast
import builtins
from collections import deque
from dataclasses import dataclass, field
import gc
import hashlib
from pathlib import Path
import re
from typing import Iterable

from atlas.models import (
    AnalysisStats,
    AnalysisSummary,
    AppHook,
    GraphEdge,
    GraphNode,
    RaisedError,
    RepoMetadata,
    RouteGraph,
    RouteParam,
    RouteSummary,
    SchemaField,
    SchemaModel,
    SourceLine,
    SourceSnippet,
)

HTTP_DECORATOR_METHODS = {
    "get": "GET",
    "post": "POST",
    "put": "PUT",
    "patch": "PATCH",
    "delete": "DELETE",
    "options": "OPTIONS",
    "head": "HEAD",
    "trace": "TRACE",
    "websocket": "WS",
}

_BUILTIN_NAMES = set(dir(builtins))

# Standard container/string methods on unresolved objects that add noise without control-flow value.
_PURE_STDLIB_METHODS = {
    "add",
    "append",
    "clear",
    "copy",
    "count",
    "decode",
    "discard",
    "encode",
    "endswith",
    "extend",
    "format",
    "get",
    "index",
    "insert",
    "isalnum",
    "isalpha",
    "isdigit",
    "islower",
    "isoformat",
    "isupper",
    "items",
    "join",
    "keys",
    "lower",
    "lstrip",
    "pop",
    "remove",
    "replace",
    "reverse",
    "rsplit",
    "rstrip",
    "setdefault",
    "sort",
    "split",
    "splitlines",
    "startswith",
    "strip",
    "title",
    "update",
    "upper",
    "values",
}

_DEPENDS_NAMES = {"Depends", "Security"}

_PARAM_SOURCE_CALLS = {
    "Path": "path",
    "Query": "query",
    "Header": "header",
    "Cookie": "cookie",
    "Body": "body",
    "Form": "form",
    "File": "file",
}


def _param_source_from_marker(expr: ast.expr) -> str | None:
    if isinstance(expr, ast.Call):
        dotted = _dotted_name(expr.func)
        if dotted:
            return _PARAM_SOURCE_CALLS.get(dotted.rsplit(".", 1)[-1])
    return None


@dataclass
class FunctionRecord:
    qualname: str
    name: str
    module: str
    file: str
    line: int
    end_line: int
    node: ast.FunctionDef | ast.AsyncFunctionDef
    class_qualname: str | None = None
    return_annotation: str | None = None


@dataclass
class ClassRecord:
    qualname: str
    name: str
    module: str
    file: str
    line: int
    end_line: int
    node: ast.ClassDef
    methods: dict[str, FunctionRecord] = field(default_factory=dict)
    class_str_attrs: dict[str, str] = field(default_factory=dict)
    base_names: list[str] = field(default_factory=list)


@dataclass
class RouterDef:
    module: str
    var_name: str
    file: str
    line: int
    prefix: str = ""
    prefix_expr: ast.expr | None = None
    tags: list[str] = field(default_factory=list)
    dependencies: list[tuple[str, ast.expr, int]] = field(default_factory=list)


@dataclass
class IncludeRouterCall:
    module: str
    parent_var: str
    router_expr: ast.expr
    file: str
    line: int
    prefix: str = ""
    prefix_expr: ast.expr | None = None
    scope_var_types: dict[str, str] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    dependencies: list[tuple[str, ast.expr, int]] = field(default_factory=list)
    scope_imports: dict[str, str] = field(default_factory=dict)
    in_function: bool = False


@dataclass
class RouteDecoratorHit:
    module: str
    file: str
    target_var: str
    methods: list[str]
    local_path: str
    decorator_line: int
    tags: list[str]
    dependencies: list[tuple[str, ast.expr, int]]
    handler: FunctionRecord
    response_model: str | None = None
    response_class: str | None = None
    status_code: str | None = None
    explicit_summary: str | None = None
    deprecated: bool = False
    framework: str = "fastapi"
    path_expr: ast.expr | None = None
    known_target: bool = True


@dataclass
class PendingApiRouteCall:
    module: str
    file: str
    target_var: str
    path_expr: ast.expr | None
    endpoint_expr: ast.expr | None
    methods: list[str]
    tags: list[str]
    dependencies: list[tuple[str, ast.expr, int]]
    line: int
    local_funcs: dict[str, FunctionRecord] = field(default_factory=dict)
    response_model: str | None = None
    response_class: str | None = None
    status_code: str | None = None
    explicit_summary: str | None = None
    deprecated: bool = False
    framework: str = "fastapi"


@dataclass
class ModuleIndex:
    file: str
    module: str
    source: str
    lines: list[str]
    tree: ast.Module
    imports: dict[str, str] = field(default_factory=dict)
    star_imports: list[str] = field(default_factory=list)
    string_consts: dict[str, str] = field(default_factory=dict)
    instance_types: dict[str, str] = field(default_factory=dict)
    annotated_aliases: dict[str, ast.expr] = field(default_factory=dict)
    functions: dict[str, FunctionRecord] = field(default_factory=dict)
    classes: dict[str, ClassRecord] = field(default_factory=dict)
    fastapi_vars: set[str] = field(default_factory=set)
    flask_vars: set[str] = field(default_factory=set)
    blueprint_vars: set[str] = field(default_factory=set)
    app_deps: dict[str, list[tuple[str, ast.expr, int]]] = field(default_factory=dict)
    router_vars: dict[str, RouterDef] = field(default_factory=dict)
    include_calls: list[IncludeRouterCall] = field(default_factory=list)
    api_route_calls: list[PendingApiRouteCall] = field(default_factory=list)
    route_hits: list[RouteDecoratorHit] = field(default_factory=list)
    # `router = UserAPIRouter(...)` style assignments, resolved once every class is indexed.
    custom_router_assigns: list[tuple[str, ast.Call, int]] = field(default_factory=list)
    before_request_hooks: list[tuple[str, str, FunctionRecord]] = field(default_factory=list)


@dataclass
class RouteEntry:
    summary: RouteSummary
    handler: FunctionRecord
    dependencies: list[tuple[str, ast.expr, int]]


def _short_id(raw: str) -> str:
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


_DRF_GENERIC_VIEW_ACTIONS: dict[str, list[tuple[str, str]]] = {
    # Django's own generic views answer these verbs without defining them in the repo.
    "TemplateView": [("GET", "get")],
    "RedirectView": [("GET", "get")],
    "ListView": [("GET", "get")],
    "DetailView": [("GET", "get")],
    "FormView": [("GET", "get"), ("POST", "post")],
    "CreateView": [("GET", "get"), ("POST", "post")],
    "UpdateView": [("GET", "get"), ("POST", "post")],
    "DeleteView": [("GET", "get"), ("POST", "post")],
    "ListAPIView": [("GET", "list")],
    "CreateAPIView": [("POST", "create")],
    "RetrieveAPIView": [("GET", "retrieve")],
    "UpdateAPIView": [("PUT", "update"), ("PATCH", "partial_update")],
    "DestroyAPIView": [("DELETE", "destroy")],
    "ListCreateAPIView": [("GET", "list"), ("POST", "create")],
    "RetrieveUpdateAPIView": [
        ("GET", "retrieve"),
        ("PUT", "update"),
        ("PATCH", "partial_update"),
    ],
    "RetrieveDestroyAPIView": [("GET", "retrieve"), ("DELETE", "destroy")],
    "RetrieveUpdateDestroyAPIView": [
        ("GET", "retrieve"),
        ("PUT", "update"),
        ("PATCH", "partial_update"),
        ("DELETE", "destroy"),
    ],
}


# Actions that DRF viewset bases and mixins provide when the repo does not override them.
_DRF_INHERITED_ACTIONS: dict[str, tuple[str, ...]] = {
    "ModelViewSet": (
        "list",
        "create",
        "retrieve",
        "update",
        "partial_update",
        "destroy",
    ),
    "ReadOnlyModelViewSet": ("list", "retrieve"),
    "ListModelMixin": ("list",),
    "CreateModelMixin": ("create",),
    "RetrieveModelMixin": ("retrieve",),
    "UpdateModelMixin": ("update", "partial_update"),
    "DestroyModelMixin": ("destroy",),
}


def _clean_django_pattern(raw_pattern: str, is_regex: bool) -> str:
    """Drop regex anchors so patterns can be joined the way Django concatenates them."""
    if not is_regex:
        return raw_pattern
    cleaned = raw_pattern.removeprefix("^")
    cleaned = cleaned.removesuffix("\\Z").removesuffix("$")
    if cleaned.endswith("/?"):
        cleaned = cleaned[:-1]
    return re.sub(r"\\([./-])", r"\1", cleaned)


def _extract_django_fbv_methods(fn: FunctionRecord, mod: ModuleIndex) -> list[str]:
    methods: list[str] = []
    for dec in fn.node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        dotted = _dotted_name(target)
        if not dotted:
            continue
        leaf = dotted.rsplit(".", 1)[-1]
        if leaf == "require_GET":
            methods.append("GET")
        elif leaf == "require_POST":
            methods.append("POST")
        elif leaf == "require_safe":
            methods.extend(["GET", "HEAD"])
        elif leaf in ("api_view", "require_http_methods") and isinstance(dec, ast.Call):
            raw_list = dec.args[0] if dec.args else None
            if raw_list is None:
                for kw in dec.keywords:
                    if kw.arg == "http_method_names" or kw.arg == "request_method_list":
                        raw_list = kw.value
                        break
            if raw_list is not None:
                for item in _eval_str_list(raw_list, mod.string_consts):
                    upper = item.upper().strip()
                    if upper:
                        methods.append(upper)
    if not methods:
        return ["ANY"]
    return list(dict.fromkeys(methods))


_DJANGO_HTTP_VERBS = ("get", "post", "put", "patch", "delete", "head", "options")

_DRF_VIEWSET_ACTIONS = (
    ("list", "GET", False),
    ("create", "POST", False),
    ("retrieve", "GET", True),
    ("update", "PUT", True),
    ("partial_update", "PATCH", True),
    ("destroy", "DELETE", True),
)


def _extract_drf_router_registrations(
    mod: ModuleIndex,
) -> dict[str, list[tuple[str, ast.expr, int]]]:
    regs: dict[str, list[tuple[str, ast.expr, int]]] = {}
    statements = list(_iter_body_statements(mod.tree.body))
    for stmt in statements:
        if (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
            and isinstance(stmt.value, ast.Call)
        ):
            # Covers DefaultRouter, SimpleRouter and project subclasses of them.
            dotted = _dotted_name(stmt.value.func)
            if dotted and dotted.endswith("Router") and not dotted.endswith("APIRouter"):
                regs.setdefault(stmt.targets[0].id, [])
    for stmt in statements:
        if not (
            isinstance(stmt, ast.Expr)
            and isinstance(stmt.value, ast.Call)
            and isinstance(stmt.value.func, ast.Attribute)
            and stmt.value.func.attr == "register"
            and isinstance(stmt.value.func.value, ast.Name)
            and stmt.value.func.value.id in regs
        ):
            continue
        call = stmt.value
        kwargs = {kw.arg: kw.value for kw in call.keywords}
        prefix_expr = call.args[0] if call.args else kwargs.get("prefix")
        viewset_expr = call.args[1] if len(call.args) > 1 else kwargs.get("viewset")
        if prefix_expr is None or viewset_expr is None:
            continue
        prefix = _eval_str_expr(prefix_expr, mod.string_consts)
        if prefix is not None:
            regs[call.func.value.id].append((prefix, viewset_expr, stmt.lineno))
    return regs


def _collect_url_lists(mod: ModuleIndex) -> dict[str, list[ast.expr]]:
    """Map each module-level list variable to the expressions that make it up."""
    lists: dict[str, list[ast.expr]] = {}
    for stmt in _iter_body_statements(mod.tree.body):
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            target, value = stmt.targets[0], stmt.value
        elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
            target, value = stmt.target, stmt.value
        elif isinstance(stmt, ast.AugAssign) and isinstance(stmt.op, ast.Add):
            target, value = stmt.target, stmt.value
        elif (
            isinstance(stmt, ast.Expr)
            and isinstance(stmt.value, ast.Call)
            and isinstance(stmt.value.func, ast.Attribute)
            and stmt.value.func.attr in ("append", "extend")
            and stmt.value.args
        ):
            target, value = stmt.value.func.value, stmt.value.args[0]
            if stmt.value.func.attr == "append":
                value = ast.List(elts=[value])
        else:
            continue
        if isinstance(target, ast.Name) and isinstance(
            value, (ast.List, ast.Tuple, ast.BinOp, ast.Call, ast.Attribute, ast.Name)
        ):
            lists.setdefault(target.id, []).append(value)
    return lists


def _drf_router_trailing_slash(mod: ModuleIndex, router_name: str) -> str:
    for value in _collect_url_lists(mod).get(router_name, []):
        for kw in value.keywords if isinstance(value, ast.Call) else []:
            if kw.arg == "trailing_slash" and isinstance(kw.value, ast.Constant):
                return "/" if kw.value.value else ""
    return "/"


def _extract_drf_action_decorator(
    fn: FunctionRecord, mod: ModuleIndex
) -> tuple[bool, list[str], str] | None:
    for dec in fn.node.decorator_list:
        if not isinstance(dec, ast.Call):
            continue
        dotted = _dotted_name(dec.func)
        if not dotted or dotted.rsplit(".", 1)[-1] != "action":
            continue
        detail = False
        methods: list[str] = []
        url_path = fn.name
        for kw in dec.keywords:
            if kw.arg == "detail" and isinstance(kw.value, ast.Constant):
                detail = bool(kw.value.value)
            elif kw.arg == "methods":
                methods = [
                    m.upper().strip()
                    for m in _eval_str_list(kw.value, mod.string_consts)
                    if m.strip()
                ]
            elif kw.arg == "url_path":
                up = _eval_str_expr(kw.value, mod.string_consts)
                if up is not None:
                    url_path = up
        if not methods:
            methods = ["GET"]
        return detail, list(dict.fromkeys(methods)), url_path.strip("/")
    return None


_GUARD_DECORATOR_RE = re.compile(
    r"(auth|login|jwt|token|permission|admin|role|scope|api_?key|require[sd]?_user|protected)",
    re.IGNORECASE,
)

_DJANGO_AUTH_DECORATORS = {
    "login_required",
    "permission_required",
    "permission_classes",
    "authentication_classes",
}

_DJANGO_RAISED_ERRORS = {
    "Http404": "404",
    "PermissionDenied": "403",
    "NotFound": "404",
    "AuthenticationFailed": "401",
    "NotAuthenticated": "401",
    "ValidationError": "400",
    "ParseError": "400",
}


def join_paths(parts: Iterable[str]) -> str:
    """Join prefixes and a local path, keeping a trailing slash when the route declares one."""
    joined = ""
    for part in parts:
        if part:
            joined = joined.rstrip("/") + "/" + part.lstrip("/")
    return re.sub(r"/{2,}", "/", joined) or "/"


def _dotted_name(expr: ast.expr) -> str | None:
    parts: list[str] = []
    cur: ast.expr = expr
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
        return ".".join(reversed(parts))
    return None


def _is_pure_literal_receiver(expr: ast.expr) -> bool:
    if isinstance(
        expr,
        (ast.Constant, ast.JoinedStr, ast.List, ast.Dict, ast.Set, ast.Tuple),
    ):
        return True
    if (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Attribute)
        and expr.func.attr in _PURE_STDLIB_METHODS
    ):
        return _is_pure_literal_receiver(expr.func.value)
    return False


def _is_none_expr(expr: ast.expr) -> bool:
    return isinstance(expr, ast.Constant) and expr.value is None


def _unwrap_optional_annotation(expr: ast.expr) -> ast.expr:
    """Unwrap `Optional[T]`, `Union[T, None]`, and `T | None` to `T`."""
    cur = expr
    for _ in range(4):
        if isinstance(cur, ast.BinOp) and isinstance(cur.op, ast.BitOr):
            parts: list[ast.expr] = []
            stack: list[ast.expr] = [cur]
            while stack:
                node = stack.pop()
                if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
                    stack.append(node.right)
                    stack.append(node.left)
                elif not _is_none_expr(node):
                    parts.append(node)
            if len(parts) == 1:
                cur = parts[0]
                continue
            return cur
        if isinstance(cur, ast.Subscript):
            base = _dotted_name(cur.value)
            leaf = base.split(".")[-1] if base else ""
            if leaf == "Optional":
                cur = cur.slice
                continue
            if leaf == "Union" and isinstance(cur.slice, ast.Tuple):
                non_none = [e for e in cur.slice.elts if not _is_none_expr(e)]
                if len(non_none) == 1:
                    cur = non_none[0]
                    continue
        return cur
    return cur


def _expr_label(expr: ast.expr) -> str:
    dotted = _dotted_name(expr)
    if dotted:
        return dotted
    try:
        text = ast.unparse(expr)
    except Exception:
        return "<expr>"
    return text if len(text) <= 48 else text[:45] + "..."


def _eval_str_expr(expr: ast.expr, string_consts: dict[str, str]) -> str | None:
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return expr.value
    if isinstance(expr, ast.Name) and expr.id in string_consts:
        return string_consts[expr.id]
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        left = _eval_str_expr(expr.left, string_consts)
        right = _eval_str_expr(expr.right, string_consts)
        if left is not None and right is not None:
            return left + right
    if isinstance(expr, ast.JoinedStr):
        parts: list[str] = []
        for part in expr.values:
            if isinstance(part, ast.Constant) and isinstance(part.value, str):
                parts.append(part.value)
            elif (
                isinstance(part, ast.FormattedValue)
                and part.format_spec is None
                and part.conversion == -1
            ):
                val = _eval_str_expr(part.value, string_consts)
                if val is None:
                    return None
                parts.append(val)
            else:
                return None
        return "".join(parts)
    return None


def _eval_str_list(expr: ast.expr, string_consts: dict[str, str]) -> list[str]:
    if not isinstance(expr, (ast.List, ast.Tuple, ast.Set)):
        return []
    result: list[str] = []
    for item in expr.elts:
        val = _eval_str_expr(item, string_consts)
        if val is not None:
            result.append(val)
    return result


def _is_depends_call(expr: ast.expr, mod: ModuleIndex) -> ast.Call | None:
    if not isinstance(expr, ast.Call):
        return None
    dotted = _dotted_name(expr.func)
    if not dotted:
        return None
    leaf = dotted.split(".")[-1]
    if leaf not in _DEPENDS_NAMES:
        return None
    if dotted in _DEPENDS_NAMES:
        return expr
    resolved = mod.imports.get(dotted.split(".")[0], "")
    if resolved.startswith("fastapi"):
        return expr
    return expr


def _extract_depends_from_list(
    expr: ast.expr, mod: ModuleIndex
) -> list[tuple[str, ast.expr, int]]:
    deps: list[tuple[str, ast.expr, int]] = []
    if not isinstance(expr, (ast.List, ast.Tuple)):
        return deps
    for item in expr.elts:
        call = _is_depends_call(item, mod)
        if call is None:
            continue
        dep_expr: ast.expr | None = None
        if call.args:
            dep_expr = call.args[0]
        else:
            for kw in call.keywords:
                if kw.arg == "dependency":
                    dep_expr = kw.value
                    break
        if dep_expr is not None:
            deps.append((mod.module, dep_expr, getattr(call, "lineno", 1)))
    return deps


def _detect_package_roots(files: dict[str, str]) -> list[str]:
    dirs_with_init: set[str] = set()
    for path in files:
        p = Path(path)
        if p.name == "__init__.py" and len(p.parts) >= 2:
            dirs_with_init.add("/".join(p.parts[:-1]))

    roots: list[str] = [""]
    for pkg_dir in sorted(dirs_with_init):
        parent = "/".join(pkg_dir.split("/")[:-1])
        if parent and parent not in dirs_with_init and parent not in roots:
            roots.append(parent)
    return roots


def _module_names_for_file(rel_path: str, package_roots: list[str]) -> list[str]:
    candidates: list[str] = []
    for root in package_roots:
        sub = rel_path
        if root:
            prefix = root + "/"
            if not rel_path.startswith(prefix):
                continue
            sub = rel_path[len(prefix) :]
        if sub.endswith("/__init__.py"):
            mod = sub[: -len("/__init__.py")].replace("/", ".")
        elif sub == "__init__.py":
            continue
        else:
            mod = sub[: -len(".py")].replace("/", ".")
        if mod and mod not in candidates:
            candidates.append(mod)
    if not candidates:
        candidates.append(rel_path[: -len(".py")].replace("/", "."))
    # Prefer shortest (most canonical) module name first.
    candidates.sort(key=lambda m: (m.count("."), len(m)))
    return candidates


def _resolve_relative_import(
    current_module: str, file_path: str, level: int, target_module: str | None
) -> str:
    if level == 0:
        return target_module or ""
    if file_path.endswith("/__init__.py") or file_path == "__init__.py":
        pkg_parts = current_module.split(".") if current_module else []
    else:
        pkg_parts = current_module.split(".")[:-1]
    up = level - 1
    if up > len(pkg_parts):
        base_parts: list[str] = []
    else:
        base_parts = pkg_parts[: len(pkg_parts) - up]
    if target_module:
        base_parts.extend(target_module.split("."))
    return ".".join(p for p in base_parts if p)


_BARE_EXCEPT_TUPLE_RE = re.compile(
    r"^(\s*except\*?\s+)([A-Za-z_][\w.]*(?:\s*,\s*[A-Za-z_][\w.]*)+)\s*:", re.MULTILINE
)


_LAZY_IMPORT_RE = re.compile(r"^(\s*)lazy\s+((?:from|import)\s)", re.MULTILINE)


def _parse_source(source: str, filename: str) -> ast.Module:
    """Parse a file, accepting newer syntax than this interpreter has.

    Covers `except A, B:` (Python 3.14) and `lazy import` (3.15), without moving any line.
    """
    try:
        return ast.parse(source, filename=filename)
    except SyntaxError:
        rewritten = _BARE_EXCEPT_TUPLE_RE.sub(r"\1(\2):", source)
        rewritten = _LAZY_IMPORT_RE.sub(r"\1\2", rewritten)
        if rewritten == source:
            raise
        return ast.parse(rewritten, filename=filename)


def _collect_scope_imports(
    body: list[ast.stmt], module: str, file: str
) -> dict[str, str]:
    """Imports made inside a function body, e.g. blueprints imported in `create_app`."""
    imports: dict[str, str] = {}
    for stmt in _iter_body_statements(body):
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            _add_import(stmt, module, file, imports)
    return imports


def _add_import(
    stmt: ast.Import | ast.ImportFrom, module: str, file: str, imports: dict[str, str]
) -> None:
    if isinstance(stmt, ast.Import):
        for alias in stmt.names:
            local = alias.asname or alias.name.split(".")[0]
            imports[local] = alias.name if alias.asname else local
        return
    base = _resolve_relative_import(module, file, stmt.level, stmt.module)
    for alias in stmt.names:
        if alias.name != "*":
            imports[alias.asname or alias.name] = (
                f"{base}.{alias.name}" if base else alias.name
            )


def _iter_body_statements(body: list[ast.stmt]) -> Iterable[ast.stmt]:
    """Yield statements in source order, skipping nested def/class bodies."""
    for stmt in body:
        yield stmt
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(stmt, ast.If):
            yield from _iter_body_statements(stmt.body)
            yield from _iter_body_statements(stmt.orelse)
        elif isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
            yield from _iter_body_statements(stmt.body)
            yield from _iter_body_statements(stmt.orelse)
        elif isinstance(stmt, (ast.With, ast.AsyncWith)):
            yield from _iter_body_statements(stmt.body)
        elif isinstance(stmt, ast.Try):
            yield from _iter_body_statements(stmt.body)
            for handler in stmt.handlers:
                yield from _iter_body_statements(handler.body)
            yield from _iter_body_statements(stmt.orelse)
            yield from _iter_body_statements(stmt.finalbody)
        elif hasattr(ast, "Match") and isinstance(stmt, ast.Match):
            for case in stmt.cases:
                yield from _iter_body_statements(case.body)


def _iter_expr_calls_in_order(node: ast.AST) -> list[ast.Call]:
    """Collect Call nodes inside an expression/statement without descending into nested defs/lambdas."""
    calls: list[ast.Call] = []

    def visit(cur: ast.AST) -> None:
        if isinstance(
            cur,
            (
                ast.FunctionDef,
                ast.AsyncFunctionDef,
                ast.ClassDef,
                ast.Lambda,
            ),
        ):
            return
        if isinstance(cur, ast.Call):
            calls.append(cur)
        for child in ast.iter_child_nodes(cur):
            visit(child)

    visit(node)
    calls.sort(key=lambda c: (getattr(c, "lineno", 0), getattr(c, "col_offset", 0)))
    return calls


def _has_yield(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Return True if `node` yields directly rather than inside a nested callable."""
    stack: list[ast.AST] = list(node.body)
    while stack:
        cur = stack.pop()
        if isinstance(cur, (ast.Yield, ast.YieldFrom)):
            return True
        if isinstance(
            cur,
            (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda),
        ):
            continue
        stack.extend(ast.iter_child_nodes(cur))
    return False


class RepositoryAnalyzer:
    """Indexes Python files with `ast` and builds FastAPI route graphs."""

    def __init__(self, files: dict[str, str], repo: RepoMetadata):
        self.files = dict(sorted(files.items()))
        self.repo = repo
        self.warnings: list[str] = []
        self.files_skipped = 0
        self.files_parsed = 0

        self.modules_by_name: dict[str, ModuleIndex] = {}
        self.modules_by_file: dict[str, ModuleIndex] = {}
        self.functions_by_qualname: dict[str, FunctionRecord] = {}
        self.classes_by_qualname: dict[str, ClassRecord] = {}
        self.schemas_by_qualname: dict[str, SchemaModel] = {}

        self.routes: list[RouteEntry] = []
        self.routes_by_id: dict[str, RouteEntry] = {}
        self.hooks: list[AppHook] = []
        self._seen_hooks: set[tuple[str, str, str, int]] = set()

        # Parsing allocates millions of long-lived AST nodes; pausing the collector avoids
        # rescanning them and makes large repositories several times faster to index.
        gc_was_enabled = gc.isenabled()
        gc.disable()
        try:
            self._index_repository()
        finally:
            if gc_was_enabled:
                gc.enable()
        self._expand_star_imports()
        self._top_level_names = {name.split(".")[0] for name in self.modules_by_name}
        self._index_schemas()
        self._discover_routes()

    def _record_hook(
        self,
        kind: str,
        name: str,
        file_path: str,
        line: int,
        target: str | None = None,
    ) -> None:
        key = (kind, name, file_path, line)
        if key in self._seen_hooks:
            return
        self._seen_hooks.add(key)
        self.hooks.append(
            AppHook(
                kind=kind,  # type: ignore[arg-type]
                name=name,
                target=target,
                file=file_path,
                line=line,
                github_url=self.github_line_url(file_path, line),
            )
        )

    def github_line_url(self, file_path: str, line: int) -> str | None:
        if self.repo.source_type != "github":
            return None
        return f"{self.repo.html_url}/blob/{self.repo.ref}/{file_path}#L{line}"

    def make_snippet(
        self, file_path: str, line: int, context: int = 3
    ) -> SourceSnippet | None:
        mod = self.modules_by_file.get(file_path)
        if not mod:
            return None
        total = len(mod.lines)
        if total == 0:
            return None
        clamped = max(1, min(line, total))
        start = max(1, clamped - context)
        end = min(total, clamped + context)
        snippet_lines = [
            SourceLine(num=idx, text=mod.lines[idx - 1])
            for idx in range(start, end + 1)
        ]
        return SourceSnippet(
            file=file_path,
            start_line=start,
            highlight_line=clamped,
            lines=snippet_lines,
            github_url=self.github_line_url(file_path, clamped),
        )

    def _source_line(self, file_path: str, line: int) -> str:
        mod = self.modules_by_file.get(file_path)
        if not mod or line < 1 or line > len(mod.lines):
            return ""
        return mod.lines[line - 1].strip()

    def _index_repository(self) -> None:
        package_roots = _detect_package_roots(self.files)
        file_candidates: list[tuple[str, list[str]]] = [
            (rel_path, _module_names_for_file(rel_path, package_roots))
            for rel_path in self.files
        ]

        for rel_path, candidate_names in file_candidates:
            source = self.files[rel_path]
            try:
                tree = _parse_source(source, rel_path)
            except (SyntaxError, ValueError, RecursionError) as exc:
                self.files_skipped += 1
                self.warnings.append(
                    f"Skipped {rel_path}: syntax error at line {getattr(exc, 'lineno', None) or 1}"
                )
                continue

            self.files_parsed += 1
            canonical_module = candidate_names[0]
            mod = ModuleIndex(
                file=rel_path,
                module=canonical_module,
                source=source,
                lines=source.splitlines(),
                tree=tree,
            )
            self.modules_by_file[rel_path] = mod
            for mod_name in candidate_names:
                self.modules_by_name.setdefault(mod_name, mod)

            self._populate_module(mod)

    def _expand_star_imports(self) -> None:
        """Bind the public names of repo modules pulled in with `from x import *`."""
        starred = [m for m in self.modules_by_file.values() if m.star_imports]
        for _ in range(4):  # star imports are often chained through package __init__ files
            added = False
            for mod in starred:
                for base in mod.star_imports:
                    source = self.modules_by_name.get(base)
                    if source is None or source is mod:
                        continue
                    for name in {
                        *source.functions,
                        *source.classes,
                        *source.router_vars,
                        *source.fastapi_vars,
                        *source.string_consts,
                        *source.annotated_aliases,
                        *source.instance_types,
                        *source.imports,
                    }:
                        if not name.startswith("_") and name not in mod.imports:
                            mod.imports[name] = f"{base}.{name}"
                            added = True
            if not added:
                return

    def _instance_factory(
        self, mod: ModuleIndex, dotted: str
    ) -> tuple[ModuleIndex, str] | None:
        """What built a module-level object, e.g. `require_user = Authenticator(...)`."""
        owner, name = mod, dotted
        if "." in dotted:
            owner_ref, name = dotted.rsplit(".", 1)
            owner = self._module_from_ref(mod, owner_ref) or mod
        elif name in mod.imports and "." in mod.imports[name]:
            target = self._follow_reexport(mod.imports[name])
            owner_ref, name = target.rsplit(".", 1)
            owner = self.modules_by_name.get(owner_ref, mod)
        type_ref = owner.instance_types.get(name)
        return (owner, type_ref) if type_ref and type_ref != name else None

    def _instance_class(self, mod: ModuleIndex, dotted: str) -> ClassRecord | None:
        factory = self._instance_factory(mod, dotted)
        if factory is None:
            return None
        sym, _ = self._resolve_dotted_in_module(*factory)
        return sym if isinstance(sym, ClassRecord) else None

    def _classify_schema_kind(
        self, cls: ClassRecord, seen: set[str] | None = None
    ) -> str | None:
        if seen is None:
            seen = set()
        if cls.qualname in seen:
            return None
        seen.add(cls.qualname)

        for dec in cls.node.decorator_list:
            target = dec.func if isinstance(dec, ast.Call) else dec
            dotted = _dotted_name(target)
            if dotted and dotted.rsplit(".", 1)[-1] == "dataclass":
                return "dataclass"

        for base_name in cls.base_names:
            tail = base_name.rsplit(".", 1)[-1]
            if tail in ("BaseModel", "BaseSettings"):
                return "pydantic"
            if tail == "SQLModel":
                return "sqlmodel"
            if tail == "TypedDict":
                return "typeddict"
            if tail in ("Serializer", "ModelSerializer", "HyperlinkedModelSerializer"):
                return "drf"

        mod = self.modules_by_name.get(cls.module)
        if mod is not None:
            for base_name in cls.base_names:
                base_cls = self._resolve_class_by_ref(mod, base_name)
                if base_cls is not None:
                    kind = self._classify_schema_kind(base_cls, seen)
                    if kind is not None:
                        return kind
        return None

    def _extract_class_schema_fields(
        self, cls: ClassRecord, seen: set[str] | None = None
    ) -> list[SchemaField]:
        if seen is None:
            seen = set()
        if cls.qualname in seen:
            return []
        seen.add(cls.qualname)

        fields_by_name: dict[str, SchemaField] = {}
        mod = self.modules_by_name.get(cls.module)
        if mod is not None:
            for base_name in cls.base_names:
                base_cls = self._resolve_class_by_ref(mod, base_name)
                if base_cls is not None:
                    for inherited in self._extract_class_schema_fields(base_cls, seen):
                        fields_by_name[inherited.name] = inherited

        for item in cls.node.body:
            if not isinstance(item, ast.AnnAssign) or not isinstance(
                item.target, ast.Name
            ):
                continue
            fname = item.target.id
            if fname.startswith("_") or fname == "model_config":
                continue

            ann_text: str | None = None
            try:
                raw_ann = ast.unparse(item.annotation).strip()
                ann_text = raw_ann if len(raw_ann) <= 64 else raw_ann[:61] + "..."
            except Exception:
                ann_text = None

            default_text: str | None = None
            required = item.value is None
            if item.value is not None:
                try:
                    raw_def = ast.unparse(item.value).strip()
                    default_text = (
                        raw_def if len(raw_def) <= 48 else raw_def[:45] + "..."
                    )
                except Exception:
                    default_text = None

                # Treat `Field(...)` with Ellipsis and no default/default_factory as required.
                if isinstance(item.value, ast.Call):
                    callee = _dotted_name(item.value.func)
                    if callee and callee.rsplit(".", 1)[-1] == "Field":
                        has_default_kw = any(
                            kw.arg in ("default", "default_factory")
                            and not (
                                kw.arg == "default"
                                and isinstance(kw.value, ast.Constant)
                                and kw.value.value is Ellipsis
                            )
                            for kw in item.value.keywords
                        )
                        has_default_pos = bool(item.value.args) and not (
                            isinstance(item.value.args[0], ast.Constant)
                            and item.value.args[0].value is Ellipsis
                        )
                        required = not (has_default_kw or has_default_pos)

            fields_by_name[fname] = SchemaField(
                name=fname,
                annotation=ann_text,
                default=default_text,
                required=required,
            )

        # DRF Serializer fields: `title = serializers.CharField(...)` and `class Meta: fields = (...)`
        for item in cls.node.body:
            if (
                isinstance(item, ast.Assign)
                and len(item.targets) == 1
                and isinstance(item.targets[0], ast.Name)
                and isinstance(item.value, ast.Call)
            ):
                fname = item.targets[0].id
                if fname.startswith("_") or fname in ("Meta", "serializer_class"):
                    continue
                callee = _dotted_name(item.value.func)
                if not callee:
                    continue
                leaf = callee.rsplit(".", 1)[-1]
                if not (leaf.endswith("Field") or leaf.endswith("Serializer")) or leaf == "Field":
                    continue
                required = True
                default_text = None
                for kw in item.value.keywords:
                    if kw.arg == "required" and isinstance(kw.value, ast.Constant):
                        if kw.value.value is False:
                            required = False
                    elif kw.arg == "read_only" and isinstance(kw.value, ast.Constant):
                        if kw.value.value is True:
                            required = False
                    elif kw.arg == "default":
                        required = False
                        try:
                            raw_def = ast.unparse(kw.value).strip()
                            default_text = (
                                raw_def if len(raw_def) <= 48 else raw_def[:45] + "..."
                            )
                        except Exception:
                            default_text = None
                fields_by_name[fname] = SchemaField(
                    name=fname,
                    annotation=leaf,
                    default=default_text,
                    required=required,
                )
            elif isinstance(item, ast.ClassDef) and item.name == "Meta":
                for meta_stmt in item.body:
                    if (
                        isinstance(meta_stmt, ast.Assign)
                        and any(
                            isinstance(t, ast.Name) and t.id == "fields"
                            for t in meta_stmt.targets
                        )
                    ):
                        meta_fields = _eval_str_list(
                            meta_stmt.value, mod.string_consts if mod else {}
                        )
                        for mf in meta_fields:
                            if mf == "__all__" or mf in fields_by_name:
                                continue
                            fields_by_name[mf] = SchemaField(
                                name=mf,
                                annotation=None,
                                default=None,
                                required=True,
                            )

        return list(fields_by_name.values())

    def _index_schemas(self) -> None:
        for qualname, cls in sorted(self.classes_by_qualname.items()):
            kind = self._classify_schema_kind(cls)
            if kind is None:
                continue
            fields = self._extract_class_schema_fields(cls)
            self.schemas_by_qualname[qualname] = SchemaModel(
                name=cls.name,
                qualname=qualname,
                kind=kind,  # type: ignore[arg-type]
                bases=list(cls.base_names),
                fields=fields,
                file=cls.file,
                line=cls.line,
                github_url=self.github_line_url(cls.file, cls.line),
            )

    def _populate_module(self, mod: ModuleIndex) -> None:
        for stmt in mod.tree.body:
            if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                _add_import(stmt, mod.module, mod.file, mod.imports)
                if isinstance(stmt, ast.ImportFrom) and stmt.names[0].name == "*":
                    mod.star_imports.append(
                        _resolve_relative_import(
                            mod.module, mod.file, stmt.level, stmt.module
                        )
                    )
            elif isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
                target = stmt.targets[0]
                if isinstance(target, ast.Name):
                    str_val = _eval_str_expr(stmt.value, mod.string_consts)
                    if str_val is not None:
                        mod.string_consts[target.id] = str_val
                    self._record_var_type(target.id, stmt.value, mod.instance_types)
                    if self._is_annotated_expr(stmt.value, mod) or isinstance(
                        stmt.value, ast.Name
                    ):
                        mod.annotated_aliases[target.id] = stmt.value
                    self._check_app_or_router_assign(mod, target.id, stmt.value, stmt.lineno)
            elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                ann_dotted = _dotted_name(stmt.annotation) if stmt.annotation else None
                if ann_dotted:
                    mod.instance_types[stmt.target.id] = ann_dotted
                if stmt.value is not None:
                    str_val = _eval_str_expr(stmt.value, mod.string_consts)
                    if str_val is not None:
                        mod.string_consts[stmt.target.id] = str_val
                    self._record_var_type(stmt.target.id, stmt.value, mod.instance_types)
                    if self._is_annotated_expr(stmt.value, mod) or isinstance(
                        stmt.value, ast.Name
                    ):
                        mod.annotated_aliases[stmt.target.id] = stmt.value
                    self._check_app_or_router_assign(
                        mod, stmt.target.id, stmt.value, stmt.lineno
                    )
            elif hasattr(ast, "TypeAlias") and isinstance(stmt, ast.TypeAlias):
                if isinstance(stmt.name, ast.Name) and (
                    self._is_annotated_expr(stmt.value, mod)
                    or isinstance(stmt.value, ast.Name)
                ):
                    mod.annotated_aliases[stmt.name.id] = stmt.value
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                ret_ann = (
                    _dotted_name(_unwrap_optional_annotation(stmt.returns))
                    if stmt.returns
                    else None
                )
                fn = FunctionRecord(
                    qualname=f"{mod.module}.{stmt.name}",
                    name=stmt.name,
                    module=mod.module,
                    file=mod.file,
                    line=stmt.lineno,
                    end_line=getattr(stmt, "end_lineno", stmt.lineno) or stmt.lineno,
                    node=stmt,
                    return_annotation=ret_ann,
                )
                mod.functions[stmt.name] = fn
                self.functions_by_qualname[fn.qualname] = fn
                self._scan_function_for_routes_and_includes(mod, stmt, fn)
            elif isinstance(stmt, ast.ClassDef):
                base_names = [
                    b for base in stmt.bases if (b := _dotted_name(base)) is not None
                ]
                cls = ClassRecord(
                    qualname=f"{mod.module}.{stmt.name}",
                    name=stmt.name,
                    module=mod.module,
                    file=mod.file,
                    line=stmt.lineno,
                    end_line=getattr(stmt, "end_lineno", stmt.lineno) or stmt.lineno,
                    node=stmt,
                    base_names=base_names,
                )
                for item in stmt.body:
                    if isinstance(item, ast.Assign) and len(item.targets) == 1:
                        if isinstance(item.targets[0], ast.Name):
                            val = _eval_str_expr(
                                item.value, {**mod.string_consts, **cls.class_str_attrs}
                            )
                            if val is not None:
                                cls.class_str_attrs[item.targets[0].id] = val
                    elif (
                        isinstance(item, ast.AnnAssign)
                        and isinstance(item.target, ast.Name)
                        and item.value is not None
                    ):
                        val = _eval_str_expr(
                            item.value, {**mod.string_consts, **cls.class_str_attrs}
                        )
                        if val is not None:
                            cls.class_str_attrs[item.target.id] = val
                    elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        ret_ann = (
                            _dotted_name(_unwrap_optional_annotation(item.returns))
                            if item.returns
                            else None
                        )
                        mrec = FunctionRecord(
                            qualname=f"{cls.qualname}.{item.name}",
                            name=item.name,
                            module=mod.module,
                            file=mod.file,
                            line=item.lineno,
                            end_line=getattr(item, "end_lineno", item.lineno)
                            or item.lineno,
                            node=item,
                            class_qualname=cls.qualname,
                            return_annotation=ret_ann,
                        )
                        cls.methods[item.name] = mrec
                        self.functions_by_qualname[mrec.qualname] = mrec
                mod.classes[stmt.name] = cls
                self.classes_by_qualname[cls.qualname] = cls

        # Scan module statements (including conditional `if` blocks) for include_router(...) calls.
        for stmt in mod.tree.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                fn = mod.functions[stmt.name]
                self._collect_route_decorators(mod, stmt, fn)
            elif isinstance(stmt, ast.ClassDef):
                # Class-based controllers decorate methods with `@router.get(...)`.
                for method in mod.classes[stmt.name].methods.values():
                    self._collect_route_decorators(mod, method.node, method)
        for stmt in _iter_body_statements(mod.tree.body):
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                self._check_include_router_call(mod, stmt.value)
                self._check_mount_call(mod, stmt.value)
                self._check_add_api_route_call(mod, stmt.value)
                self._check_app_hook_call(mod, stmt.value)

    def _record_var_type(
        self, var_name: str, value: ast.expr, target_map: dict[str, str]
    ) -> None:
        if isinstance(value, ast.Call):
            dotted = _dotted_name(value.func)
            if dotted:
                target_map[var_name] = dotted
        elif isinstance(value, ast.Name):
            target_map[var_name] = value.id

    def _scan_function_for_routes_and_includes(
        self,
        mod: ModuleIndex,
        fn_node: ast.FunctionDef | ast.AsyncFunctionDef,
        parent_fn: FunctionRecord,
    ) -> None:
        """Scan factory functions (e.g. create_app) for FastAPI/APIRouter defs, includes, and nested routes."""
        scope_var_types: dict[str, str] = {}
        local_funcs: dict[str, FunctionRecord] = {}
        scope_imports = _collect_scope_imports(fn_node.body, mod.module, mod.file)
        first_include = len(mod.include_calls)
        for stmt in fn_node.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                ret_ann = (
                    _dotted_name(_unwrap_optional_annotation(stmt.returns))
                    if stmt.returns
                    else None
                )
                nested_fn = FunctionRecord(
                    qualname=f"{parent_fn.qualname}.{stmt.name}",
                    name=stmt.name,
                    module=mod.module,
                    file=mod.file,
                    line=stmt.lineno,
                    end_line=getattr(stmt, "end_lineno", stmt.lineno) or stmt.lineno,
                    node=stmt,
                    return_annotation=ret_ann,
                )
                local_funcs[stmt.name] = nested_fn
                self.functions_by_qualname[nested_fn.qualname] = nested_fn
                if stmt.decorator_list:
                    self._collect_route_decorators(mod, stmt, nested_fn)

        for stmt in _iter_body_statements(fn_node.body):
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
                if isinstance(stmt.targets[0], ast.Name):
                    self._record_var_type(
                        stmt.targets[0].id, stmt.value, scope_var_types
                    )
                    self._check_app_or_router_assign(
                        mod, stmt.targets[0].id, stmt.value, stmt.lineno
                    )
            elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                ann_dotted = _dotted_name(stmt.annotation) if stmt.annotation else None
                if ann_dotted:
                    scope_var_types[stmt.target.id] = ann_dotted
                if stmt.value is not None:
                    self._record_var_type(stmt.target.id, stmt.value, scope_var_types)
                    self._check_app_or_router_assign(
                        mod, stmt.target.id, stmt.value, stmt.lineno
                    )
            elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                self._check_include_router_call(mod, stmt.value, scope_var_types)
                self._check_mount_call(mod, stmt.value, scope_var_types)
                self._check_add_api_route_call(mod, stmt.value, local_funcs)
                self._check_app_hook_call(mod, stmt.value)
        for inc in mod.include_calls[first_include:]:
            inc.scope_imports = scope_imports
            inc.in_function = True

    def _is_annotated_expr(self, expr: ast.expr, mod: ModuleIndex) -> bool:
        if not isinstance(expr, ast.Subscript):
            return False
        dotted = _dotted_name(expr.value)
        if not dotted:
            return False
        leaf = dotted.split(".")[-1]
        if leaf == "Annotated":
            return True
        resolved = mod.imports.get(dotted.split(".")[0], "")
        return resolved.endswith("Annotated")

    def _callee_matches(self, expr: ast.expr, mod: ModuleIndex, target_name: str) -> bool:
        dotted = _dotted_name(expr)
        if not dotted:
            return False
        leaf = dotted.split(".")[-1]
        if leaf != target_name:
            return False
        root = dotted.split(".")[0]
        if root in mod.imports:
            imp = mod.imports[root]
            return "fastapi" in imp or imp.endswith(target_name)
        return dotted == target_name

    def _callee_matches_flask(
        self, expr: ast.expr, mod: ModuleIndex, target_name: str
    ) -> bool:
        dotted = _dotted_name(expr)
        if not dotted:
            return False
        leaf = dotted.split(".")[-1]
        if leaf != target_name:
            return False
        root = dotted.split(".")[0]
        if root in mod.imports:
            imp = mod.imports[root]
            return "flask" in imp or imp.endswith(target_name)
        return dotted == target_name

    def _callee_matches_django(
        self, expr: ast.expr, mod: ModuleIndex, names: set[str]
    ) -> str | None:
        dotted = _dotted_name(expr)
        if not dotted:
            return None
        leaf = dotted.split(".")[-1]
        if leaf not in names:
            return None
        root = dotted.split(".")[0]
        if root in mod.imports:
            imp = mod.imports[root]
            if "django" in imp or "rest_framework" in imp or imp.endswith(leaf):
                return leaf
            return None
        return None

    def _extract_django_dependencies(
        self, sym: FunctionRecord
    ) -> list[tuple[str, ast.expr, int]]:
        deps: list[tuple[str, ast.expr, int]] = []
        fn_mod = self.modules_by_name.get(sym.module)
        if fn_mod is not None:
            for dec in sym.node.decorator_list:
                target = dec.func if isinstance(dec, ast.Call) else dec
                dotted = _dotted_name(target)
                if not dotted:
                    continue
                leaf = dotted.rsplit(".", 1)[-1]
                if leaf not in _DJANGO_AUTH_DECORATORS:
                    continue
                if leaf in ("permission_classes", "authentication_classes") and isinstance(
                    dec, ast.Call
                ) and dec.args and isinstance(dec.args[0], (ast.List, ast.Tuple)):
                    for elt in dec.args[0].elts:
                        deps.append((sym.module, elt, getattr(elt, "lineno", dec.lineno)))
                else:
                    deps.append((sym.module, target, getattr(dec, "lineno", sym.line)))

        if sym.class_qualname and sym.class_qualname in self.classes_by_qualname:
            owner_cls = self.classes_by_qualname[sym.class_qualname]
            seen_cls: set[str] = set()
            stack: list[ClassRecord] = [owner_cls]
            while stack:
                cls = stack.pop()
                if cls.qualname in seen_cls:
                    continue
                seen_cls.add(cls.qualname)
                cls_mod = self.modules_by_name.get(cls.module)
                for stmt in cls.node.body:
                    if (
                        isinstance(stmt, ast.Assign)
                        and any(
                            isinstance(t, ast.Name)
                            and t.id in ("permission_classes", "authentication_classes")
                            for t in stmt.targets
                        )
                        and isinstance(stmt.value, (ast.List, ast.Tuple))
                    ):
                        for elt in stmt.value.elts:
                            deps.append(
                                (cls.module, elt, getattr(elt, "lineno", stmt.lineno))
                            )
                if cls_mod is not None:
                    for base_name in cls.base_names:
                        base_cls = self._resolve_class_by_ref(cls_mod, base_name)
                        if base_cls is not None:
                            stack.append(base_cls)
        return deps

    def _callee_matches_starlette(
        self, expr: ast.expr, mod: ModuleIndex, names: set[str]
    ) -> str | None:
        dotted = _dotted_name(expr)
        if not dotted:
            return None
        leaf = dotted.split(".")[-1]
        if leaf not in names:
            return None
        root = dotted.split(".")[0]
        if root in mod.imports:
            imp = mod.imports[root]
            if "starlette" in imp or imp.endswith(leaf):
                return leaf
            return None
        return None

    def _emit_starlette_route(
        self,
        seen_route_ids: set[str],
        method: str,
        prefixes: list[str],
        local_path: str,
        sym: FunctionRecord,
        decl_file: str,
        decl_line: int,
    ) -> None:
        full_path = join_paths([*prefixes, local_path])
        rid = _short_id(f"starlette:{method}:{full_path}:{decl_file}:{decl_line}:{sym.qualname}")
        if rid in seen_route_ids:
            return
        seen_route_ids.add(rid)
        doc_first = None
        raw_doc = ast.get_docstring(sym.node)
        if raw_doc:
            first_line = raw_doc.strip().splitlines()[0].strip()
            if first_line:
                doc_first = first_line
        summary = RouteSummary(
            id=rid,
            method=method,
            path=full_path,
            local_path=local_path,
            handler_name=sym.name,
            file=sym.file,
            line=sym.line,
            decorator_line=decl_line,
            tags=[],
            summary=doc_first,
            is_async=isinstance(sym.node, ast.AsyncFunctionDef),
            framework="starlette",
            github_url=self.github_line_url(decl_file, decl_line),
            prefix_chain=[p for p in prefixes if p],
        )
        entry = RouteEntry(summary=summary, handler=sym, dependencies=[])
        self.routes.append(entry)
        self.routes_by_id[rid] = entry

    def _resolve_starlette_routes_list(
        self, mod: ModuleIndex, expr: ast.expr
    ) -> tuple[ModuleIndex, list[ast.expr]] | None:
        if isinstance(expr, (ast.List, ast.Tuple)):
            return mod, list(expr.elts)
        dotted = _dotted_name(expr)
        if not dotted:
            return None
        target_mod = mod
        var_name = dotted
        if "." in dotted:
            prefix, attr = dotted.rsplit(".", 1)
            root = prefix.split(".")[0]
            if root in mod.imports:
                resolved_mod_name = mod.imports[root] + prefix[len(root) :]
                found_mod = self.modules_by_name.get(resolved_mod_name)
                if found_mod is None:
                    return None
                target_mod = found_mod
                var_name = attr
        elif dotted in mod.imports:
            imp = mod.imports[dotted]
            if "." in imp:
                mod_name, attr = imp.rsplit(".", 1)
                found_mod = self.modules_by_name.get(mod_name)
                if found_mod is not None:
                    target_mod = found_mod
                    var_name = attr
        for stmt in target_mod.tree.body:
            if (
                isinstance(stmt, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == var_name for t in stmt.targets)
                and isinstance(stmt.value, (ast.List, ast.Tuple))
            ):
                return target_mod, list(stmt.value.elts)
            if (
                isinstance(stmt, ast.AnnAssign)
                and isinstance(stmt.target, ast.Name)
                and stmt.target.id == var_name
                and isinstance(stmt.value, (ast.List, ast.Tuple))
            ):
                return target_mod, list(stmt.value.elts)
        return None

    def _walk_starlette_routes(
        self,
        mod: ModuleIndex,
        expr: ast.expr,
        prefixes: list[str],
        seen_route_ids: set[str],
        visited_lists: set[int] | None = None,
    ) -> None:
        if visited_lists is None:
            visited_lists = set()
        resolved = self._resolve_starlette_routes_list(mod, expr)
        if resolved is None:
            return
        list_mod, items = resolved
        if items and id(items[0]) in visited_lists:
            return
        if items:
            visited_lists.add(id(items[0]))

        for item in items:
            if not isinstance(item, ast.Call):
                continue
            kind = self._callee_matches_starlette(
                item.func, list_mod, {"Route", "WebSocketRoute", "Mount"}
            )
            if kind is None or not item.args:
                continue
            raw_path = _eval_str_expr(item.args[0], list_mod.string_consts)
            if raw_path is None:
                continue
            local_path = join_paths([raw_path])

            if kind == "Mount":
                sub_routes: ast.expr | None = None
                for kw in item.keywords:
                    if kw.arg == "routes":
                        sub_routes = kw.value
                        break
                if sub_routes is not None:
                    next_prefixes = (
                        [*prefixes, local_path] if local_path != "/" else list(prefixes)
                    )
                    self._walk_starlette_routes(
                        list_mod, sub_routes, next_prefixes, seen_route_ids, visited_lists
                    )
                continue

            endpoint_expr = item.args[1] if len(item.args) >= 2 else None
            if endpoint_expr is None:
                for kw in item.keywords:
                    if kw.arg == "endpoint":
                        endpoint_expr = kw.value
                        break
            if endpoint_expr is None:
                continue
            ep_dotted = _dotted_name(endpoint_expr)
            if not ep_dotted:
                continue
            sym, _reason = self._resolve_dotted_in_module(list_mod, ep_dotted)
            if not isinstance(sym, FunctionRecord):
                continue

            if kind == "WebSocketRoute":
                methods = ["WS"]
            else:
                methods = ["GET"]
                for kw in item.keywords:
                    if kw.arg == "methods":
                        parsed = [
                            m.upper().strip()
                            for m in _eval_str_list(kw.value, list_mod.string_consts)
                            if m.strip()
                        ]
                        if parsed:
                            methods = list(dict.fromkeys(parsed))
                        break
            for method in methods:
                self._emit_starlette_route(
                    seen_route_ids,
                    method,
                    prefixes,
                    local_path,
                    sym,
                    list_mod.file,
                    item.lineno,
                )

    def _discover_starlette_routes(self, seen_route_ids: set[str]) -> None:
        for mod in self.modules_by_file.values():
            starlette_vars: set[str] = set()
            for stmt in mod.tree.body:
                target_name: str | None = None
                value: ast.expr | None = None
                if (
                    isinstance(stmt, ast.Assign)
                    and len(stmt.targets) == 1
                    and isinstance(stmt.targets[0], ast.Name)
                ):
                    target_name = stmt.targets[0].id
                    value = stmt.value
                elif isinstance(stmt, ast.AnnAssign) and isinstance(
                    stmt.target, ast.Name
                ):
                    target_name = stmt.target.id
                    value = stmt.value
                if not target_name or not isinstance(value, ast.Call):
                    continue
                if (
                    self._callee_matches_starlette(value.func, mod, {"Starlette"})
                    is None
                ):
                    continue
                starlette_vars.add(target_name)
                for kw in value.keywords:
                    if kw.arg == "routes":
                        self._walk_starlette_routes(
                            mod, kw.value, [], seen_route_ids
                        )
                    elif kw.arg == "middleware" and isinstance(
                        kw.value, (ast.List, ast.Tuple)
                    ):
                        for elt in kw.value.elts:
                            if isinstance(elt, ast.Call) and elt.args:
                                mw_name = _expr_label(elt.args[0])
                                self._record_hook(
                                    "middleware",
                                    mw_name,
                                    mod.file,
                                    getattr(elt, "lineno", stmt.lineno),
                                )
                    elif kw.arg == "exception_handlers" and isinstance(
                        kw.value, ast.Dict
                    ):
                        for k_node, v_node in zip(kw.value.keys, kw.value.values):
                            if k_node is None:
                                continue
                            self._record_hook(
                                "exception_handler",
                                _expr_label(v_node),
                                mod.file,
                                getattr(v_node, "lineno", stmt.lineno),
                                target=_expr_label(k_node),
                            )
                    elif kw.arg == "lifespan" and not (
                        isinstance(kw.value, ast.Constant) and kw.value.value is None
                    ):
                        self._record_hook(
                            "lifespan",
                            _expr_label(kw.value),
                            mod.file,
                            getattr(kw.value, "lineno", stmt.lineno),
                        )

            if not starlette_vars:
                continue
            for stmt in mod.tree.body:
                if not (
                    isinstance(stmt, ast.Expr)
                    and isinstance(stmt.value, ast.Call)
                    and isinstance(stmt.value.func, ast.Attribute)
                    and isinstance(stmt.value.func.value, ast.Name)
                    and stmt.value.func.value.id in starlette_vars
                ):
                    continue
                call = stmt.value
                attr = call.func.attr
                if attr in ("add_route", "add_websocket_route") and len(call.args) >= 2:
                    raw_path = _eval_str_expr(call.args[0], mod.string_consts)
                    ep_dotted = _dotted_name(call.args[1])
                    if not raw_path or not ep_dotted:
                        continue
                    sym, _reason = self._resolve_dotted_in_module(mod, ep_dotted)
                    if not isinstance(sym, FunctionRecord):
                        continue
                    local_path = join_paths([raw_path])
                    if attr == "add_websocket_route":
                        methods = ["WS"]
                    else:
                        methods = ["GET"]
                        for kw in call.keywords:
                            if kw.arg == "methods":
                                parsed = [
                                    m.upper().strip()
                                    for m in _eval_str_list(kw.value, mod.string_consts)
                                    if m.strip()
                                ]
                                if parsed:
                                    methods = list(dict.fromkeys(parsed))
                                break
                    for method in methods:
                        self._emit_starlette_route(
                            seen_route_ids,
                            method,
                            [],
                            local_path,
                            sym,
                            mod.file,
                            call.lineno,
                        )
                elif attr == "mount" and call.args:
                    raw_path = _eval_str_expr(call.args[0], mod.string_consts)
                    if raw_path:
                        for kw in call.keywords:
                            if kw.arg == "routes":
                                next_prefixes = (
                                    [join_paths([raw_path])]
                                    if join_paths([raw_path]) != "/"
                                    else []
                                )
                                self._walk_starlette_routes(
                                    mod, kw.value, next_prefixes, seen_route_ids
                                )

    def _index_django_middleware(self) -> None:
        for mod in self.modules_by_file.values():
            for stmt in mod.tree.body:
                if (
                    isinstance(stmt, ast.Assign)
                    and any(
                        isinstance(t, ast.Name)
                        and t.id in ("MIDDLEWARE", "MIDDLEWARE_CLASSES")
                        for t in stmt.targets
                    )
                    and isinstance(stmt.value, (ast.List, ast.Tuple))
                ):
                    for elt in stmt.value.elts:
                        val = _eval_str_expr(elt, mod.string_consts)
                        if not val:
                            continue
                        leaf = val.rsplit(".", 1)[-1]
                        self._record_hook(
                            "middleware",
                            leaf,
                            mod.file,
                            getattr(elt, "lineno", stmt.lineno),
                            target=val,
                        )

    def _emit_django_route(
        self,
        seen_route_ids: set[str],
        method: str,
        prefixes: list[str],
        local_path: str,
        sym: FunctionRecord,
        url_file: str,
        url_line: int,
        handler_name: str | None = None,
    ) -> None:
        full_path = "/" + "".join([*prefixes, local_path]).lstrip("/")
        rid = _short_id(f"{method}:{full_path}:{url_file}:{url_line}:{sym.qualname}")
        if rid in seen_route_ids:
            return
        seen_route_ids.add(rid)
        doc_first = None
        raw_doc = ast.get_docstring(sym.node)
        if raw_doc:
            first_line = raw_doc.strip().splitlines()[0].strip()
            if first_line:
                doc_first = first_line
        summary = RouteSummary(
            id=rid,
            method=method,
            path=full_path,
            local_path="/" + local_path.lstrip("/"),
            handler_name=handler_name or sym.name,
            file=sym.file,
            line=sym.line,
            decorator_line=url_line,
            tags=[],
            summary=doc_first,
            is_async=isinstance(sym.node, ast.AsyncFunctionDef),
            framework="django",
            github_url=self.github_line_url(url_file, url_line),
            prefix_chain=["/" + p.lstrip("/") for p in prefixes if p],
        )
        deps = self._extract_django_dependencies(sym)
        entry = RouteEntry(summary=summary, handler=sym, dependencies=deps)
        self.routes.append(entry)
        self.routes_by_id[rid] = entry

    def _external_base_names(self, cls: ClassRecord) -> list[str]:
        """Names of framework classes that `cls` or its repo ancestors extend."""
        names: list[str] = []
        for owner in self._class_and_bases(cls.qualname):
            owner_mod = self.modules_by_name.get(owner.module)
            for base in owner.base_names:
                if owner_mod and self._resolve_class_by_ref(owner_mod, base) is None:
                    names.append(base.rsplit(".", 1)[-1])
        return names

    def _allowed_http_methods(self, cls: ClassRecord) -> set[str] | None:
        for owner in self._class_and_bases(cls.qualname):
            for stmt in owner.node.body:
                if (
                    isinstance(stmt, ast.Assign)
                    and any(
                        isinstance(t, ast.Name) and t.id == "http_method_names"
                        for t in stmt.targets
                    )
                    and isinstance(stmt.value, (ast.List, ast.Tuple))
                ):
                    return {m.upper() for m in _eval_str_list(stmt.value, {})}
        return None

    def _action_handler(self, cls: ClassRecord, name: str) -> FunctionRecord:
        """The repo method for an action, or a stand-in when the framework provides it."""
        found = self._lookup_class_method(cls, name)
        if found is not None:
            return found[1]
        node = ast.parse(f"def {name}(self, request): pass").body[0]
        node.lineno = node.end_lineno = cls.line
        return FunctionRecord(
            qualname=f"{cls.qualname}.{name}",
            name=name,
            module=cls.module,
            file=cls.file,
            line=cls.line,
            end_line=cls.line,
            node=node,
            class_qualname=cls.qualname,
        )

    def _class_view_actions(self, cls: ClassRecord) -> list[tuple[str, FunctionRecord]]:
        """HTTP verbs answered by a class-based view, with the method that handles each."""
        actions: dict[str, FunctionRecord] = {}
        for base in self._external_base_names(cls):
            for verb, action_name in _DRF_GENERIC_VIEW_ACTIONS.get(base, ()):
                actions.setdefault(verb, self._action_handler(cls, action_name))
        for verb in _DJANGO_HTTP_VERBS:
            found = self._lookup_class_method(cls, verb)
            if found is not None:
                actions[verb.upper()] = found[1]
        allowed = self._allowed_http_methods(cls)
        return [
            (verb, fn) for verb, fn in actions.items() if allowed is None or verb in allowed
        ]

    def _emit_drf_router_routes(
        self,
        seen_route_ids: set[str],
        mod: ModuleIndex,
        router_regs: list[tuple[str, ast.expr, int]],
        prefixes: list[str],
        slash: str = "/",
    ) -> None:
        for raw_prefix, vs_expr, reg_line in router_regs:
            dotted = _dotted_name(vs_expr)
            cls = self._resolve_dotted_in_module(mod, dotted)[0] if dotted else None
            if not isinstance(cls, ClassRecord):
                self._external_django_views.append(f"{mod.file}:{reg_line}")
                continue
            base = raw_prefix.strip("/")
            lookup = (
                self._get_class_str_attr(cls, "lookup_url_kwarg")
                or self._get_class_str_attr(cls, "lookup_field")
                or "pk"
            )
            detail = f"{base}/<{lookup}>".lstrip("/")
            inherited = {
                action
                for name in self._external_base_names(cls)
                for action in _DRF_INHERITED_ACTIONS.get(name, ())
            }
            allowed = self._allowed_http_methods(cls)
            found: list[tuple[str, str, FunctionRecord]] = [
                (method, detail if is_detail else base, self._action_handler(cls, action))
                for action, method, is_detail in _DRF_VIEWSET_ACTIONS
                if action in inherited or self._lookup_class_method(cls, action)
            ]
            seen_actions: set[str] = set()
            for owner in self._class_and_bases(cls.qualname):
                owner_mod = self.modules_by_name.get(owner.module, mod)
                for name, method_fn in owner.methods.items():
                    if name in seen_actions:
                        continue
                    seen_actions.add(name)
                    meta = _extract_drf_action_decorator(method_fn, owner_mod)
                    if meta is None:
                        continue
                    is_detail, methods, url_path = meta
                    path = f"{detail if is_detail else base}/{url_path}".lstrip("/")
                    found.extend((method, path, method_fn) for method in methods)
            for method, path, handler in found:
                if allowed is not None and method not in allowed:
                    continue
                self._emit_django_route(
                    seen_route_ids,
                    method,
                    prefixes,
                    path + slash if path else path,
                    handler,
                    mod.file,
                    reg_line,
                    handler_name=f"{cls.name}.{handler.name}",
                )

    def _expand_url_items(
        self, mod: ModuleIndex, expr: ast.expr, depth: int = 0
    ) -> list[tuple[ModuleIndex, ast.expr | str]]:
        """Flatten a urlpatterns expression into `path()` calls and DRF router names."""
        if depth > 12:
            return []
        if isinstance(expr, (ast.List, ast.Tuple)):
            items: list[tuple[ModuleIndex, ast.expr | str]] = []
            for elt in expr.elts:
                if isinstance(elt, ast.Starred):
                    items.extend(self._expand_url_items(mod, elt.value, depth + 1))
                else:
                    items.append((mod, elt))
            return items
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
            return [
                *self._expand_url_items(mod, expr.left, depth + 1),
                *self._expand_url_items(mod, expr.right, depth + 1),
            ]
        if isinstance(expr, ast.Call):
            leaf = (_dotted_name(expr.func) or "").rsplit(".", 1)[-1]
            if leaf == "i18n_patterns":
                return [(mod, arg) for arg in expr.args]
            if leaf == "format_suffix_patterns" and expr.args:
                return self._expand_url_items(mod, expr.args[0], depth + 1)
            return []
        if isinstance(expr, ast.Name):
            if expr.id in self._url_lists.get(mod.file, {}):
                return [
                    item
                    for part in self._url_lists[mod.file][expr.id]
                    for item in self._expand_url_items(mod, part, depth + 1)
                ]
            imported = mod.imports.get(expr.id, "")
            if "." in imported:
                owner_name, name = imported.rsplit(".", 1)
                owner = self.modules_by_name.get(owner_name)
                if owner is not None and owner is not mod:
                    return self._expand_url_items(owner, ast.Name(id=name), depth + 1)
            return []
        if isinstance(expr, ast.Attribute):
            if expr.attr == "urls" and isinstance(expr.value, ast.Name):
                name, owner = expr.value.id, mod
                imported = mod.imports.get(name, "")
                if name not in self._drf_routers.get(mod.file, {}) and "." in imported:
                    owner_name, name = imported.rsplit(".", 1)
                    owner = self.modules_by_name.get(owner_name)
                if owner is not None and name in self._drf_routers.get(owner.file, {}):
                    return [(owner, name)]
            owner_ref = _dotted_name(expr.value)
            owner = self._module_from_ref(mod, owner_ref) if owner_ref else None
            if owner is not None:
                return self._expand_url_items(owner, ast.Name(id=expr.attr), depth + 1)
        return []

    def _module_from_ref(self, mod: ModuleIndex, dotted: str) -> ModuleIndex | None:
        head, _, tail = dotted.partition(".")
        if head in mod.imports:
            target = ".".join(p for p in (mod.imports[head], tail) if p)
            if target in self.modules_by_name:
                return self.modules_by_name[target]
        return self.modules_by_name.get(dotted)

    def _django_include_items(
        self, mod: ModuleIndex, call: ast.Call
    ) -> tuple[list[tuple[ModuleIndex, ast.expr | str]], ModuleIndex | None]:
        """Items behind `include(...)`, plus the URL module when a whole module is included."""
        if not call.args:
            return [], None
        arg = call.args[0]
        if isinstance(arg, ast.Tuple) and arg.elts:
            arg = arg.elts[0]
        ref = _eval_str_expr(arg, mod.string_consts)
        target = self.modules_by_name.get(ref) if ref else None
        if ref is None:
            items = self._expand_url_items(mod, arg)
            if items:
                return items, None
            dotted = _dotted_name(arg)
            target = self._module_from_ref(mod, dotted) if dotted else None
        if target is None:
            return [], None
        return self._expand_url_items(target, ast.Name(id="urlpatterns")), target

    def _discover_django_routes(self, seen_route_ids: set[str]) -> None:
        self._url_lists = {
            mod.file: _collect_url_lists(mod) for mod in self.modules_by_file.values()
        }
        self._drf_routers = {
            mod.file: _extract_drf_router_registrations(mod)
            for mod in self.modules_by_file.values()
        }
        self._external_django_views: list[str] = []
        url_mods = {
            mod.file: mod
            for mod in self.modules_by_file.values()
            if "urlpatterns" in self._url_lists[mod.file]
        }
        included: set[str] = set()
        for mod in url_mods.values():
            for call in ast.walk(mod.tree):
                if isinstance(call, ast.Call) and self._callee_matches_django(
                    call.func, mod, {"include"}
                ):
                    target = self._django_include_items(mod, call)[1]
                    if target is not None and target is not mod:
                        included.add(target.file)
        roots = [f for f in sorted(url_mods) if f not in included] or sorted(url_mods)
        for file in roots:
            mod = url_mods[file]
            self._walk_django_urls(
                seen_route_ids,
                self._expand_url_items(mod, ast.Name(id="urlpatterns")),
                [],
                frozenset({file}),
            )
        if self._external_django_views:
            places = list(dict.fromkeys(self._external_django_views))
            self.warnings.append(
                f"{len(places)} Django URL pattern(s) point to URLs or views Atlas could not find in "
                f"this repository, starting at {places[0]}"
            )

    def _walk_django_urls(
        self,
        seen_route_ids: set[str],
        items: list[tuple[ModuleIndex, ast.expr | str]],
        prefixes: list[str],
        visited: frozenset[str],
    ) -> None:
        if len(prefixes) > 12:
            return
        for mod, item in items:
            if isinstance(item, str):
                self._emit_drf_router_routes(
                    seen_route_ids,
                    mod,
                    self._drf_routers[mod.file][item],
                    prefixes,
                    _drf_router_trailing_slash(mod, item),
                )
                continue
            if not isinstance(item, ast.Call):
                continue
            helper = self._callee_matches_django(item.func, mod, {"path", "re_path", "url"})
            kwargs = {kw.arg: kw.value for kw in item.keywords}
            route_expr = item.args[0] if item.args else kwargs.get("route", kwargs.get("regex"))
            view = item.args[1] if len(item.args) > 1 else kwargs.get("view")
            if helper is None or route_expr is None or view is None:
                continue
            raw = self._resolve_prefix_expr(mod, route_expr)
            if raw is None:
                if not (
                    isinstance(view, ast.Call)
                    and self._callee_matches_django(view.func, mod, {"include"})
                ):
                    self.warnings.append(
                        f"Skipped dynamic Django URL pattern in {mod.file}:{item.lineno}"
                    )
                    continue
                # Usually an optional base path from settings, empty by default.
                raw = ""
                self.warnings.append(
                    f"Unknown URL prefix in {mod.file}:{item.lineno}; "
                    "routes below it are shown without that prefix"
                )
            local = _clean_django_pattern(raw, is_regex=helper != "path")

            if isinstance(view, ast.Call) and self._callee_matches_django(
                view.func, mod, {"include"}
            ):
                children, target = self._django_include_items(mod, view)
                if not children:
                    self._external_django_views.append(f"{mod.file}:{item.lineno}")
                if target is not None and target.file in visited:
                    continue
                self._walk_django_urls(
                    seen_route_ids,
                    children,
                    [*prefixes, local] if local else prefixes,
                    visited | {target.file} if target is not None else visited,
                )
                continue

            # Unwrap decorators applied in the URLconf: `login_required(View.as_view())`.
            while (
                isinstance(view, ast.Call)
                and not (isinstance(view.func, ast.Attribute) and view.func.attr == "as_view")
                and view.args
            ):
                view = view.args[-1]
            handlers = self._django_view_handlers(mod, view)
            if not handlers:
                self._external_django_views.append(f"{mod.file}:{item.lineno}")
            for method, fn, name in handlers:
                self._emit_django_route(
                    seen_route_ids,
                    method,
                    prefixes,
                    local,
                    fn,
                    mod.file,
                    item.lineno,
                    handler_name=name,
                )

    def _django_view_handlers(
        self, mod: ModuleIndex, view: ast.expr
    ) -> list[tuple[str, FunctionRecord, str]]:
        as_view = (
            isinstance(view, ast.Call)
            and isinstance(view.func, ast.Attribute)
            and view.func.attr == "as_view"
        )
        dotted = _dotted_name(view.func.value if as_view else view)
        if not dotted or dotted.endswith(".site.urls"):
            return []
        sym, _reason = self._resolve_dotted_in_module(mod, dotted)
        if sym is None:
            # A view from Django or another package: list the route, but there is no body to trace.
            node = ast.parse("def view(request, **kwargs): pass").body[0]
            node.lineno = node.end_lineno = view.lineno
            stand_in = FunctionRecord(
                qualname=dotted,
                name=dotted,
                module=mod.module,
                file=mod.file,
                line=view.lineno,
                end_line=view.lineno,
                node=node,
            )
            verbs = _DRF_GENERIC_VIEW_ACTIONS.get(dotted.rsplit(".", 1)[-1])
            return [(verb, stand_in, dotted) for verb, _ in verbs or [("ANY", "")]]
        if isinstance(sym, FunctionRecord):
            view_mod = self.modules_by_name.get(sym.module, mod)
            return [
                (method, sym, sym.name)
                for method in _extract_django_fbv_methods(sym, view_mod)
            ]
        if not as_view or not isinstance(sym, ClassRecord):
            return []
        mapping = view.args[0] if view.args else None
        if isinstance(mapping, ast.Dict):
            pairs: list[tuple[str, FunctionRecord]] = []
            for key, value in zip(mapping.keys, mapping.values):
                verb = _eval_str_expr(key, mod.string_consts) if key is not None else None
                action = _eval_str_expr(value, mod.string_consts)
                if verb and action:
                    pairs.append((verb.upper(), self._action_handler(sym, action)))
        else:
            pairs = self._class_view_actions(sym)
            if not pairs:
                pairs = [("ANY", self._action_handler(sym, "dispatch"))]
        return [(verb, fn, f"{sym.name}.{fn.name}") for verb, fn in pairs]

    def _framework_base(
        self, mod: ModuleIndex, expr: ast.expr, seen: set[str] | None = None
    ) -> tuple[str, list[ClassRecord]] | None:
        """Follow a repo class up to the FastAPI/Flask class it extends."""
        seen = seen or set()
        for name in ("FastAPI", "APIRouter"):
            if self._callee_matches(expr, mod, name):
                return name, []
        for name in ("Flask", "Blueprint"):
            if self._callee_matches_flask(expr, mod, name):
                return name, []
        dotted = _dotted_name(expr)
        if not dotted or len(seen) > 6:
            return None
        sym, _ = self._resolve_dotted_in_module(mod, dotted)
        if not isinstance(sym, ClassRecord) or sym.qualname in seen:
            return None
        seen.add(sym.qualname)
        cls_mod = self.modules_by_name.get(sym.module)
        for base in sym.node.bases if cls_mod else []:
            found = self._framework_base(cls_mod, base, seen)
            if found is not None:
                return found[0], [sym, *found[1]]
        return None

    def _resolve_custom_routers(self) -> None:
        for mod in self.modules_by_file.values():
            for var_name, call, line in mod.custom_router_assigns:
                if var_name in mod.router_vars or var_name in mod.fastapi_vars:
                    continue
                found = self._framework_base(mod, call.func)
                if found is None:
                    # A router class built at runtime still takes APIRouter's arguments.
                    leaf = (_dotted_name(call.func) or "").rsplit(".", 1)[-1]
                    if not leaf.endswith("Router") or not (
                        {kw.arg for kw in call.keywords} & {"prefix", "tags"}
                        or any(hit.target_var == var_name for hit in mod.route_hits)
                    ):
                        continue
                    found = ("APIRouter", [])
                kind, classes = found
                self._check_app_or_router_assign(mod, var_name, call, line, kind)
                rdef = mod.router_vars.get(var_name)
                if rdef is None:
                    continue
                # Pick up `super().__init__(dependencies=[...], prefix=...)` defaults.
                for cls in classes:
                    init = cls.methods.get("__init__")
                    cls_mod = self.modules_by_name.get(cls.module)
                    if init is None or cls_mod is None:
                        continue
                    for node in ast.walk(init.node):
                        if (
                            isinstance(node, ast.Call)
                            and isinstance(node.func, ast.Attribute)
                            and node.func.attr == "__init__"
                        ):
                            for kw in node.keywords:
                                if kw.arg == "dependencies":
                                    rdef.dependencies.extend(
                                        _extract_depends_from_list(kw.value, cls_mod)
                                    )
                                elif kw.arg == "prefix" and not rdef.prefix:
                                    rdef.prefix = (
                                        _eval_str_expr(kw.value, cls_mod.string_consts) or ""
                                    )

    def _check_app_or_router_assign(
        self,
        mod: ModuleIndex,
        var_name: str,
        value: ast.expr,
        line: int,
        kind: str | None = None,
    ) -> None:
        if not isinstance(value, ast.Call):
            return
        if kind is None and not any(
            self._callee_matches(value.func, mod, name)
            or self._callee_matches_flask(value.func, mod, name)
            for name in ("FastAPI", "APIRouter", "Flask", "Blueprint")
        ):
            mod.custom_router_assigns.append((var_name, value, line))
            return
        if kind == "FastAPI" or self._callee_matches(value.func, mod, "FastAPI"):
            mod.fastapi_vars.add(var_name)
            deps: list[tuple[str, ast.expr, int]] = []
            for kw in value.keywords:
                if kw.arg == "dependencies":
                    deps.extend(_extract_depends_from_list(kw.value, mod))
                elif kw.arg == "lifespan" and not (
                    isinstance(kw.value, ast.Constant) and kw.value.value is None
                ):
                    self._record_hook(
                        "lifespan",
                        _expr_label(kw.value),
                        mod.file,
                        getattr(kw.value, "lineno", line),
                    )
            if deps:
                mod.app_deps[var_name] = deps
            return
        if kind == "APIRouter" or self._callee_matches(value.func, mod, "APIRouter"):
            prefix = ""
            prefix_expr: ast.expr | None = None
            tags: list[str] = []
            deps: list[tuple[str, ast.expr, int]] = []
            for kw in value.keywords:
                if kw.arg == "prefix":
                    prefix_expr = kw.value
                    val = _eval_str_expr(kw.value, mod.string_consts)
                    if val is not None:
                        prefix = val
                elif kw.arg == "tags":
                    tags = _eval_str_list(kw.value, mod.string_consts)
                elif kw.arg == "dependencies":
                    deps.extend(_extract_depends_from_list(kw.value, mod))
            mod.router_vars[var_name] = RouterDef(
                module=mod.module,
                var_name=var_name,
                file=mod.file,
                line=line,
                prefix=prefix,
                prefix_expr=prefix_expr,
                tags=tags,
                dependencies=deps,
            )
            return
        if kind == "Flask" or self._callee_matches_flask(value.func, mod, "Flask"):
            mod.fastapi_vars.add(var_name)
            mod.flask_vars.add(var_name)
            return
        if kind == "Blueprint" or self._callee_matches_flask(value.func, mod, "Blueprint"):
            prefix = ""
            prefix_expr = None
            for kw in value.keywords:
                if kw.arg == "url_prefix":
                    prefix_expr = kw.value
                    val = _eval_str_expr(kw.value, mod.string_consts)
                    if val is not None:
                        prefix = val
            mod.blueprint_vars.add(var_name)
            mod.router_vars[var_name] = RouterDef(
                module=mod.module,
                var_name=var_name,
                file=mod.file,
                line=line,
                prefix=prefix,
                prefix_expr=prefix_expr,
                tags=[],
                dependencies=[],
            )

    def _check_include_router_call(
        self,
        mod: ModuleIndex,
        call: ast.Call,
        scope_var_types: dict[str, str] | None = None,
    ) -> None:
        if not isinstance(call.func, ast.Attribute) or call.func.attr not in (
            "include_router",
            "register_blueprint",
        ):
            return
        if not isinstance(call.func.value, ast.Name):
            return
        parent_var = call.func.value.id
        router_expr: ast.expr | None = call.args[0] if call.args else None
        prefix = ""
        prefix_expr: ast.expr | None = None
        tags: list[str] = []
        deps: list[tuple[str, ast.expr, int]] = []
        for kw in call.keywords:
            if kw.arg in ("router", "blueprint") and router_expr is None:
                router_expr = kw.value
            elif kw.arg in ("prefix", "url_prefix"):
                prefix_expr = kw.value
                val = _eval_str_expr(kw.value, mod.string_consts)
                if val is not None:
                    prefix = val
            elif kw.arg == "tags":
                tags = _eval_str_list(kw.value, mod.string_consts)
            elif kw.arg == "dependencies":
                deps.extend(_extract_depends_from_list(kw.value, mod))
        if router_expr is None:
            return
        mod.include_calls.append(
            IncludeRouterCall(
                module=mod.module,
                parent_var=parent_var,
                router_expr=router_expr,
                file=mod.file,
                line=call.lineno,
                prefix=prefix,
                prefix_expr=prefix_expr,
                scope_var_types=dict(scope_var_types) if scope_var_types else {},
                tags=tags,
                dependencies=deps,
            )
        )

    def _check_mount_call(
        self,
        mod: ModuleIndex,
        call: ast.Call,
        scope_var_types: dict[str, str] | None = None,
    ) -> None:
        if not isinstance(call.func, ast.Attribute) or call.func.attr != "mount":
            return
        if not isinstance(call.func.value, ast.Name):
            return
        parent_var = call.func.value.id
        path_expr: ast.expr | None = call.args[0] if len(call.args) >= 1 else None
        app_expr: ast.expr | None = call.args[1] if len(call.args) >= 2 else None
        for kw in call.keywords:
            if kw.arg == "path" and path_expr is None:
                path_expr = kw.value
            elif kw.arg == "app" and app_expr is None:
                app_expr = kw.value
        if path_expr is None or app_expr is None:
            return
        prefix = ""
        val = _eval_str_expr(path_expr, mod.string_consts)
        if val is not None:
            prefix = val
        mod.include_calls.append(
            IncludeRouterCall(
                module=mod.module,
                parent_var=parent_var,
                router_expr=app_expr,
                file=mod.file,
                line=call.lineno,
                prefix=prefix,
                prefix_expr=path_expr,
                scope_var_types=dict(scope_var_types) if scope_var_types else {},
                tags=[],
                dependencies=[],
            )
        )

    def _check_add_api_route_call(
        self,
        mod: ModuleIndex,
        call: ast.Call,
        local_funcs: dict[str, FunctionRecord] | None = None,
    ) -> None:
        if not isinstance(call.func, ast.Attribute) or call.func.attr not in (
            "add_api_route",
            "add_api_websocket_route",
            "add_url_rule",
        ):
            return
        is_websocket = call.func.attr == "add_api_websocket_route"
        is_flask_rule = call.func.attr == "add_url_rule"
        target_var = _dotted_name(call.func.value)
        if not target_var:
            return
        is_known_target = (
            target_var in mod.fastapi_vars
            or target_var in mod.router_vars
            or target_var in mod.flask_vars
            or target_var in mod.blueprint_vars
            or any("fastapi" in imp for imp in mod.imports.values())
            or (is_flask_rule and any("flask" in imp for imp in mod.imports.values()))
        )
        if not is_known_target:
            return

        path_expr: ast.expr | None = call.args[0] if len(call.args) >= 1 else None
        if is_flask_rule:
            # Flask signature: add_url_rule(rule, endpoint=None, view_func=None, ...)
            endpoint_expr: ast.expr | None = (
                call.args[2] if len(call.args) >= 3 else None
            )
        else:
            endpoint_expr = call.args[1] if len(call.args) >= 2 else None
        methods: list[str] = []
        tags: list[str] = []
        deps: list[tuple[str, ast.expr, int]] = []
        response_model: str | None = None
        response_class: str | None = None
        status_code: str | None = None
        explicit_summary: str | None = None
        deprecated = False

        for kw in call.keywords:
            if kw.arg in ("path", "rule") and path_expr is None:
                path_expr = kw.value
            elif kw.arg in ("endpoint", "view_func") and not (
                is_flask_rule and kw.arg == "endpoint"
            ):
                if endpoint_expr is None:
                    endpoint_expr = kw.value
            elif kw.arg == "methods" and not is_websocket:
                methods = [m.upper() for m in _eval_str_list(kw.value, mod.string_consts)]
            elif kw.arg == "tags":
                tags = _eval_str_list(kw.value, mod.string_consts)
            elif kw.arg == "dependencies":
                deps.extend(_extract_depends_from_list(kw.value, mod))
            elif kw.arg == "response_model":
                response_model = self._format_response_model(kw.value)
            elif kw.arg == "response_class":
                response_class = _expr_label(kw.value).rsplit(".", 1)[-1] or None
            elif kw.arg == "status_code":
                status_code = self._format_status_code(kw.value)
            elif kw.arg == "summary":
                explicit_summary = _eval_str_expr(kw.value, mod.string_consts)
            elif kw.arg == "deprecated":
                deprecated = isinstance(kw.value, ast.Constant) and bool(kw.value.value)

        if is_websocket:
            methods = ["WS"]
        elif not methods:
            methods = ["GET"]

        mod.api_route_calls.append(
            PendingApiRouteCall(
                module=mod.module,
                file=mod.file,
                target_var=target_var,
                path_expr=path_expr,
                endpoint_expr=endpoint_expr,
                methods=methods,
                tags=tags,
                dependencies=deps,
                line=call.lineno,
                local_funcs=dict(local_funcs) if local_funcs else {},
                response_model=response_model,
                response_class=response_class,
                status_code=status_code,
                explicit_summary=explicit_summary,
                deprecated=deprecated,
                framework="flask" if is_flask_rule else "fastapi",
            )
        )

    def _check_app_hook_call(self, mod: ModuleIndex, call: ast.Call) -> None:
        # Handle curried registration: `app.errorhandler(Exc)(handler)` or `app.exception_handler(Exc)(handler)`.
        if (
            isinstance(call.func, ast.Call)
            and isinstance(call.func.func, ast.Attribute)
            and call.func.func.attr in ("errorhandler", "exception_handler")
        ):
            target_var = _dotted_name(call.func.func.value)
            if target_var and (
                target_var in mod.fastapi_vars
                or target_var in mod.flask_vars
                or target_var in mod.blueprint_vars
                or any("fastapi" in imp or "flask" in imp for imp in mod.imports.values())
            ):
                exc_expr = call.func.args[0] if call.func.args else None
                if exc_expr is None:
                    for kw in call.func.keywords:
                        if kw.arg in (
                            "exc_class_or_status_code",
                            "code_or_exception",
                        ):
                            exc_expr = kw.value
                            break
                handler_expr = call.args[0] if call.args else None
                if handler_expr is not None:
                    self._record_hook(
                        "exception_handler",
                        _expr_label(handler_expr),
                        mod.file,
                        call.lineno,
                        target=_expr_label(exc_expr) if exc_expr is not None else None,
                    )
            return

        if not isinstance(call.func, ast.Attribute):
            return
        attr = call.func.attr
        if attr not in (
            "add_middleware",
            "add_exception_handler",
            "add_event_handler",
            "register_error_handler",
        ):
            return
        target_var = _dotted_name(call.func.value)
        if not target_var:
            return
        is_known_target = (
            target_var in mod.fastapi_vars
            or target_var in mod.flask_vars
            or target_var in mod.blueprint_vars
            or any("fastapi" in imp for imp in mod.imports.values())
            or (
                attr == "register_error_handler"
                and any("flask" in imp for imp in mod.imports.values())
            )
        )
        if not is_known_target:
            return

        if attr == "add_middleware":
            mw_expr = call.args[0] if call.args else None
            if mw_expr is None:
                for kw in call.keywords:
                    if kw.arg == "middleware_class":
                        mw_expr = kw.value
                        break
            if mw_expr is not None:
                self._record_hook(
                    "middleware",
                    _expr_label(mw_expr),
                    mod.file,
                    call.lineno,
                )
            return

        if attr == "add_event_handler":
            ev_expr = call.args[0] if len(call.args) >= 1 else None
            handler_expr = call.args[1] if len(call.args) >= 2 else None
            for kw in call.keywords:
                if kw.arg == "event_type" and ev_expr is None:
                    ev_expr = kw.value
                elif kw.arg == "func" and handler_expr is None:
                    handler_expr = kw.value
            if handler_expr is not None:
                ev_target = None
                if ev_expr is not None:
                    ev_target = _eval_str_expr(ev_expr, mod.string_consts) or _expr_label(
                        ev_expr
                    )
                self._record_hook(
                    "lifespan",
                    _expr_label(handler_expr),
                    mod.file,
                    call.lineno,
                    target=ev_target,
                )
            return

        exc_expr = call.args[0] if len(call.args) >= 1 else None
        handler_expr = call.args[1] if len(call.args) >= 2 else None
        for kw in call.keywords:
            if (
                kw.arg in ("exc_class_or_status_code", "code_or_exception")
                and exc_expr is None
            ):
                exc_expr = kw.value
            elif kw.arg in ("handler", "f") and handler_expr is None:
                handler_expr = kw.value
        if handler_expr is not None:
            self._record_hook(
                "exception_handler",
                _expr_label(handler_expr),
                mod.file,
                call.lineno,
                target=_expr_label(exc_expr) if exc_expr is not None else None,
            )

    def _format_response_model(self, expr: ast.expr) -> str | None:
        try:
            text = ast.unparse(expr).strip()
        except Exception:
            return None
        if not text or text == "None":
            return None
        return text if len(text) <= 80 else text[:77] + "..."

    def _format_status_code(self, expr: ast.expr) -> str | None:
        if isinstance(expr, ast.Constant) and isinstance(expr.value, int):
            return str(expr.value)
        dotted = _dotted_name(expr)
        if dotted:
            return dotted
        try:
            text = ast.unparse(expr).strip()
        except Exception:
            return None
        return text or None

    def _collect_route_decorators(
        self,
        mod: ModuleIndex,
        stmt: ast.FunctionDef | ast.AsyncFunctionDef,
        fn: FunctionRecord,
    ) -> None:
        for dec in stmt.decorator_list:
            # Bare Flask lifecycle decorators like `@app.before_request` / `@bp.after_request`
            if isinstance(dec, ast.Attribute) and dec.attr in (
                "before_app_request",
                "before_request",
                "after_request",
                "teardown_request",
                "teardown_appcontext",
            ):
                target_var = _dotted_name(dec.value)
                if target_var and (
                    target_var in mod.flask_vars
                    or target_var in mod.blueprint_vars
                    or any("flask" in imp for imp in mod.imports.values())
                ):
                    if dec.attr.startswith("before_"):
                        mod.before_request_hooks.append((target_var, dec.attr, fn))
                    hook_kind = (
                        "lifespan"
                        if dec.attr.startswith("teardown_")
                        else "middleware"
                    )
                    self._record_hook(
                        hook_kind,
                        fn.name,
                        mod.file,
                        dec.lineno,
                        target=dec.attr,
                    )
                continue
            if not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute):
                continue
            attr = dec.func.attr
            if attr in ("middleware", "exception_handler", "on_event", "errorhandler"):
                target_var = _dotted_name(dec.func.value)
                if target_var and (
                    target_var in mod.fastapi_vars
                    or target_var in mod.flask_vars
                    or target_var in mod.blueprint_vars
                    or any("fastapi" in imp for imp in mod.imports.values())
                    or (
                        attr == "errorhandler"
                        and any("flask" in imp for imp in mod.imports.values())
                    )
                ):
                    if attr == "middleware":
                        mw_type_expr = dec.args[0] if dec.args else None
                        if mw_type_expr is None:
                            for kw in dec.keywords:
                                if kw.arg == "middleware_type":
                                    mw_type_expr = kw.value
                                    break
                        mw_target = (
                            _eval_str_expr(mw_type_expr, mod.string_consts)
                            if mw_type_expr is not None
                            else None
                        )
                        self._record_hook(
                            "middleware",
                            fn.name,
                            mod.file,
                            dec.lineno,
                            target=mw_target,
                        )
                    elif attr == "on_event":
                        ev_expr = dec.args[0] if dec.args else None
                        if ev_expr is None:
                            for kw in dec.keywords:
                                if kw.arg == "event_type":
                                    ev_expr = kw.value
                                    break
                        ev_target = None
                        if ev_expr is not None:
                            ev_target = _eval_str_expr(
                                ev_expr, mod.string_consts
                            ) or _expr_label(ev_expr)
                        self._record_hook(
                            "lifespan",
                            fn.name,
                            mod.file,
                            dec.lineno,
                            target=ev_target,
                        )
                    else:
                        exc_expr = dec.args[0] if dec.args else None
                        if exc_expr is None:
                            for kw in dec.keywords:
                                if kw.arg == "exc_class_or_status_code":
                                    exc_expr = kw.value
                                    break
                        self._record_hook(
                            "exception_handler",
                            fn.name,
                            mod.file,
                            dec.lineno,
                            target=_expr_label(exc_expr) if exc_expr is not None else None,
                        )
                continue
            if attr not in HTTP_DECORATOR_METHODS and attr not in ("api_route", "route"):
                continue
            target_var = _dotted_name(dec.func.value)
            if not target_var:
                continue
            has_flask_import = any("flask" in imp for imp in mod.imports.values())
            has_fastapi_import = any("fastapi" in imp for imp in mod.imports.values())
            is_flask_target = (
                target_var in mod.flask_vars
                or target_var in mod.blueprint_vars
                or (attr == "route" and has_flask_import)
                or (has_flask_import and not has_fastapi_import)
            )
            # Only treat as FastAPI/Flask route if target_var is a known app/router/blueprint or file imports the framework.
            is_known_target = (
                target_var in mod.fastapi_vars
                or target_var in mod.router_vars
                or target_var in mod.flask_vars
                or target_var in mod.blueprint_vars
                or has_fastapi_import
                or has_flask_import
            )
            # The target may be a router imported from another module; that is confirmed later.
            if not is_known_target and not (
                target_var in mod.imports
                or any(target_var == name for name, _, _ in mod.custom_router_assigns)
            ):
                continue

            path_expr: ast.expr | None = dec.args[0] if dec.args else None
            methods: list[str] = (
                [HTTP_DECORATOR_METHODS[attr]] if attr in HTTP_DECORATOR_METHODS else []
            )
            tags: list[str] = []
            deps: list[tuple[str, ast.expr, int]] = []
            response_model: str | None = None
            response_class: str | None = None
            status_code: str | None = None
            explicit_summary: str | None = None
            deprecated = False

            for kw in dec.keywords:
                if kw.arg in ("path", "rule") and path_expr is None:
                    path_expr = kw.value
                elif kw.arg == "methods" and attr in ("api_route", "route"):
                    methods = [m.upper() for m in _eval_str_list(kw.value, mod.string_consts)]
                elif kw.arg == "tags":
                    tags = _eval_str_list(kw.value, mod.string_consts)
                elif kw.arg == "dependencies":
                    deps.extend(_extract_depends_from_list(kw.value, mod))
                elif kw.arg == "response_model":
                    response_model = self._format_response_model(kw.value)
                elif kw.arg == "response_class":
                    response_class = _expr_label(kw.value).rsplit(".", 1)[-1] or None
                elif kw.arg == "status_code":
                    status_code = self._format_status_code(kw.value)
                elif kw.arg == "summary":
                    explicit_summary = _eval_str_expr(kw.value, mod.string_consts)
                elif kw.arg == "deprecated":
                    deprecated = isinstance(kw.value, ast.Constant) and bool(kw.value.value)

            if attr in ("api_route", "route") and not methods:
                methods = ["GET"]

            if path_expr is None:
                self.warnings.append(
                    f"Skipped route decorator without path in {mod.file}:{dec.lineno}"
                )
                continue

            local_path = _eval_str_expr(path_expr, mod.string_consts)
            deferred_path_expr: ast.expr | None = None
            if local_path is None:
                local_path = ""
                deferred_path_expr = path_expr

            mod.route_hits.append(
                RouteDecoratorHit(
                    module=mod.module,
                    file=mod.file,
                    target_var=target_var,
                    methods=methods,
                    local_path=local_path,
                    decorator_line=dec.lineno,
                    tags=tags,
                    dependencies=deps,
                    handler=fn,
                    response_model=response_model,
                    response_class=response_class,
                    status_code=status_code,
                    explicit_summary=explicit_summary,
                    deprecated=deprecated,
                    framework="flask" if is_flask_target else "fastapi",
                    path_expr=deferred_path_expr,
                    known_target=is_known_target,
                )
            )

    def _is_mount_target(self, target_mod: ModuleIndex, var_name: str) -> bool:
        return var_name in target_mod.router_vars or var_name in target_mod.fastapi_vars

    def _exported_router(
        self, mod_name: str, var_name: str, seen: set[str] | None = None
    ) -> tuple[str, str] | None:
        """Find a router by module and name, following `from .x import router` re-exports."""
        seen = seen or set()
        target_mod = self.modules_by_name.get(mod_name)
        if target_mod is None or target_mod.module in seen:
            return None
        if self._is_mount_target(target_mod, var_name):
            return (target_mod.module, var_name)
        imp = target_mod.imports.get(var_name)
        if not imp or "." not in imp:
            return None
        seen.add(target_mod.module)
        next_mod, next_var = imp.rsplit(".", 1)
        return self._exported_router(next_mod, next_var, seen)

    def _resolve_router_ref(
        self,
        from_mod: ModuleIndex,
        expr: ast.expr,
        scope_imports: dict[str, str] | None = None,
    ) -> tuple[str, str] | None:
        dotted = _dotted_name(expr)
        if not dotted:
            return None
        parts = dotted.split(".")
        imports = {**from_mod.imports, **(scope_imports or {})}
        if len(parts) == 1:
            name = parts[0]
            imp = (scope_imports or {}).get(name)
            if imp is None and self._is_mount_target(from_mod, name):
                return (from_mod.module, name)
            imp = imp or imports.get(name)
            if imp and "." in imp:
                return self._exported_router(*imp.rsplit(".", 1))
            return None

        head, rest = parts[0], parts[1:]
        imp = imports.get(head)
        if imp:
            found = self._exported_router(".".join([imp, *rest[:-1]]), rest[-1])
            if found is not None:
                return found
            # `import app.routers.books` binds `app`, so try the full dotted module too.
            return self._exported_router(".".join(parts[:-1]), rest[-1])
        return None

    def _resolve_class_by_ref(
        self, mod: ModuleIndex, ref_name: str, seen: set[str] | None = None
    ) -> ClassRecord | None:
        seen = seen or set()
        if ref_name in seen or len(seen) > 6:
            return None
        seen.add(ref_name)
        sym, _ = self._resolve_dotted_in_module(mod, ref_name)
        if isinstance(sym, ClassRecord):
            return sym
        if isinstance(sym, FunctionRecord) and sym.return_annotation:
            fn_mod = self.modules_by_name.get(sym.module) or mod
            return self._resolve_class_by_ref(fn_mod, sym.return_annotation, seen)
        return self.classes_by_qualname.get(ref_name)

    def _get_class_str_attr(
        self, cls: ClassRecord, attr: str, seen: set[str] | None = None
    ) -> str | None:
        seen = seen or set()
        if cls.qualname in seen or len(seen) > 6:
            return None
        seen.add(cls.qualname)
        if attr in cls.class_str_attrs:
            return cls.class_str_attrs[attr]
        cls_mod = self.modules_by_name.get(cls.module)
        if not cls_mod:
            return None
        for base_name in cls.base_names:
            base_cls = self._resolve_class_by_ref(cls_mod, base_name)
            if base_cls is not None:
                val = self._get_class_str_attr(base_cls, attr, seen)
                if val is not None:
                    return val
        return None

    def _lookup_class_method(
        self, cls: ClassRecord, method_name: str, seen: set[str] | None = None
    ) -> tuple[ClassRecord, FunctionRecord] | None:
        seen = seen or set()
        if cls.qualname in seen or len(seen) > 6:
            return None
        seen.add(cls.qualname)
        if method_name in cls.methods:
            return cls, cls.methods[method_name]
        cls_mod = self.modules_by_name.get(cls.module)
        if not cls_mod:
            return None
        for base_name in cls.base_names:
            base_cls = self._resolve_class_by_ref(cls_mod, base_name)
            if base_cls is not None:
                found = self._lookup_class_method(base_cls, method_name, seen)
                if found is not None:
                    return found
        return None

    def _resolve_prefix_expr(
        self,
        mod: ModuleIndex,
        expr: ast.expr | None,
        scope_var_types: dict[str, str] | None = None,
    ) -> str | None:
        if expr is None:
            return None
        literal = _eval_str_expr(expr, mod.string_consts)
        if literal is not None:
            return literal
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
            left = self._resolve_prefix_expr(mod, expr.left, scope_var_types)
            right = self._resolve_prefix_expr(mod, expr.right, scope_var_types)
            if left is not None and right is not None:
                return left + right
            return None
        if isinstance(expr, ast.JoinedStr):
            parts: list[str] = []
            for part in expr.values:
                if isinstance(part, ast.Constant) and isinstance(part.value, str):
                    parts.append(part.value)
                elif (
                    isinstance(part, ast.FormattedValue)
                    and part.format_spec is None
                    and part.conversion == -1
                ):
                    val = self._resolve_prefix_expr(mod, part.value, scope_var_types)
                    if val is None:
                        return None
                    parts.append(val)
                else:
                    return None
            return "".join(parts)
        if isinstance(expr, ast.Name):
            imp = mod.imports.get(expr.id)
            if imp and "." in imp:
                tmod_name, attr = imp.rsplit(".", 1)
                tmod = self.modules_by_name.get(tmod_name)
                if tmod and attr in tmod.string_consts:
                    return tmod.string_consts[attr]
            return None
        if isinstance(expr, ast.Attribute):
            dotted = _dotted_name(expr)
            if not dotted:
                return None
            parts = dotted.split(".")
            if len(parts) == 2:
                head, attr = parts
                var_ref = (scope_var_types or {}).get(head) or mod.instance_types.get(head)
                if var_ref:
                    cls = self._resolve_class_by_ref(mod, var_ref)
                    if cls is not None:
                        val = self._get_class_str_attr(cls, attr)
                        if val is not None:
                            return val
                cls = self._resolve_class_by_ref(mod, head)
                if cls is not None:
                    val = self._get_class_str_attr(cls, attr)
                    if val is not None:
                        return val
                imp = mod.imports.get(head)
                if imp:
                    tmod = self.modules_by_name.get(imp)
                    if tmod and attr in tmod.string_consts:
                        return tmod.string_consts[attr]
                    if "." in imp:
                        tmod_name, inst_name = imp.rsplit(".", 1)
                        tmod = self.modules_by_name.get(tmod_name)
                        if tmod and inst_name in tmod.instance_types:
                            cls = self._resolve_class_by_ref(
                                tmod, tmod.instance_types[inst_name]
                            )
                            if cls is not None:
                                val = self._get_class_str_attr(cls, attr)
                                if val is not None:
                                    return val
        return None

    def _guard_dependencies(
        self, fn: FunctionRecord
    ) -> list[tuple[str, ast.expr, int]]:
        """Access-control decorators such as `@jwt_required` or `@auth.login_required`."""
        deps: list[tuple[str, ast.expr, int]] = []
        for dec in fn.node.decorator_list:
            target = dec.func if isinstance(dec, ast.Call) else dec
            dotted = _dotted_name(target)
            if not dotted:
                continue
            leaf = dotted.rsplit(".", 1)[-1]
            if _GUARD_DECORATOR_RE.search(leaf) and "optional" not in leaf:
                deps.append((fn.module, target, dec.lineno))
        return deps

    def _before_request_dependencies(
        self, mod: ModuleIndex, router_key: tuple[str, str]
    ) -> list[tuple[str, ast.expr, int]]:
        """Guards applied to a whole blueprint or app by a `before_request` hook."""
        deps: list[tuple[str, ast.expr, int]] = []
        for hook_mod in self.modules_by_file.values():
            for target_var, _attr, fn in hook_mod.before_request_hooks:
                if router_key != self._resolve_router_ref(
                    hook_mod, ast.Name(id=target_var)
                ):
                    continue
                guards = self._guard_dependencies(fn)
                if guards:
                    deps.append((fn.module, ast.Name(id=fn.name), guards[0][2]))
                    deps.extend(guards)
        return deps

    def _class_attr_dependencies(
        self, fn: FunctionRecord
    ) -> list[tuple[str, ast.expr, int]]:
        """`service: Service = Depends(get_service)` attributes on class-based controllers."""
        deps: list[tuple[str, ast.expr, int]] = []
        for cls in self._class_and_bases(fn.class_qualname):
            cls_mod = self.modules_by_name.get(cls.module)
            if cls_mod is None:
                continue
            for stmt in cls.node.body:
                if not isinstance(stmt, ast.AnnAssign) or stmt.value is None:
                    continue
                call = _is_depends_call(stmt.value, cls_mod)
                if call is not None:
                    target = call.args[0] if call.args else stmt.annotation
                    deps.append((cls.module, target, stmt.lineno))
        return deps

    def _class_and_bases(self, qualname: str | None) -> list[ClassRecord]:
        first = self.classes_by_qualname.get(qualname or "")
        ordered: list[ClassRecord] = []
        pending = [first] if first is not None else []
        while pending:
            cls = pending.pop(0)
            if any(cls.qualname == seen.qualname for seen in ordered):
                continue
            ordered.append(cls)
            cls_mod = self.modules_by_name.get(cls.module)
            for base_name in cls.base_names if cls_mod else []:
                base = self._resolve_class_by_ref(cls_mod, base_name)
                if base is not None:
                    pending.append(base)
        return ordered

    def _discover_routes(self) -> None:
        self._resolve_custom_routers()
        # Resolve imperative add_api_route(...) calls now that all modules are indexed.
        for mod in self.modules_by_file.values():
            for pending in mod.api_route_calls:
                if pending.path_expr is None:
                    self.warnings.append(
                        f"Skipped add_api_route without path in {pending.file}:{pending.line}"
                    )
                    continue
                local_path = self._resolve_prefix_expr(mod, pending.path_expr)
                if local_path is None:
                    self.warnings.append(
                        f"Skipped dynamic route path in {pending.file}:{pending.line}"
                    )
                    continue
                fn_rec: FunctionRecord | None = None
                if (
                    isinstance(pending.endpoint_expr, ast.Name)
                    and pending.endpoint_expr.id in pending.local_funcs
                ):
                    fn_rec = pending.local_funcs[pending.endpoint_expr.id]
                elif pending.endpoint_expr is not None:
                    dotted = _dotted_name(pending.endpoint_expr)
                    if dotted:
                        sym, _ = self._resolve_dotted_in_module(mod, dotted)
                        if isinstance(sym, FunctionRecord):
                            fn_rec = sym
                if fn_rec is None:
                    self.warnings.append(
                        f"Skipped add_api_route without resolvable endpoint in {pending.file}:{pending.line}"
                    )
                    continue
                mod.route_hits.append(
                    RouteDecoratorHit(
                        module=pending.module,
                        file=pending.file,
                        target_var=pending.target_var,
                        methods=pending.methods,
                        local_path=local_path,
                        decorator_line=pending.line,
                        tags=pending.tags,
                        dependencies=pending.dependencies,
                        handler=fn_rec,
                        response_model=pending.response_model,
                        response_class=pending.response_class,
                        status_code=pending.status_code,
                        explicit_summary=pending.explicit_summary,
                        deprecated=pending.deprecated,
                        framework=pending.framework,
                    )
                )

        # Build mount graph: (module, var_name) -> list[(child_key, IncludeRouterCall)]
        children: dict[tuple[str, str], list[tuple[tuple[str, str], IncludeRouterCall]]] = {}
        app_roots: list[tuple[str, str]] = []
        mounted_apps: set[tuple[str, str]] = set()

        for mod in self.modules_by_file.values():
            for app_var in sorted(mod.fastapi_vars):
                app_roots.append((mod.module, app_var))
            for inc in mod.include_calls:
                child_key = self._resolve_router_ref(
                    mod, inc.router_expr, inc.scope_imports
                )
                if child_key is None:
                    continue
                child_mod = self.modules_by_name.get(child_key[0])
                if child_mod and child_key[1] in child_mod.fastapi_vars:
                    mounted_apps.add(child_key)
                parent_key = self._resolve_router_ref(
                    mod, ast.Name(id=inc.parent_var), inc.scope_imports
                )
                if parent_key is None:
                    parent_key = (mod.module, inc.parent_var)
                    # `def register_blueprints(app): ...` receives the app as an argument.
                    if inc.in_function and parent_key not in app_roots:
                        app_roots.append(parent_key)
                children.setdefault(parent_key, []).append((child_key, inc))

        unmounted_roots = [r for r in app_roots if r not in mounted_apps]
        if unmounted_roots:
            app_roots = unmounted_roots

        # Compute inherited mount states for each router key.
        # State: (prefix_chain, tags, dependencies)
        mount_states: dict[
            tuple[str, str],
            list[tuple[list[str], list[str], list[tuple[str, ast.expr, int]]]],
        ] = {}

        for root in app_roots:
            root_mod = self.modules_by_name.get(root[0])
            root_deps = list(root_mod.app_deps.get(root[1], [])) if root_mod else []
            mount_states.setdefault(root, []).append(([], [], root_deps))

        # BFS across include_router edges with cycle guard.
        queue: deque[
            tuple[
                tuple[str, str],
                list[str],
                list[str],
                list[tuple[str, ast.expr, int]],
                frozenset[tuple[str, str]],
            ]
        ] = deque()
        for root in app_roots:
            root_mod = self.modules_by_name.get(root[0])
            root_deps = list(root_mod.app_deps.get(root[1], [])) if root_mod else []
            queue.append((root, [], [], root_deps, frozenset([root])))

        # Routers that nothing includes (or that are included dynamically) start their own tree,
        # so everything below them still gets the prefixes Atlas can see.
        included_keys = {child for edges in children.values() for child, _inc in edges}
        for mod in self.modules_by_file.values():
            for var_name, rdef in mod.router_vars.items():
                key = (mod.module, var_name)
                if key in included_keys or key in mount_states:
                    continue
                own_prefix = rdef.prefix or self._resolve_prefix_expr(mod, rdef.prefix_expr)
                state = (
                    [own_prefix] if own_prefix else [],
                    list(rdef.tags),
                    list(rdef.dependencies),
                )
                mount_states[key] = [state]
                queue.append((key, *state, frozenset([key])))

        while queue:
            cur_key, prefixes, tags, deps, visited = queue.popleft()
            for child_key, inc in children.get(cur_key, []):
                if child_key in visited:
                    continue
                child_mod = self.modules_by_name.get(child_key[0])
                child_router = (
                    child_mod.router_vars.get(child_key[1]) if child_mod else None
                )
                inc_mod = self.modules_by_name.get(inc.module)
                inc_prefix = inc.prefix or (
                    self._resolve_prefix_expr(
                        inc_mod, inc.prefix_expr, inc.scope_var_types
                    )
                    if inc_mod
                    else None
                )
                child_prefix = (
                    child_router.prefix
                    or (
                        self._resolve_prefix_expr(child_mod, child_router.prefix_expr)
                        if child_mod
                        else None
                    )
                    if child_router
                    else None
                )
                # Flask replaces a blueprint's own url_prefix with the one given at registration.
                if inc_prefix and child_mod and child_key[1] in child_mod.blueprint_vars:
                    child_prefix = None
                next_prefixes = list(prefixes)
                if inc_prefix:
                    next_prefixes.append(inc_prefix)
                if child_prefix:
                    next_prefixes.append(child_prefix)

                child_app_deps = (
                    child_mod.app_deps.get(child_key[1], []) if child_mod else []
                )
                next_tags = list(dict.fromkeys([*tags, *inc.tags, *(child_router.tags if child_router else [])]))
                next_deps = [
                    *deps,
                    *inc.dependencies,
                    *(child_router.dependencies if child_router else []),
                    *child_app_deps,
                ]
                mount_states.setdefault(child_key, []).append(
                    (next_prefixes, next_tags, next_deps)
                )
                queue.append(
                    (
                        child_key,
                        next_prefixes,
                        next_tags,
                        next_deps,
                        visited | {child_key},
                    )
                )

        # Fallback for routers not mounted into any FastAPI() instance found in repo.
        for mod in self.modules_by_file.values():
            for var_name, rdef in mod.router_vars.items():
                key = (mod.module, var_name)
                if key not in mount_states:
                    resolved_prefix = rdef.prefix or self._resolve_prefix_expr(
                        mod, rdef.prefix_expr
                    )
                    prefixes = [resolved_prefix] if resolved_prefix else []
                    mount_states[key] = [(prefixes, list(rdef.tags), list(rdef.dependencies))]

        seen_route_ids: set[str] = set()
        for mod in self.modules_by_file.values():
            for hit in mod.route_hits:
                local_path = hit.local_path
                if hit.path_expr is not None and not local_path:
                    resolved_path = self._resolve_prefix_expr(mod, hit.path_expr)
                    if resolved_path is None:
                        self.warnings.append(
                            f"Skipped dynamic route path in {hit.file}:{hit.decorator_line}"
                        )
                        continue
                    local_path = resolved_path
                key = self._resolve_router_ref(mod, ast.Name(id=hit.target_var))
                if key is None:
                    if not hit.known_target:
                        continue
                    key = (hit.module, hit.target_var)
                guard_deps = [
                    *self._guard_dependencies(hit.handler),
                    *self._class_attr_dependencies(hit.handler),
                    *self._before_request_dependencies(mod, key),
                ]
                states = mount_states.get(key) or [([], [], [])]
                doc_first = None
                raw_doc = ast.get_docstring(hit.handler.node)
                if raw_doc:
                    first_line = raw_doc.strip().splitlines()[0].strip()
                    if first_line:
                        doc_first = first_line

                for prefixes, inherited_tags, inherited_deps in states:
                    full_path = join_paths([*prefixes, local_path])
                    combined_tags = list(dict.fromkeys([*inherited_tags, *hit.tags]))
                    combined_deps = [*inherited_deps, *hit.dependencies, *guard_deps]

                    for method in hit.methods:
                        rid = _short_id(
                            f"{method}:{full_path}:{hit.file}:{hit.decorator_line}"
                        )
                        if rid in seen_route_ids:
                            continue
                        seen_route_ids.add(rid)
                        resolved_response_class = hit.response_class
                        if resolved_response_class is None:
                            for body_stmt in _iter_body_statements(
                                hit.handler.node.body
                            ):
                                if isinstance(body_stmt, ast.Return) and isinstance(
                                    body_stmt.value, ast.Call
                                ):
                                    callee = _dotted_name(body_stmt.value.func)
                                    if callee:
                                        tail = callee.rsplit(".", 1)[-1]
                                        if tail.endswith("Response") and tail != "Response":
                                            resolved_response_class = tail
                                            break
                        summary = RouteSummary(
                            id=rid,
                            method=method,
                            path=full_path,
                            local_path=local_path,
                            handler_name=hit.handler.name,
                            file=hit.file,
                            line=hit.handler.line,
                            decorator_line=hit.decorator_line,
                            tags=combined_tags,
                            summary=hit.explicit_summary or doc_first,
                            response_model=hit.response_model,
                            response_class=resolved_response_class,
                            status_code=hit.status_code,
                            deprecated=hit.deprecated,
                            is_async=isinstance(hit.handler.node, ast.AsyncFunctionDef),
                            framework=hit.framework,  # type: ignore[arg-type]
                            github_url=self.github_line_url(
                                hit.file, hit.decorator_line
                            ),
                            prefix_chain=[p for p in prefixes if p],
                        )
                        entry = RouteEntry(
                            summary=summary,
                            handler=hit.handler,
                            dependencies=combined_deps,
                        )
                        self.routes.append(entry)
                        self.routes_by_id[rid] = entry

        self._index_django_middleware()
        self._discover_django_routes(seen_route_ids)
        self._discover_starlette_routes(seen_route_ids)

        self.routes.sort(
            key=lambda r: (
                r.summary.path,
                r.summary.method,
                r.summary.file,
                r.summary.decorator_line,
            )
        )
        self.hooks.sort(key=lambda h: (h.kind, h.file, h.line, h.name))

    def build_summary(self, analysis_id: str, truncated_files: bool = False) -> AnalysisSummary:
        frameworks = sorted({entry.summary.framework for entry in self.routes})
        return AnalysisSummary(
            analysis_id=analysis_id,
            repo=self.repo,
            stats=AnalysisStats(
                files_total=len(self.files),
                files_parsed=self.files_parsed,
                files_skipped=self.files_skipped,
                routes_found=len(self.routes),
                truncated_files=truncated_files,
            ),
            frameworks=frameworks,
            warnings=self.warnings,
            hooks=self.hooks,
            routes=[entry.summary for entry in self.routes],
        )

    def _follow_reexport(self, qualname: str, seen: set[str] | None = None) -> str:
        seen = seen or set()
        if qualname in seen or len(seen) > 6:
            return qualname
        seen.add(qualname)
        if qualname in self.functions_by_qualname or qualname in self.classes_by_qualname:
            return qualname
        if "." not in qualname:
            return qualname
        mod_name, attr = qualname.rsplit(".", 1)
        mod = self.modules_by_name.get(mod_name)
        if mod and attr in mod.imports:
            return self._follow_reexport(mod.imports[attr], seen)
        return qualname

    def _resolve_dotted_in_module(
        self, mod: ModuleIndex, dotted: str
    ) -> tuple[FunctionRecord | ClassRecord | None, str | None]:
        """Resolve a dotted expression inside `mod` to a repo function/class or external label."""
        parts = dotted.split(".")
        head, tail = parts[0], parts[1:]

        if len(parts) == 1:
            if head in mod.functions:
                return mod.functions[head], None
            if head in mod.classes:
                return mod.classes[head], None
            if head in mod.imports:
                target = self._follow_reexport(mod.imports[head])
                if target in self.functions_by_qualname:
                    return self.functions_by_qualname[target], None
                if target in self.classes_by_qualname:
                    return self.classes_by_qualname[target], None
                return None, f"External import: {target}"
            return None, None

        # Multi-part dotted expression: e.g. `catalog.search_books` or `app.services.catalog.search_books`
        if head in mod.imports:
            base = mod.imports[head]
            candidate = self._follow_reexport(".".join([base, *tail]))
            if candidate in self.functions_by_qualname:
                return self.functions_by_qualname[candidate], None
            if candidate in self.classes_by_qualname:
                return self.classes_by_qualname[candidate], None
            # Check if `base` is a class in repo and `tail` is a method.
            resolved_base = self._follow_reexport(base)
            if resolved_base in self.classes_by_qualname and len(tail) == 1:
                cls = self.classes_by_qualname[resolved_base]
                found = self._lookup_class_method(cls, tail[0])
                if found is not None:
                    return found[1], None
            # Check if base is an external package.
            if resolved_base.split(".")[0] not in self._top_level_names:
                return None, f"External import: {candidate}"
            return None, None

        # Direct module path starting with `head` (from `import app.services.catalog`).
        full_candidate = self._follow_reexport(dotted)
        if full_candidate in self.functions_by_qualname:
            return self.functions_by_qualname[full_candidate], None
        if full_candidate in self.classes_by_qualname:
            return self.classes_by_qualname[full_candidate], None
        if head in mod.classes and len(tail) == 1:
            cls = mod.classes[head]
            found = self._lookup_class_method(cls, tail[0])
            if found is not None:
                return found[1], None
        return None, None

    def _resolve_annotated_alias(
        self, mod: ModuleIndex, expr: ast.expr, depth: int = 0
    ) -> tuple[ModuleIndex, ast.expr] | None:
        if depth > 4:
            return None
        expr = _unwrap_optional_annotation(expr)
        if self._is_annotated_expr(expr, mod):
            return (mod, expr)
        if isinstance(expr, ast.Attribute):
            # Aliases used through their module, such as `auth.OrdersRead`.
            owner_ref = _dotted_name(expr.value)
            owner = self._module_from_ref(mod, owner_ref) if owner_ref else None
            if owner is None or owner is mod:
                return None
            return self._resolve_annotated_alias(owner, ast.Name(id=expr.attr), depth + 1)
        if isinstance(expr, ast.Name):
            if expr.id in mod.annotated_aliases:
                target_expr = mod.annotated_aliases[expr.id]
                if self._is_annotated_expr(target_expr, mod):
                    return (mod, target_expr)
                return self._resolve_annotated_alias(mod, target_expr, depth + 1)
            if expr.id in mod.imports:
                target = self._follow_reexport(mod.imports[expr.id])
                if "." in target:
                    t_mod_name, t_attr = target.rsplit(".", 1)
                    t_mod = self.modules_by_name.get(t_mod_name)
                    if t_mod and t_attr in t_mod.annotated_aliases:
                        target_expr = t_mod.annotated_aliases[t_attr]
                        if self._is_annotated_expr(target_expr, t_mod):
                            return (t_mod, target_expr)
                        return self._resolve_annotated_alias(
                            t_mod, target_expr, depth + 1
                        )
        return None

    def _extract_param_dependencies(
        self, fn: FunctionRecord
    ) -> list[tuple[str, ast.expr, int]]:
        mod = self.modules_by_name.get(fn.module)
        if not mod:
            return []
        deps: list[tuple[str, ast.expr, int]] = []
        args = fn.node.args

        pos_args = [*args.posonlyargs, *args.args]
        pos_defaults = [None] * (len(pos_args) - len(args.defaults)) + list(
            args.defaults
        )
        pairs: list[tuple[ast.arg, ast.expr | None]] = list(zip(pos_args, pos_defaults))
        pairs.extend(zip(args.kwonlyargs, args.kw_defaults))

        for arg, default in pairs:
            # 1) Default `param = Depends(target)` or `param: T = Depends()`
            if default is not None:
                call = _is_depends_call(default, mod)
                if call is not None:
                    dep_expr = None
                    if call.args:
                        dep_expr = call.args[0]
                    else:
                        for kw in call.keywords:
                            if kw.arg == "dependency":
                                dep_expr = kw.value
                                break
                    if dep_expr is None and arg.annotation is not None:
                        ann_mod = mod
                        candidate_ann = arg.annotation
                        resolved_ann = self._resolve_annotated_alias(mod, candidate_ann)
                        if resolved_ann is not None:
                            ann_mod, ann_expr = resolved_ann
                            if (
                                isinstance(ann_expr, ast.Subscript)
                                and isinstance(ann_expr.slice, ast.Tuple)
                                and ann_expr.slice.elts
                            ):
                                candidate_ann = ann_expr.slice.elts[0]
                        deps.append(
                            (
                                ann_mod.module,
                                _unwrap_optional_annotation(candidate_ann),
                                call.lineno,
                            )
                        )
                        continue
                    if dep_expr is not None:
                        deps.append((mod.module, dep_expr, call.lineno))
                        continue

            # 2) Annotated metadata: `Annotated[T, Depends(target)]` or imported alias `DbDep`
            if arg.annotation is not None:
                resolved_ann = self._resolve_annotated_alias(mod, arg.annotation)
                if resolved_ann is not None:
                    ann_mod, ann_expr = resolved_ann
                    if isinstance(ann_expr, ast.Subscript) and isinstance(
                        ann_expr.slice, ast.Tuple
                    ):
                        for meta in ann_expr.slice.elts[1:]:
                            call = _is_depends_call(meta, ann_mod)
                            if call is not None:
                                dep_expr = call.args[0] if call.args else None
                                if dep_expr is None:
                                    for kw in call.keywords:
                                        if kw.arg == "dependency":
                                            dep_expr = kw.value
                                            break
                                if dep_expr is None and ann_expr.slice.elts:
                                    dep_expr = _unwrap_optional_annotation(
                                        ann_expr.slice.elts[0]
                                    )
                                if dep_expr is not None:
                                    deps.append(
                                        (
                                            ann_mod.module,
                                            dep_expr,
                                            getattr(arg, "lineno", fn.line),
                                        )
                                    )
        return deps

    def _infer_class_from_dep_expr(
        self, dep_mod: ModuleIndex, dep_expr: ast.expr
    ) -> ClassRecord | None:
        dotted = _dotted_name(dep_expr)
        if dotted:
            sym, _ = self._resolve_dotted_in_module(dep_mod, dotted)
            if isinstance(sym, ClassRecord):
                return sym
            if isinstance(sym, FunctionRecord) and sym.return_annotation:
                fn_mod = self.modules_by_name.get(sym.module) or dep_mod
                return self._resolve_class_by_ref(fn_mod, sym.return_annotation)
            return None

        if isinstance(dep_expr, ast.Call):
            fn_dotted = _dotted_name(dep_expr.func)
            if fn_dotted:
                sym, _ = self._resolve_dotted_in_module(dep_mod, fn_dotted)
                if isinstance(sym, ClassRecord):
                    return sym
            for call_arg in [*dep_expr.args, *(kw.value for kw in dep_expr.keywords)]:
                arg_dotted = _dotted_name(call_arg)
                if arg_dotted:
                    arg_sym, _ = self._resolve_dotted_in_module(dep_mod, arg_dotted)
                    if isinstance(arg_sym, ClassRecord):
                        return arg_sym
            if fn_dotted:
                sym, _ = self._resolve_dotted_in_module(dep_mod, fn_dotted)
                if isinstance(sym, FunctionRecord) and sym.return_annotation:
                    fn_mod = self.modules_by_name.get(sym.module) or dep_mod
                    return self._resolve_class_by_ref(fn_mod, sym.return_annotation)
        return None

    def _collect_local_types(
        self, fn: FunctionRecord, mod: ModuleIndex
    ) -> dict[str, ClassRecord]:
        local_types: dict[str, ClassRecord] = {}
        args = fn.node.args
        pos_args = [*args.posonlyargs, *args.args]
        pos_defaults = [None] * (len(pos_args) - len(args.defaults)) + list(
            args.defaults
        )
        param_pairs: list[tuple[ast.arg, ast.expr | None]] = [
            *zip(pos_args, pos_defaults),
            *zip(args.kwonlyargs, args.kw_defaults),
        ]

        for arg, default in param_pairs:
            if arg.annotation is not None:
                ann = _unwrap_optional_annotation(arg.annotation)
                if self._is_annotated_expr(ann, mod) and isinstance(ann, ast.Subscript):
                    if isinstance(ann.slice, ast.Tuple) and ann.slice.elts:
                        ann = _unwrap_optional_annotation(ann.slice.elts[0])
                dotted = _dotted_name(ann)
                if dotted:
                    sym, _ = self._resolve_dotted_in_module(mod, dotted)
                    if isinstance(sym, ClassRecord):
                        local_types[arg.arg] = sym
                        continue

            # Infer class type from `Depends(...)` / `Security(...)` defaults or `Annotated` aliases.
            if default is not None:
                call = _is_depends_call(default, mod)
                if call is not None:
                    dep_expr = call.args[0] if call.args else None
                    if dep_expr is None:
                        for kw in call.keywords:
                            if kw.arg == "dependency":
                                dep_expr = kw.value
                                break
                    if dep_expr is not None:
                        inferred = self._infer_class_from_dep_expr(mod, dep_expr)
                        if inferred is not None:
                            local_types[arg.arg] = inferred
                            continue

            if arg.annotation is not None:
                resolved_ann = self._resolve_annotated_alias(mod, arg.annotation)
                if resolved_ann is not None:
                    ann_mod, ann_expr = resolved_ann
                    if isinstance(ann_expr, ast.Subscript) and isinstance(
                        ann_expr.slice, ast.Tuple
                    ):
                        for meta in ann_expr.slice.elts[1:]:
                            call = _is_depends_call(meta, ann_mod)
                            if call is not None:
                                dep_expr = call.args[0] if call.args else None
                                if dep_expr is None:
                                    for kw in call.keywords:
                                        if kw.arg == "dependency":
                                            dep_expr = kw.value
                                            break
                                if dep_expr is not None:
                                    inferred = self._infer_class_from_dep_expr(
                                        ann_mod, dep_expr
                                    )
                                    if inferred is not None:
                                        local_types[arg.arg] = inferred
                                        break

        for stmt in _iter_body_statements(fn.node.body):
            target_name: str | None = None
            value: ast.expr | None = None
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
                if isinstance(stmt.targets[0], ast.Name):
                    target_name = stmt.targets[0].id
                    value = stmt.value
            elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                target_name = stmt.target.id
                value = stmt.value
            if target_name and isinstance(value, ast.Call):
                dotted = _dotted_name(value.func)
                if dotted:
                    sym, _ = self._resolve_dotted_in_module(mod, dotted)
                    if isinstance(sym, ClassRecord):
                        local_types[target_name] = sym
        return local_types

    def _collect_background_task_vars(
        self, fn: FunctionRecord, mod: ModuleIndex
    ) -> set[str]:
        """Identify parameters bound to FastAPI BackgroundTasks."""
        bg_vars: set[str] = set()
        args = fn.node.args
        all_args = [*args.posonlyargs, *args.args, *args.kwonlyargs]
        for arg in all_args:
            if arg.annotation is not None:
                ann = arg.annotation
                if self._is_annotated_expr(ann, mod) and isinstance(ann, ast.Subscript):
                    if isinstance(ann.slice, ast.Tuple) and ann.slice.elts:
                        ann = ann.slice.elts[0]
                dotted = _dotted_name(ann)
                if dotted and dotted.split(".")[-1] == "BackgroundTasks":
                    bg_vars.add(arg.arg)
                    continue
            if arg.arg in {"background_tasks", "bg_tasks"}:
                bg_vars.add(arg.arg)
        return bg_vars

    def _extract_background_task_expr(
        self, call: ast.Call, bg_vars: set[str]
    ) -> ast.expr | None:
        if (
            not isinstance(call.func, ast.Attribute)
            or call.func.attr != "add_task"
            or not isinstance(call.func.value, ast.Name)
            or call.func.value.id not in bg_vars
        ):
            return None
        if call.args:
            return call.args[0]
        for kw in call.keywords:
            if kw.arg == "func":
                return kw.value
        return None

    def _resolve_background_task_expr(
        self,
        mod: ModuleIndex,
        task_expr: ast.expr,
        local_types: dict[str, ClassRecord],
    ) -> tuple[FunctionRecord | ClassRecord | None, str | None, str]:
        dotted = _dotted_name(task_expr)
        if not dotted:
            return None, "Dynamic background task expression", _expr_label(task_expr)
        parts = dotted.split(".")
        if len(parts) == 2 and parts[0] in local_types:
            cls = local_types[parts[0]]
            found = self._lookup_class_method(cls, parts[1])
            if found is not None:
                owner_cls, mrec = found
                return mrec, None, f"{owner_cls.name}.{mrec.name}"
            return None, f"Method {parts[1]} not found on {cls.name}", dotted
        sym, ext_reason = self._resolve_dotted_in_module(mod, dotted)
        if sym is not None:
            label = (
                f"{sym.class_qualname.split('.')[-1]}.{sym.name}"
                if isinstance(sym, FunctionRecord) and sym.class_qualname
                else sym.name
            )
            return sym, None, label
        reason = ext_reason or f"Definition not found in repository: {dotted}"
        return None, reason, dotted

    def _extract_returned_callables(
        self, fn: FunctionRecord, mod: ModuleIndex
    ) -> list[tuple[FunctionRecord | ClassRecord, int]]:
        """Find repository functions or classes returned by a dependency factory."""
        nested_fns: dict[str, FunctionRecord] = {}
        for stmt in fn.node.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                nested_fns[stmt.name] = FunctionRecord(
                    qualname=f"{fn.qualname}.{stmt.name}",
                    name=stmt.name,
                    module=mod.module,
                    file=mod.file,
                    line=stmt.lineno,
                    end_line=getattr(stmt, "end_lineno", stmt.lineno) or stmt.lineno,
                    node=stmt,
                )

        def _unpack_candidates(expr: ast.expr | None) -> list[ast.expr]:
            if expr is None:
                return []
            if isinstance(expr, ast.IfExp):
                return [*_unpack_candidates(expr.body), *_unpack_candidates(expr.orelse)]
            return [expr]

        results: list[tuple[FunctionRecord | ClassRecord, int]] = []
        seen_qualnames: set[str] = set()
        for stmt in _iter_body_statements(fn.node.body):
            if not isinstance(stmt, ast.Return) or stmt.value is None:
                continue
            for cand in _unpack_candidates(stmt.value):
                sym: FunctionRecord | ClassRecord | None = None
                if isinstance(cand, ast.Name) and cand.id in nested_fns:
                    sym = nested_fns[cand.id]
                else:
                    dotted = _dotted_name(cand)
                    if dotted:
                        sym, _ = self._resolve_dotted_in_module(mod, dotted)
                if sym is not None and sym.qualname not in seen_qualnames:
                    seen_qualnames.add(sym.qualname)
                    results.append((sym, stmt.lineno))
        return results

    def _resolve_call_target(
        self,
        caller: FunctionRecord,
        mod: ModuleIndex,
        call: ast.Call,
        local_types: dict[str, ClassRecord],
    ) -> tuple[FunctionRecord | ClassRecord | None, str | None, str, bool]:
        """Return (resolved_symbol, unresolved_reason, display_label, should_ignore)."""
        dotted = _dotted_name(call.func)
        if not dotted:
            if (
                isinstance(call.func, ast.Attribute)
                and call.func.attr in _PURE_STDLIB_METHODS
                and _is_pure_literal_receiver(call.func.value)
            ):
                return None, None, _expr_label(call.func), True
            if isinstance(call.func, ast.Attribute) and isinstance(
                call.func.value, ast.Call
            ):
                return (
                    None,
                    "Chained call on unresolved return value",
                    _expr_label(call.func),
                    False,
                )
            return None, "Dynamic call expression", _expr_label(call.func), False

        parts = dotted.split(".")
        if len(parts) == 1:
            name = parts[0]
            if name in _BUILTIN_NAMES and name not in mod.functions and name not in mod.classes:
                return None, None, name, True
            sym, ext_reason = self._resolve_dotted_in_module(mod, name)
            if sym is not None:
                return sym, None, sym.name, False
            if ext_reason:
                return None, ext_reason, name, False
            return None, f"Definition not found in repository: {name}", name, False

        head = parts[0]
        # `self.method(...)` or `cls.method(...)`
        if head in ("self", "cls") and caller.class_qualname and len(parts) == 2:
            cls = self.classes_by_qualname.get(caller.class_qualname)
            if cls:
                found = self._lookup_class_method(cls, parts[1])
                if found is not None:
                    owner_cls, mrec = found
                    return mrec, None, f"{owner_cls.name}.{mrec.name}", False
            return None, f"Unresolved method on {head}: {dotted}", dotted, False

        # Local variable bound to a known repo class: `service.add_book(...)`
        if head in local_types and len(parts) == 2:
            cls = local_types[head]
            found = self._lookup_class_method(cls, parts[1])
            if found is not None:
                owner_cls, mrec = found
                return mrec, None, f"{owner_cls.name}.{mrec.name}", False
            return None, f"Method {parts[1]} not found on {cls.name}", dotted, False

        # Direct module / imported symbol call.
        sym, ext_reason = self._resolve_dotted_in_module(mod, dotted)
        if sym is not None:
            label = (
                f"{sym.class_qualname.split('.')[-1]}.{sym.name}"
                if isinstance(sym, FunctionRecord) and sym.class_qualname
                else sym.name
            )
            return sym, None, label, False
        if ext_reason:
            return None, ext_reason, dotted, False

        # Ignore pure stdlib helper methods when receiver isn't a repo module/class.
        if parts[-1] in _PURE_STDLIB_METHODS:
            return None, None, dotted, True

        return None, f"Unresolved attribute call: {dotted}", dotted, False

    def direct_dependency_labels(self, route_id: str) -> list[str]:
        """Source text of everything injected into a route, regardless of graph size limits."""
        entry = self.routes_by_id[route_id]
        deps = [*entry.dependencies, *self._extract_param_dependencies(entry.handler)]
        labels: list[str] = []
        for module, expr, _line in deps:
            label = _expr_label(expr)
            dep_mod = self.modules_by_name.get(module)
            factory = self._instance_factory(dep_mod, label) if dep_mod else None
            labels.append(f"{label} {factory[1]}" if factory is not None else label)
        return labels

    def dependency_param_names(self, graph: RouteGraph) -> set[str] | None:
        """Parameters read by a route's dependencies, or None when some are unknown."""
        if graph.truncated:
            return None
        names: set[str] = set()
        for node in graph.nodes:
            if node.kind == "unresolved":
                continue
            fn = self.functions_by_qualname.get(node.qualname)
            cls = self.classes_by_qualname.get(node.qualname)
            if fn is None and cls is not None:
                found = self._lookup_class_method(cls, "__init__")
                if found is None:
                    # Dataclass or Pydantic model used as a dependency: fields are parameters.
                    names.update(
                        stmt.target.id
                        for owner in self._class_and_bases(cls.qualname)
                        for stmt in owner.node.body
                        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)
                    )
                    continue
                fn = found[1]
            if fn is None:
                continue
            args = fn.node.args
            names.update(a.arg for a in [*args.posonlyargs, *args.args, *args.kwonlyargs])
            if any(
                isinstance(sub, ast.Attribute)
                and sub.attr in ("path_params", "view_args", "kwargs")
                for sub in ast.walk(fn.node)
            ):
                return None
        if any(edge.kind == "unresolved_depends" for edge in graph.edges):
            return None
        return names

    def extract_route_params(self, route_id: str) -> list[RouteParam]:
        """Classify a route handler's signature parameters as path, depends, or input."""
        entry = self.routes_by_id.get(route_id)
        if entry is None:
            return []
        handler = entry.handler
        mod = self.modules_by_name.get(handler.module)
        path_names = set(
            re.findall(
                r"\{([A-Za-z_][A-Za-z0-9_]*)(?::[^}]*)?\}",
                entry.summary.path,
            )
        )
        flask_converters: dict[str, str | None] = {}
        for pname, conv in re.findall(
            r"\{([A-Za-z_][A-Za-z0-9_]*):([^}]+)\}",
            entry.summary.path,
        ):
            flask_converters[pname] = conv
        for conv, pname in re.findall(
            r"<(?:([A-Za-z_][A-Za-z0-9_]*):)?([A-Za-z_][A-Za-z0-9_]*)>",
            entry.summary.path,
        ):
            path_names.add(pname)
            flask_converters[pname] = conv or "string"
        for pname in re.findall(
            r"\(\?P<([A-Za-z_][A-Za-z0-9_]*)>",
            entry.summary.path,
        ):
            path_names.add(pname)
        args = handler.node.args
        pos_args = [*args.posonlyargs, *args.args]
        pos_defaults = [None] * (len(pos_args) - len(args.defaults)) + list(
            args.defaults
        )
        pairs: list[tuple[ast.arg, ast.expr | None]] = [
            *zip(pos_args, pos_defaults),
            *zip(args.kwonlyargs, args.kw_defaults),
        ]

        params: list[RouteParam] = []
        for idx, (arg, default) in enumerate(pairs):
            if idx == 0 and handler.class_qualname and arg.arg in ("self", "cls"):
                continue
            is_dep = False
            marker_source: str | None = None
            if mod is not None and default is not None:
                if _is_depends_call(default, mod) is not None:
                    is_dep = True
                else:
                    marker_source = _param_source_from_marker(default)
            if not is_dep and mod is not None and arg.annotation is not None:
                resolved_ann = self._resolve_annotated_alias(mod, arg.annotation)
                if resolved_ann is not None:
                    ann_mod, ann_expr = resolved_ann
                    if isinstance(ann_expr, ast.Subscript) and isinstance(
                        ann_expr.slice, ast.Tuple
                    ):
                        for meta in ann_expr.slice.elts[1:]:
                            if _is_depends_call(meta, ann_mod) is not None:
                                is_dep = True
                                break
                            if marker_source is None:
                                marker_source = _param_source_from_marker(meta)

            if is_dep:
                source = "depends"
            elif marker_source is not None:
                source = marker_source
            elif arg.arg in path_names:
                source = "path"
            elif mod is not None and arg.annotation is not None:
                unwrapped = _unwrap_optional_annotation(arg.annotation)
                ann_dotted = _dotted_name(unwrapped)
                if ann_dotted and ann_dotted.rsplit(".", 1)[-1] == "UploadFile":
                    source = "file"
                else:
                    matched_schemas: dict[str, SchemaModel] = {}
                    self._collect_schemas_from_expr(mod, arg.annotation, matched_schemas)
                    source = "body" if matched_schemas else "body_or_query"
            else:
                source = "body_or_query"

            ann_text: str | None = None
            if arg.annotation is not None:
                try:
                    raw_ann = ast.unparse(arg.annotation).strip()
                    ann_text = raw_ann if len(raw_ann) <= 64 else raw_ann[:61] + "..."
                except Exception:
                    ann_text = None
            elif arg.arg in flask_converters:
                ann_text = flask_converters[arg.arg]

            default_text: str | None = None
            if default is not None:
                try:
                    raw_def = ast.unparse(default).strip()
                    default_text = (
                        raw_def if len(raw_def) <= 48 else raw_def[:45] + "..."
                    )
                except Exception:
                    default_text = None

            params.append(
                RouteParam(
                    name=arg.arg,
                    annotation=ann_text,
                    source=source,  # type: ignore[arg-type]
                    default=default_text,
                )
            )
        return params

    def _collect_schemas_from_expr(
        self,
        mod: ModuleIndex,
        expr: ast.expr,
        found: dict[str, SchemaModel],
        depth: int = 0,
    ) -> None:
        if depth > 6:
            return
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.BitOr):
            self._collect_schemas_from_expr(mod, expr.left, found, depth + 1)
            self._collect_schemas_from_expr(mod, expr.right, found, depth + 1)
            return
        if isinstance(expr, ast.Subscript):
            base_dotted = _dotted_name(expr.value)
            base_tail = base_dotted.rsplit(".", 1)[-1] if base_dotted else ""
            if base_tail == "Annotated" and isinstance(expr.slice, ast.Tuple):
                if expr.slice.elts:
                    self._collect_schemas_from_expr(
                        mod, expr.slice.elts[0], found, depth + 1
                    )
                return
            if isinstance(expr.slice, ast.Tuple):
                for elt in expr.slice.elts:
                    self._collect_schemas_from_expr(mod, elt, found, depth + 1)
            else:
                self._collect_schemas_from_expr(mod, expr.slice, found, depth + 1)
            return
        dotted = _dotted_name(expr)
        if not dotted:
            return
        resolved_ann = self._resolve_annotated_alias(mod, expr)
        if resolved_ann is not None:
            ann_mod, ann_expr = resolved_ann
            if (
                isinstance(ann_expr, ast.Subscript)
                and isinstance(ann_expr.slice, ast.Tuple)
                and ann_expr.slice.elts
            ):
                self._collect_schemas_from_expr(
                    ann_mod, ann_expr.slice.elts[0], found, depth + 1
                )
            return
        cls = self._resolve_class_by_ref(mod, dotted)
        if cls is not None and cls.qualname in self.schemas_by_qualname:
            found[cls.qualname] = self.schemas_by_qualname[cls.qualname]

    def extract_route_schemas(self, route_id: str) -> list[SchemaModel]:
        """Match route request, response_model, and return annotations against indexed schemas."""
        entry = self.routes_by_id.get(route_id)
        if entry is None:
            return []
        handler = entry.handler
        mod = self.modules_by_name.get(handler.module)
        if mod is None:
            return []

        found: dict[str, SchemaModel] = {}

        if entry.summary.response_model:
            try:
                rm_expr = ast.parse(entry.summary.response_model, mode="eval").body
                self._collect_schemas_from_expr(mod, rm_expr, found)
            except SyntaxError:
                pass

        if handler.node.returns is not None:
            self._collect_schemas_from_expr(mod, handler.node.returns, found)

        args = handler.node.args
        for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs]:
            if arg.annotation is not None:
                self._collect_schemas_from_expr(mod, arg.annotation, found)

        # DRF CBV / ViewSet `serializer_class = ...` and `get_serializer_class()` returns
        if handler.class_qualname and handler.class_qualname in self.classes_by_qualname:
            owner_cls = self.classes_by_qualname[handler.class_qualname]
            cls_mod = self.modules_by_name.get(owner_cls.module, mod)
            for stmt in owner_cls.node.body:
                if (
                    isinstance(stmt, ast.Assign)
                    and any(
                        isinstance(t, ast.Name) and t.id == "serializer_class"
                        for t in stmt.targets
                    )
                ):
                    self._collect_schemas_from_expr(cls_mod, stmt.value, found)
            get_ser = self._lookup_class_method(owner_cls, "get_serializer_class")
            if get_ser is not None:
                _, gsc_fn = get_ser
                gsc_mod = self.modules_by_name.get(gsc_fn.module, cls_mod)
                for bstmt in _iter_body_statements(gsc_fn.node.body):
                    if isinstance(bstmt, ast.Return) and bstmt.value is not None:
                        self._collect_schemas_from_expr(gsc_mod, bstmt.value, found)

        # Direct serializer instantiation inside Django/DRF handlers (e.g. `TaskSerializer(data=...)`)
        if entry.summary.framework == "django":
            for bstmt in _iter_body_statements(handler.node.body):
                for call in _iter_expr_calls_in_order(bstmt):
                    self._collect_schemas_from_expr(mod, call.func, found)

        return list(found.values())

    def extract_route_errors(
        self, route_id: str, graph: RouteGraph
    ) -> list[RaisedError]:
        """Find HTTPException and WebSocketException raises across resolved graph nodes."""
        entry = self.routes_by_id.get(route_id)
        errors: list[RaisedError] = []
        seen: set[tuple[str, int, str]] = set()

        for node in graph.nodes:
            if not node.resolved:
                continue
            fn: FunctionRecord | None = self.functions_by_qualname.get(node.qualname)
            if fn is None and node.qualname in self.classes_by_qualname:
                fn = self.classes_by_qualname[node.qualname].methods.get("__init__")
            if fn is None and node.kind == "route" and entry is not None:
                fn = entry.handler
            if fn is None:
                continue
            mod = self.modules_by_name.get(fn.module)
            str_consts = mod.string_consts if mod is not None else {}
            has_flask_import = (
                any("flask" in imp or "werkzeug" in imp for imp in mod.imports.values())
                if mod is not None
                else False
            )
            has_django_import = (
                any(
                    "django" in imp or "rest_framework" in imp
                    for imp in mod.imports.values()
                )
                if mod is not None
                else False
            )

            def record_exc_call(
                exc_call: ast.Call,
                line_no: int,
                exc_name: str,
            ) -> None:
                is_ws = exc_name == "WebSocketException"
                is_abort = exc_name == "abort"
                code_expr: ast.expr | None = (
                    exc_call.args[0] if len(exc_call.args) >= 1 else None
                )
                detail_expr: ast.expr | None = (
                    exc_call.args[1]
                    if len(exc_call.args) >= 2 and not is_abort
                    else None
                )
                for kw in exc_call.keywords:
                    if kw.arg in ("status_code", "code") and code_expr is None:
                        code_expr = kw.value
                    elif kw.arg in ("detail", "reason", "description") and detail_expr is None:
                        detail_expr = kw.value

                status_code = (
                    self._format_status_code(code_expr)
                    if code_expr is not None
                    else ("1008" if is_ws else "500")
                ) or ("1008" if is_ws else "500")

                detail_text: str | None = None
                if detail_expr is not None:
                    detail_text = (
                        self._resolve_prefix_expr(mod, detail_expr)
                        if mod is not None
                        else _eval_str_expr(detail_expr, str_consts)
                    )
                    if detail_text is None:
                        try:
                            raw = ast.unparse(detail_expr).strip()
                            detail_text = raw if len(raw) <= 80 else raw[:77] + "..."
                        except Exception:
                            detail_text = None

                dedupe_key = (fn.file, line_no, status_code)
                if dedupe_key in seen:
                    return
                seen.add(dedupe_key)
                errors.append(
                    RaisedError(
                        status_code=status_code,
                        detail=detail_text,
                        file=fn.file,
                        line=line_no,
                        in_symbol=node.label,
                        github_url=self.github_line_url(fn.file, line_no),
                        snippet=self.make_snippet(fn.file, line_no),
                    )
                )

            for stmt in _iter_body_statements(fn.node.body):
                if isinstance(stmt, ast.Raise) and isinstance(stmt.exc, ast.Call):
                    callee = _dotted_name(stmt.exc.func)
                    if callee:
                        exc_name = callee.rsplit(".", 1)[-1]
                        if exc_name in ("HTTPException", "WebSocketException"):
                            record_exc_call(stmt.exc, stmt.lineno, exc_name)
                        elif has_django_import and exc_name in _DJANGO_RAISED_ERRORS:
                            status_code = _DJANGO_RAISED_ERRORS[exc_name]
                            detail_text = None
                            if stmt.exc.args:
                                detail_expr = stmt.exc.args[0]
                                detail_text = (
                                    self._resolve_prefix_expr(mod, detail_expr)
                                    if mod is not None
                                    else _eval_str_expr(detail_expr, str_consts)
                                )
                                if detail_text is None:
                                    try:
                                        raw = ast.unparse(detail_expr).strip()
                                        detail_text = (
                                            raw if len(raw) <= 80 else raw[:77] + "..."
                                        )
                                    except Exception:
                                        detail_text = None
                            dedupe_key = (fn.file, stmt.lineno, status_code)
                            if dedupe_key not in seen:
                                seen.add(dedupe_key)
                                errors.append(
                                    RaisedError(
                                        status_code=status_code,
                                        detail=detail_text,
                                        file=fn.file,
                                        line=stmt.lineno,
                                        in_symbol=node.label,
                                        github_url=self.github_line_url(
                                            fn.file, stmt.lineno
                                        ),
                                        snippet=self.make_snippet(fn.file, stmt.lineno),
                                    )
                                )
                elif isinstance(stmt, ast.Raise) and isinstance(stmt.exc, ast.Name):
                    if has_django_import and stmt.exc.id in _DJANGO_RAISED_ERRORS:
                        status_code = _DJANGO_RAISED_ERRORS[stmt.exc.id]
                        dedupe_key = (fn.file, stmt.lineno, status_code)
                        if dedupe_key not in seen:
                            seen.add(dedupe_key)
                            errors.append(
                                RaisedError(
                                    status_code=status_code,
                                    detail=stmt.exc.id,
                                    file=fn.file,
                                    line=stmt.lineno,
                                    in_symbol=node.label,
                                    github_url=self.github_line_url(fn.file, stmt.lineno),
                                    snippet=self.make_snippet(fn.file, stmt.lineno),
                                )
                            )
                if has_flask_import:
                    for call in _iter_expr_calls_in_order(stmt):
                        callee = _dotted_name(call.func)
                        if callee and callee.rsplit(".", 1)[-1] == "abort":
                            record_exc_call(
                                call, getattr(call, "lineno", stmt.lineno), "abort"
                            )
                if has_django_import:
                    for call in _iter_expr_calls_in_order(stmt):
                        callee = _dotted_name(call.func)
                        if callee and callee.rsplit(".", 1)[-1] == "get_object_or_404":
                            line_no = getattr(call, "lineno", stmt.lineno)
                            dedupe_key = (fn.file, line_no, "404")
                            if dedupe_key not in seen:
                                seen.add(dedupe_key)
                                target_label = (
                                    _expr_label(call.args[0]) if call.args else None
                                )
                                errors.append(
                                    RaisedError(
                                        status_code="404",
                                        detail=f"get_object_or_404({target_label})"
                                        if target_label
                                        else "get_object_or_404",
                                        file=fn.file,
                                        line=line_no,
                                        in_symbol=node.label,
                                        github_url=self.github_line_url(fn.file, line_no),
                                        snippet=self.make_snippet(fn.file, line_no),
                                    )
                                )

        return errors

    def build_route_graph(
        self, route_id: str, max_depth: int = 4, max_nodes: int = 28
    ) -> RouteGraph:
        entry = self.routes_by_id[route_id]
        handler = entry.handler

        nodes: dict[str, GraphNode] = {}
        edges: dict[tuple[str, str, str], GraphEdge] = {}
        edge_order: list[tuple[str, str, str]] = []
        visited_resolved: set[str] = set()
        truncated = False
        truncation_note: str | None = None

        root_id = f"node:{route_id}"
        nodes[root_id] = GraphNode(
            id=root_id,
            label=f"{entry.summary.method} {entry.summary.path}",
            qualname=handler.qualname,
            kind="route",
            resolved=True,
            depth=0,
            file=handler.file,
            line=handler.line,
            end_line=handler.end_line,
            is_async=isinstance(handler.node, ast.AsyncFunctionDef),
            is_generator=_has_yield(handler.node),
            github_url=self.github_line_url(handler.file, handler.line),
            snippet=self.make_snippet(handler.file, handler.line),
        )

        def add_edge(
            source_id: str,
            target_id: str,
            kind: str,
            resolved: bool,
            file_path: str,
            line: int,
        ) -> None:
            key = (source_id, target_id, kind)
            if key in edges:
                existing = edges[key]
                if line not in existing.lines:
                    existing.lines.append(line)
                    prefix = "Depends · " if "depends" in kind else ""
                    existing.label = prefix + ", ".join(f"L{ln}" for ln in existing.lines[:3])
                    if len(existing.lines) > 3:
                        existing.label += f" (+{len(existing.lines) - 3})"
                return
            prefix = "Depends · " if "depends" in kind else ""
            edge = GraphEdge(
                id=f"edge:{_short_id(f'{source_id}->{target_id}:{kind}:{line}')}",
                source=source_id,
                target=target_id,
                kind=kind,  # type: ignore[arg-type]
                resolved=resolved,
                file=file_path,
                line=line,
                lines=[line],
                code=self._source_line(file_path, line),
                label=f"{prefix}L{line}",
                github_url=self.github_line_url(file_path, line),
                snippet=self.make_snippet(file_path, line),
            )
            edges[key] = edge
            edge_order.append(key)

        def ensure_resolved_node(
            sym: FunctionRecord | ClassRecord, kind: str, depth: int
        ) -> tuple[str, FunctionRecord | None, bool]:
            # When calling a class constructor, point to `__init__` if present so we can walk it,
            # otherwise keep the class node.
            walk_fn: FunctionRecord | None = None
            if isinstance(sym, ClassRecord):
                nid = f"fn:{sym.qualname}"
                label = sym.name
                node_kind = "class" if kind != "dependency" else "dependency"
                walk_fn = sym.methods.get("__init__")
                node_is_async = (
                    isinstance(walk_fn.node, ast.AsyncFunctionDef)
                    if walk_fn is not None
                    else False
                )
                node_is_generator = (
                    _has_yield(walk_fn.node) if walk_fn is not None else False
                )
            else:
                nid = f"fn:{sym.qualname}"
                label = (
                    f"{sym.class_qualname.split('.')[-1]}.{sym.name}"
                    if sym.class_qualname
                    else sym.name
                )
                node_kind = kind
                walk_fn = sym
                node_is_async = isinstance(sym.node, ast.AsyncFunctionDef)
                node_is_generator = _has_yield(sym.node)

            if nid in nodes:
                return nid, walk_fn, True
            if len(nodes) >= max_nodes:
                return nid, None, False
            nodes[nid] = GraphNode(
                id=nid,
                label=label,
                qualname=sym.qualname,
                kind=node_kind,  # type: ignore[arg-type]
                resolved=True,
                depth=depth,
                file=sym.file,
                line=sym.line,
                end_line=sym.end_line,
                is_async=node_is_async,
                is_generator=node_is_generator,
                github_url=self.github_line_url(sym.file, sym.line),
                snippet=self.make_snippet(sym.file, sym.line),
            )
            return nid, walk_fn, True

        def ensure_unresolved_node(
            label: str, reason: str, depth: int, ref_file: str, ref_line: int
        ) -> tuple[str, bool]:
            nid = f"unres:{_short_id(f'{label}:{reason}')}"
            if nid in nodes:
                return nid, True
            if len(nodes) >= max_nodes:
                return nid, False
            nodes[nid] = GraphNode(
                id=nid,
                label=label,
                qualname=label,
                kind="unresolved",
                resolved=False,
                depth=depth,
                reason=reason,
                file=ref_file,
                line=ref_line,
                github_url=self.github_line_url(ref_file, ref_line),
                snippet=self.make_snippet(ref_file, ref_line),
            )
            return nid, True

        def explore(
            caller_id: str,
            fn: FunctionRecord,
            depth: int,
            extra_deps: list[tuple[str, ast.expr, int]],
        ) -> None:
            nonlocal truncated, truncation_note
            if caller_id in visited_resolved:
                return
            visited_resolved.add(caller_id)

            if depth >= max_depth:
                return

            mod = self.modules_by_name.get(fn.module)
            if not mod:
                return

            # 1) Dependencies (`Depends(...)`) attached to router/route or function parameters.
            all_deps = [*extra_deps, *self._extract_param_dependencies(fn)]
            for dep_mod_name, dep_expr, dep_line in all_deps:
                dep_mod = self.modules_by_name.get(dep_mod_name) or mod
                dotted = _dotted_name(dep_expr)
                if dotted:
                    sym, ext_reason = self._resolve_dotted_in_module(dep_mod, dotted)
                    label = dotted
                    if sym is None:
                        instance_cls = self._instance_class(dep_mod, dotted)
                        if instance_cls is not None:
                            found = self._lookup_class_method(instance_cls, "__call__")
                            sym = found[1] if found is not None else instance_cls
                elif isinstance(dep_expr, ast.Call):
                    call_dotted = _dotted_name(dep_expr.func)
                    label = _expr_label(dep_expr)
                    if call_dotted:
                        sym, ext_reason = self._resolve_dotted_in_module(
                            dep_mod, call_dotted
                        )
                        if isinstance(sym, ClassRecord):
                            found = self._lookup_class_method(sym, "__call__")
                            if found is not None:
                                sym = found[1]
                    else:
                        sym, ext_reason = None, "Dynamic dependency expression"
                else:
                    sym, ext_reason = None, "Dynamic dependency expression"
                    label = _expr_label(dep_expr)

                if sym is not None:
                    tid, walk_fn, ok = ensure_resolved_node(
                        sym, "dependency", depth + 1
                    )
                    if not ok:
                        truncated = True
                        truncation_note = (
                            f"Graph capped at {max_nodes} nodes for readability."
                        )
                        continue
                    add_edge(
                        caller_id,
                        tid,
                        "depends",
                        True,
                        dep_mod.file,
                        dep_line,
                    )
                    if walk_fn is not None:
                        explore(tid, walk_fn, depth + 1, [])
                else:
                    reason = ext_reason or f"Definition not found in repository: {label}"
                    tid, ok = ensure_unresolved_node(
                        label, reason, depth + 1, dep_mod.file, dep_line
                    )
                    if not ok:
                        truncated = True
                        truncation_note = (
                            f"Graph capped at {max_nodes} nodes for readability."
                        )
                        continue
                    add_edge(
                        caller_id,
                        tid,
                        "unresolved_depends",
                        False,
                        dep_mod.file,
                        dep_line,
                    )

            # 1b) For dependency factories, trace returned dependency callables.
            caller_node = nodes.get(caller_id)
            if caller_node is not None and caller_node.kind == "dependency":
                for ret_sym, ret_line in self._extract_returned_callables(fn, mod):
                    tid, walk_fn, ok = ensure_resolved_node(
                        ret_sym, "dependency", depth + 1
                    )
                    if not ok:
                        truncated = True
                        truncation_note = (
                            f"Graph capped at {max_nodes} nodes for readability."
                        )
                        continue
                    add_edge(caller_id, tid, "depends", True, fn.file, ret_line)
                    if walk_fn is not None:
                        explore(tid, walk_fn, depth + 1, [])

            # 2) Direct calls in function body in source-line order.
            local_types = self._collect_local_types(fn, mod)
            bg_vars = self._collect_background_task_vars(fn, mod)
            for stmt in _iter_body_statements(fn.node.body):
                for call in _iter_expr_calls_in_order(stmt):
                    if _is_depends_call(call, mod) is not None:
                        continue
                    task_expr = self._extract_background_task_expr(call, bg_vars)
                    if task_expr is not None:
                        sym, unres_reason, label = self._resolve_background_task_expr(
                            mod, task_expr, local_types
                        )
                        ignore = False
                    else:
                        sym, unres_reason, label, ignore = self._resolve_call_target(
                            fn, mod, call, local_types
                        )
                    if ignore:
                        continue
                    call_line = getattr(call, "lineno", fn.line)
                    if sym is not None:
                        tid, walk_fn, ok = ensure_resolved_node(
                            sym, "function", depth + 1
                        )
                        if not ok:
                            truncated = True
                            truncation_note = (
                                f"Graph capped at {max_nodes} nodes for readability."
                            )
                            continue
                        add_edge(caller_id, tid, "call", True, fn.file, call_line)
                        if walk_fn is not None:
                            explore(tid, walk_fn, depth + 1, [])
                    else:
                        reason = unres_reason or "Unresolved call"
                        tid, ok = ensure_unresolved_node(
                            label, reason, depth + 1, fn.file, call_line
                        )
                        if not ok:
                            truncated = True
                            truncation_note = (
                                f"Graph capped at {max_nodes} nodes for readability."
                            )
                            continue
                        add_edge(
                            caller_id,
                            tid,
                            "unresolved_call",
                            False,
                            fn.file,
                            call_line,
                        )

        explore(root_id, handler, 0, entry.dependencies)

        # Preserve BFS-ish / insertion order for nodes and source-line insertion order for edges.
        return RouteGraph(
            route_id=route_id,
            nodes=list(nodes.values()),
            edges=[edges[k] for k in edge_order],
            truncated=truncated,
            truncation_note=truncation_note,
        )
