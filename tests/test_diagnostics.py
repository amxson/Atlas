"""Unit tests for deterministic static diagnostics."""

from atlas.diagnostics import run_diagnostics
from atlas.models import GraphEdge, GraphNode, RouteGraph, RouteParam, RouteSummary


def _route(
    rid: str,
    method: str,
    path: str,
    *,
    line: int = 10,
    framework: str = "fastapi",
    deprecated: bool = False,
    response_model: str | None = None,
    status_code: str | None = None,
) -> RouteSummary:
    return RouteSummary(
        id=rid,
        method=method,
        path=path,
        local_path=path,
        handler_name=f"handler_{rid}",
        file="app/routes.py",
        line=line,
        decorator_line=line - 1,
        framework=framework,  # type: ignore[arg-type]
        deprecated=deprecated,
        response_model=response_model,
        status_code=status_code,
    )


def _node(nid: str, label: str, kind: str = "function", resolved: bool = True) -> GraphNode:
    return GraphNode(
        id=nid,
        label=label,
        qualname=label,
        kind=kind,  # type: ignore[arg-type]
        resolved=resolved,
        depth=1,
    )


def test_detects_duplicate_and_deprecated_and_missing_response_model():
    r1 = _route("a", "GET", "/items/{id}/", line=10)
    r2 = _route("b", "GET", "/items/{id:int}/", line=20, response_model="ItemOut")
    r3 = _route("c", "GET", "/old", line=30, deprecated=True, response_model="OldOut")
    r4 = _route("d", "DELETE", "/old", line=40, status_code="204")

    res = run_diagnostics(
        [r1, r2, r3, r4],
        {
            "a": RouteGraph(route_id="a", nodes=[_node("root", "GET", "route")], edges=[]),
            "b": RouteGraph(route_id="b", nodes=[_node("root", "GET", "route")], edges=[]),
            "c": RouteGraph(route_id="c", nodes=[_node("root", "GET", "route")], edges=[]),
            "d": RouteGraph(
                route_id="d",
                nodes=[
                    _node("root", "DELETE", "route"),
                    _node("auth", "require_admin", "dependency", True),
                ],
                edges=[],
            ),
        },
        return_annotations={"a": None, "c": None},
    )

    codes = [item.code for item in res.items]
    assert codes.count("duplicate_route") == 2
    assert "deprecated_route" in codes
    assert codes.count("missing_response_model") == 1  # only FastAPI GET /items/{id}/
    assert "unprotected_write" not in codes
    assert res.counts["error"] == 2
    assert res.total == len(res.items)


def test_detects_unprotected_write_high_unresolved_and_high_fanout():
    r1 = _route("w", "POST", "/notes", line=12, response_model="NoteOut")
    nodes = [
        _node("root", "POST /notes", "route"),
        _node("n1", "helper_a", "function", True),
        _node("n2", "helper_b", "function", True),
        _node("n3", "ext.a", "unresolved", False),
        _node("n4", "ext.b", "unresolved", False),
        _node("n5", "ext.c", "unresolved", False),
        _node("n6", "ext.d", "unresolved", False),
        _node("n7", "ext.e", "unresolved", False),
        _node("n8", "ext.f", "unresolved", False),
    ]
    res = run_diagnostics(
        [r1],
        {"w": RouteGraph(route_id="w", nodes=nodes, edges=[])},
    )
    codes = {item.code: item.severity for item in res.items}
    assert codes["unprotected_write"] == "warning"
    assert codes["high_unresolved_ratio"] == "warning"
    assert codes["high_fanout"] == "info"
    assert "missing_response_model" not in codes
    assert res.counts["warning"] == 2
    assert res.counts["info"] == 1


def test_detects_path_param_mismatch_and_call_cycle():
    r_fa = _route("fa", "GET", "/orders/{order_id}", response_model="OrderOut")
    r_st = _route("st", "GET", "/items/{item_id:int}", framework="starlette")
    r_kw = _route("kw", "GET", "/docs/{doc_id}", response_model="DocOut")

    cyc_graph = RouteGraph(
        route_id="fa",
        nodes=[
            _node("r", "GET /orders/{order_id}", "route", True),
            _node("a", "func_a", "function", True),
            _node("b", "func_b", "function", True),
        ],
        edges=[
            GraphEdge(id="e1", source="r", target="a", kind="call", resolved=True, file="a.py", line=1, code="func_a()", label="L1"),
            GraphEdge(id="e2", source="a", target="b", kind="call", resolved=True, file="a.py", line=2, code="func_b()", label="L2"),
            GraphEdge(id="e3", source="b", target="a", kind="call", resolved=True, file="a.py", line=3, code="func_a()", label="L3"),
        ],
    )
    empty_g = lambda rid: RouteGraph(route_id=rid, nodes=[_node("r", rid, "route", True)], edges=[])

    res = run_diagnostics(
        [r_fa, r_st, r_kw],
        {"fa": cyc_graph, "st": empty_g("st"), "kw": empty_g("kw")},
        params_by_route_id={
            "fa": [RouteParam(name="wrong_id", source="query")],
            "st": [RouteParam(name="request", source="body_or_query")],
            "kw": [],
        },
        has_var_kwargs={"kw": True},
    )

    mismatches = [i for i in res.items if i.code == "path_param_mismatch"]
    assert len(mismatches) == 1
    assert mismatches[0].route_id == "fa"
    assert "order_id" in mismatches[0].message

    cycles = [i for i in res.items if i.code == "call_cycle"]
    assert len(cycles) == 1
    assert "func_a -> func_b -> func_a" in cycles[0].message
