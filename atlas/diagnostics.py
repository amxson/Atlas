"""Deterministic static diagnostics for analyzed FastAPI, Flask, Django, and Starlette routes."""

from __future__ import annotations

import re

from atlas.models import (
    DiagnosticItem,
    RepoDiagnosticsResponse,
    RouteGraph,
    RouteParam,
    RouteSummary,
)

_WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

_AUTH_HINT_RE = re.compile(
    r"(auth|perm|token|login|user|admin|role|oauth|jwt|bearer|api_?key|security|scope|owner|credential)",
    re.IGNORECASE,
)

_SEVERITY_RANK = {"error": 0, "warning": 1, "info": 2}


def _normalize_route_key(method: str, path: str) -> tuple[str, str]:
    normalized = re.sub(r"<(?:[A-Za-z_][A-Za-z0-9_]*:)?([A-Za-z_][A-Za-z0-9_]*)>", r"{\1}", path)
    normalized = re.sub(r"\{([A-Za-z_][A-Za-z0-9_]*):[^}]+\}", r"{\1}", normalized)
    # `/items` and `/items/` are different routes, often registered together on purpose.
    return (method.upper(), normalized or "/")


def _has_auth_dependency(graph: RouteGraph) -> bool:
    for node in graph.nodes:
        if node.kind == "route":
            continue
        if node.kind == "dependency" or node.kind == "unresolved":
            if _AUTH_HINT_RE.search(node.label) or _AUTH_HINT_RE.search(node.qualname):
                return True
    for edge in graph.edges:
        if edge.kind in ("depends", "unresolved_depends") and _AUTH_HINT_RE.search(
            edge.code
        ):
            return True
    return False


def _is_204_status(status_code: str | None) -> bool:
    if not status_code:
        return False
    return "204" in status_code or "NO_CONTENT" in status_code.upper()


def _extract_path_param_names(path: str) -> set[str]:
    names = set(re.findall(r"\{([A-Za-z_][A-Za-z0-9_]*)(?::[^}]*)?\}", path))
    for _, pname in re.findall(
        r"<(?:([A-Za-z_][A-Za-z0-9_]*):)?([A-Za-z_][A-Za-z0-9_]*)>", path
    ):
        names.add(pname)
    for pname in re.findall(r"\(\?P<([A-Za-z_][A-Za-z0-9_]*)>", path):
        names.add(pname)
    return names


def _find_call_cycle(graph: RouteGraph) -> list[str] | None:
    label_by_id = {n.id: n.label for n in graph.nodes}
    adj: dict[str, list[str]] = {}
    for edge in graph.edges:
        if edge.resolved:
            adj.setdefault(edge.source, []).append(edge.target)
    color: dict[str, int] = {}
    stack: list[str] = []

    def dfs(node_id: str) -> list[str] | None:
        color[node_id] = 1
        stack.append(node_id)
        for nxt in adj.get(node_id, []):
            state = color.get(nxt, 0)
            if state == 1:
                idx = stack.index(nxt)
                return [label_by_id.get(nid, nid) for nid in [*stack[idx:], nxt]]
            if state == 0:
                found = dfs(nxt)
                if found is not None:
                    return found
        stack.pop()
        color[node_id] = 2
        return None

    for node in graph.nodes:
        if node.resolved and color.get(node.id, 0) == 0:
            found = dfs(node.id)
            if found is not None:
                return found
    return None


