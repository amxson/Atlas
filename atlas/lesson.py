"""Deterministic step-by-step walkthrough builder for a route call graph."""

from __future__ import annotations

from atlas.models import GraphEdge, GraphNode, LessonStep, RouteGraph, RouteSummary


def build_lesson(route: RouteSummary, graph: RouteGraph) -> list[LessonStep]:
    """Turn a route graph into an ordered sequence of source-backed lesson steps."""
    nodes_by_id: dict[str, GraphNode] = {node.id: node for node in graph.nodes}
    outgoing: dict[str, list[GraphEdge]] = {}
    for edge in graph.edges:
        outgoing.setdefault(edge.source, []).append(edge)

    root_id = f"node:{route.id}"
    root_node = nodes_by_id.get(root_id)
    if root_node is None and graph.nodes:
        root_node = graph.nodes[0]
        root_id = root_node.id

    steps: list[LessonStep] = []
    if root_node is None:
        return steps

    prefix_text = (
        f" Mounted via prefix chain {' -> '.join(route.prefix_chain)}."
        if route.prefix_chain
        else ""
    )
    handler_desc = "async handler" if route.is_async else "handler"
    entry_summary = (
        f"Request enters {route.method} {route.path}, handled by {handler_desc} `{route.handler_name}` "
        f"at {route.file}:{route.line}.{prefix_text}"
    )
    if route.response_class:
        entry_summary += f" Returns {route.response_class}."
    if route.summary:
        entry_summary += f" ({route.summary})"

    steps.append(
        LessonStep(
            index=1,
            title=f"Enter {route.method} {route.path}",
            kind="entry",
            summary=entry_summary,
            node_id=root_node.id,
            file=route.file,
            line=route.decorator_line,
            github_url=route.github_url,
            target_snippet=root_node.snippet,
        )
    )

    visited_nodes: set[str] = {root_id}

    def walk(node_id: str) -> None:
        edges = outgoing.get(node_id, [])
        # Show dependencies first, then body calls in their existing source-line order.
        ordered_edges = [
            *[e for e in edges if "depends" in e.kind],
            *[e for e in edges if "depends" not in e.kind],
        ]
        for edge in ordered_edges:
            target = nodes_by_id.get(edge.target)
            if target is None:
                continue
            caller = nodes_by_id.get(edge.source)
            caller_label = caller.label if caller else edge.source

            step_idx = len(steps) + 1
            if not edge.resolved or not target.resolved:
                step_kind = "unresolved"
                reason = target.reason or "Definition outside analyzed repository"
                if "depends" in edge.kind:
                    title = f"Unresolved dependency: {target.label}"
                    summary = (
                        f"`{caller_label}` declares dependency `{target.label}` at "
                        f"{edge.file}:{edge.line}, which could not be resolved in repo source ({reason})."
                    )
                else:
                    title = f"Unresolved call: {target.label}"
                    summary = (
                        f"`{caller_label}` calls `{target.label}` at {edge.file}:{edge.line}, "
                        f"which is left unlinked ({reason})."
                    )
                steps.append(
                    LessonStep(
                        index=step_idx,
                        title=title,
                        kind=step_kind,
                        summary=summary,
                        node_id=target.id,
                        edge_id=edge.id,
                        file=edge.file,
                        line=edge.line,
                        github_url=edge.github_url,
                        call_snippet=edge.snippet,
                        target_snippet=target.snippet,
                        unresolved_reason=reason,
                    )
                )
                continue

            if edge.kind == "depends":
                step_kind = "dependency"
                title = f"Resolve dependency {target.label}"
                fw = (route.framework or "fastapi").lower()
                if fw == "django":
                    summary = (
                        f"Django checks permission/auth dependency `{target.label}` for `{caller_label}` "
                        f"at {edge.file}:{edge.line}, defined at {target.file}:{target.line}."
                    )
                elif fw == "flask":
                    summary = (
                        f"Flask resolves dependency `{target.label}` for `{caller_label}` "
                        f"at {edge.file}:{edge.line}, defined at {target.file}:{target.line}."
                    )
                elif fw == "starlette":
                    summary = (
                        f"Starlette resolves `{target.label}` for `{caller_label}` "
                        f"at {edge.file}:{edge.line}, defined at {target.file}:{target.line}."
                    )
                elif target.is_generator:
                    summary = (
                        f"FastAPI resolves yield dependency `Depends({target.label})` for `{caller_label}` "
                        f"at {edge.file}:{edge.line}, defined at {target.file}:{target.line} "
                        f"(runs cleanup after response)."
                    )
                else:
                    summary = (
                        f"FastAPI resolves `Depends({target.label})` for `{caller_label}` "
                        f"at {edge.file}:{edge.line}, defined at {target.file}:{target.line}."
                    )
            else:
                step_kind = "call"
                title = f"Call {target.label}"
                already = target.id in visited_nodes
                if already:
                    summary = (
                        f"`{caller_label}` calls `{target.label}` at {edge.file}:{edge.line} "
                        f"(already traced earlier in this walkthrough)."
                    )
                else:
                    summary = (
                        f"`{caller_label}` calls `{target.label}` at {edge.file}:{edge.line}, "
                        f"jumping to {target.file}:{target.line}."
                    )

            steps.append(
                LessonStep(
                    index=step_idx,
                    title=title,
                    kind=step_kind,
                    summary=summary,
                    node_id=target.id,
                    edge_id=edge.id,
                    file=edge.file,
                    line=edge.line,
                    github_url=edge.github_url,
                    call_snippet=edge.snippet,
                    target_snippet=target.snippet,
                )
            )

            if target.id not in visited_nodes:
                visited_nodes.add(target.id)
                walk(target.id)

    walk(root_id)
    return steps
