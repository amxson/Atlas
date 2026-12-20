"""Text export helpers for Atlas route graphs."""

from __future__ import annotations

import re

from atlas.models import RouteDetail, RouteGraph, RouteSummary


def _sanitize_mermaid_id(raw: str, idx: int) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", raw or f"node_{idx}")
    if cleaned and cleaned[0].isalpha():
        return cleaned
    return f"n_{cleaned}"


def _escape_mermaid_text(text: str) -> str:
    return (text or "").replace('"', "'").replace("\r\n", " ").replace("\n", " ")


def graph_to_mermaid(route: RouteSummary | None, graph: RouteGraph) -> str:
    """Render a RouteGraph as a Mermaid `flowchart LR` diagram."""
    header = f"%% {route.method} {route.path}" if route else "%% Atlas Route Graph"
    lines = [header, "flowchart LR"]

    id_map: dict[str, str] = {}
    used_ids: set[str] = set()
    for idx, node in enumerate(graph.nodes):
        mid = _sanitize_mermaid_id(node.id, idx)
        while mid in used_ids:
            mid = f"{mid}_{idx}"
        id_map[node.id] = mid
        used_ids.add(mid)

        label = _escape_mermaid_text(node.label or node.id)
        loc = (
            f" ({_escape_mermaid_text(node.file)}:{node.line or 1})"
            if node.file
            else ""
        )
        if node.kind == "route":
            cls = "routeNode"
        elif node.kind == "dependency":
            cls = "depNode"
        elif node.resolved:
            cls = "callNode"
        else:
            cls = "unresNode"
        lines.append(f'  {mid}["{label}{loc}"]:::{cls}')

    for edge in graph.edges:
        src = id_map.get(edge.source)
        dst = id_map.get(edge.target)
        if not src or not dst:
            continue
        edge_label = _escape_mermaid_text(edge.label or f"L{edge.line or ''}")
        arrow = f'-->|"{edge_label}"|' if edge.resolved else f'-.->|"{edge_label}"|'
        lines.append(f"  {src} {arrow} {dst}")

    lines.append("  classDef routeNode fill:#fff3ed,stroke:#c2410c,color:#181615")
    lines.append("  classDef depNode fill:#eefaf7,stroke:#0f766e,color:#181615")
    lines.append("  classDef callNode fill:#fffdf9,stroke:#334155,color:#181615")
    lines.append(
        "  classDef unresNode fill:#fef9ec,stroke:#b45309,stroke-dasharray: 5 4,color:#92400e"
    )
    return "\n".join(lines)


def route_detail_to_markdown(detail: RouteDetail) -> str:
    """Render a RouteDetail payload as a shareable Markdown report."""
    route = detail.route
    lines = [f"## {route.method} {route.path}", ""]
    lines.append(
        f"- **Handler:** `{route.handler_name}` (`{route.file}:{route.decorator_line}`)"
    )
    if route.tags:
        lines.append(f"- **Tags:** {', '.join(route.tags)}")
    if route.status_code:
        lines.append(f"- **Status:** `{route.status_code}`")
    if route.response_model:
        lines.append(f"- **Response model:** `{route.response_model}`")
    if route.response_class:
        lines.append(f"- **Response class:** `{route.response_class}`")
    if route.is_async:
        lines.append("- **Async:** yes")
    if route.deprecated:
        lines.append("- **Deprecated:** yes")
    if route.summary:
        lines.append(f"- **Summary:** {route.summary}")

    if detail.params:
        lines.extend(["", "### Parameters", ""])
        for p in detail.params:
            ann = f": `{p.annotation}`" if p.annotation else ""
            default = f" = `{p.default}`" if p.default else ""
            lines.append(f"- `{p.name}`{ann}{default} ({p.source})")

    if detail.errors:
        lines.extend(["", "### Raised HTTP Errors", ""])
        for err in detail.errors:
            extra = f" — {err.detail}" if err.detail else ""
            lines.append(
                f"- `{err.status_code}`{extra} (`{err.file}:{err.line}`) in `{err.in_symbol}`"
            )

    if detail.schemas:
        lines.extend(["", "### Schemas", ""])
        for schema in detail.schemas:
            lines.append(
                f"- **{schema.name}** (`{schema.kind}`) (`{schema.file}:{schema.line}`)"
            )
            for field in schema.fields:
                ann = f": `{field.annotation}`" if field.annotation else ""
                req = (
                    "required"
                    if field.required
                    else (f"default `{field.default}`" if field.default else "optional")
                )
                lines.append(f"  - `{field.name}`{ann} ({req})")

    lines.extend(
        ["", "### Call Graph", "", "```mermaid", graph_to_mermaid(route, detail.graph), "```"]
    )

    if detail.lesson:
        lines.extend(["", "### Walkthrough", ""])
        for step in detail.lesson:
            loc = f" (`{step.file}:{step.line or 1}`)" if step.file else ""
            lines.append(f"{step.index}. **{step.title}**{loc} — {step.summary}")

    return "\n".join(lines)