def run_diagnostics(
    routes: list[RouteSummary],
    graphs_by_route_id: dict[str, RouteGraph],
    return_annotations: dict[str, str | None] | None = None,
    params_by_route_id: dict[str, list[RouteParam]] | None = None,
    has_var_kwargs: dict[str, bool] | None = None,
    dependency_params: dict[str, set[str] | None] | None = None,
    dependency_labels: dict[str, list[str]] | None = None,
) -> RepoDiagnosticsResponse:
    """Evaluate static checks across routes and return sorted findings."""
    items: list[DiagnosticItem] = []
    seen_keys: dict[tuple[str, str, str], list[RouteSummary]] = {}
    ret_anns = return_annotations or {}
    params_map = params_by_route_id or {}
    kwargs_map = has_var_kwargs or {}

    for route in routes:
        # Separate frameworks mean separate apps, so matching paths there do not collide.
        key = (*_normalize_route_key(route.method, route.path), route.framework)
        seen_keys.setdefault(key, []).append(route)

    for (method, norm_path, _framework), group in seen_keys.items():
        if len(group) < 2:
            continue
        for route in group:
            others = [
                f"{r.file}:{r.decorator_line}" for r in group if r.id != route.id
            ]
            items.append(
                DiagnosticItem(
                    severity="error",
                    code="duplicate_route",
                    message=f"Duplicate route {method} {norm_path} also defined at {', '.join(others[:2])}.",
                    route_id=route.id,
                    method=route.method,
                    path=route.path,
                    file=route.file,
                    line=route.decorator_line,
                    github_url=route.github_url,
                )
            )

    for route in routes:
        graph = graphs_by_route_id.get(route.id)
        if route.deprecated:
            items.append(
                DiagnosticItem(
                    severity="info",
                    code="deprecated_route",
                    message=f"Route {route.method} {route.path} is marked deprecated.",
                    route_id=route.id,
                    method=route.method,
                    path=route.path,
                    file=route.file,
                    line=route.decorator_line,
                    github_url=route.github_url,
                )
            )

        if (
            route.framework == "fastapi"
            and route.method in ("GET", "POST", "PUT", "PATCH")
            and not _is_204_status(route.status_code)
            and not route.response_model
            and not ret_anns.get(route.id)
        ):
            items.append(
                DiagnosticItem(
                    severity="info",
                    code="missing_response_model",
                    message=f"FastAPI route {route.method} {route.path} has no response_model or return annotation.",
                    route_id=route.id,
                    method=route.method,
                    path=route.path,
                    file=route.file,
                    line=route.decorator_line,
                    github_url=route.github_url,
                )
            )

        if graph is None:
            continue

        downstream = [n for n in graph.nodes if n.kind != "route"]
        resolved_count = sum(1 for n in downstream if n.resolved)
        unresolved_count = len(downstream) - resolved_count

        labels = (dependency_labels or {}).get(route.id, [])
        if (
            route.method in _WRITE_METHODS
            and not any(_AUTH_HINT_RE.search(label) for label in labels)
            and not _has_auth_dependency(graph)
        ):
            items.append(
                DiagnosticItem(
                    severity="warning",
                    code="unprotected_write",
                    message=f"Write route {route.method} {route.path} has no detected auth or permission dependency.",
                    route_id=route.id,
                    method=route.method,
                    path=route.path,
                    file=route.file,
                    line=route.decorator_line,
                    github_url=route.github_url,
                )
            )

        if (
            unresolved_count >= 3
            and downstream
            and (resolved_count / len(downstream)) < 0.5
        ):
            pct = round((resolved_count / len(downstream)) * 100)
            items.append(
                DiagnosticItem(
                    severity="warning",
                    code="high_unresolved_ratio",
                    message=f"Only {pct}% of downstream nodes resolved ({resolved_count}/{len(downstream)}) for {route.method} {route.path}.",
                    route_id=route.id,
                    method=route.method,
                    path=route.path,
                    file=route.file,
                    line=route.decorator_line,
                    github_url=route.github_url,
                )
            )

        if len(downstream) >= 8:
            items.append(
                DiagnosticItem(
                    severity="info",
                    code="high_fanout",
                    message=f"Route {route.method} {route.path} fans out to {len(downstream)} downstream nodes.",
                    route_id=route.id,
                    method=route.method,
                    path=route.path,
                    file=route.file,
                    line=route.decorator_line,
                    github_url=route.github_url,
                )
            )

        if (
            route.id in params_map
            and route.framework != "starlette"
            and not kwargs_map.get(route.id, False)
        ):
            path_params = _extract_path_param_names(route.path)
            handler_params = {p.name for p in params_map[route.id]}
            # FastAPI also passes path parameters to dependencies, so check those too.
            consumed = (dependency_params or {}).get(route.id, set())
            missing = (
                [] if consumed is None else sorted(path_params - handler_params - consumed)
            )
            if missing:
                items.append(
                    DiagnosticItem(
                        severity="warning",
                        code="path_param_mismatch",
                        message=f"Path parameter(s) {', '.join(missing)} missing from handler signature on {route.method} {route.path}.",
                        route_id=route.id,
                        method=route.method,
                        path=route.path,
                        file=route.file,
                        line=route.decorator_line,
                        github_url=route.github_url,
                    )
                )

        cycle = _find_call_cycle(graph)
        if cycle:
            items.append(
                DiagnosticItem(
                    severity="info",
                    code="call_cycle",
                    message=f"Recursive or cyclic call path detected: {' -> '.join(cycle[:5])}.",
                    route_id=route.id,
                    method=route.method,
                    path=route.path,
                    file=route.file,
                    line=route.decorator_line,
                    github_url=route.github_url,
                )
            )

    items.sort(
        key=lambda d: (_SEVERITY_RANK.get(d.severity, 9), d.code, d.file, d.line)
    )
    counts = {"error": 0, "warning": 0, "info": 0}
    for item in items:
        counts[item.severity] = counts.get(item.severity, 0) + 1
    return RepoDiagnosticsResponse(total=len(items), counts=counts, items=items)
