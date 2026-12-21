"""Text export helpers for Atlas route graphs."""

from __future__ import annotations

import html
import re

from atlas.models import RepoMetadata, RouteDetail, RouteGraph, RouteSummary, SourceSnippet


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


def _render_snippet_html(snippet: SourceSnippet | None) -> str:
    if snippet is None or not snippet.lines:
        return ""
    rows: list[str] = []
    for line in snippet.lines:
        cls = "code-line is-hl" if line.num == snippet.highlight_line else "code-line"
        rows.append(
            f'<div class="{cls}"><span class="ln">{line.num}</span>'
            f'<span class="tx">{html.escape(line.text)}</span></div>'
        )
    return (
        f'<div class="snippet-loc">{html.escape(snippet.file)}:{snippet.highlight_line}</div>'
        f'<pre class="code">{"".join(rows)}</pre>'
    )


def route_detail_to_html(
    detail: RouteDetail, repo: RepoMetadata | None = None
) -> str:
    """Render a self-contained, HTML-escaped standalone report for a single route."""
    route = detail.route
    esc = html.escape
    title = f"{route.method} {route.path}"
    repo_label = (
        f"{esc(repo.owner)}/{esc(repo.repo)} @ {esc(repo.ref)}"
        if repo is not None
        else "Local analysis"
    )

    fw_cls = f"chip fw-{route.framework}"
    meta_chips: list[str] = [
        f'<span class="{esc(fw_cls)}">{esc(route.framework.upper())}</span>',
        f'<span class="chip">{esc(route.file)}:{route.decorator_line}</span>',
    ]
    if route.tags:
        meta_chips.append(f'<span class="chip">tags: {esc(", ".join(route.tags))}</span>')
    if route.status_code:
        meta_chips.append(f'<span class="chip">status: {esc(route.status_code)}</span>')
    if route.response_model:
        meta_chips.append(f'<span class="chip">model: {esc(route.response_model)}</span>')
    if route.response_class:
        meta_chips.append(f'<span class="chip">response: {esc(route.response_class)}</span>')
    if route.is_async:
        meta_chips.append('<span class="chip">async</span>')
    if route.deprecated:
        meta_chips.append('<span class="chip warn">deprecated</span>')

    params_html = ""
    if detail.params:
        items = "".join(
            f"<li><code>{esc(p.name)}</code>"
            f"{f': <code>{esc(p.annotation)}</code>' if p.annotation else ''}"
            f"{f' = <code>{esc(p.default)}</code>' if p.default else ''} "
            f'<span class="tag">{esc(p.source.upper())}</span></li>'
            for p in detail.params
        )
        params_html = f"<section><h2>Parameters</h2><ul>{items}</ul></section>"

    errors_html = ""
    if detail.errors:
        items = "".join(
            f"<li><code>{esc(err.status_code)}</code>"
            f"{f' — {esc(err.detail)}' if err.detail else ''} "
            f'<span class="muted">({esc(err.file)}:{err.line} in {esc(err.in_symbol)})</span>'
            f"{_render_snippet_html(err.snippet)}</li>"
            for err in detail.errors
        )
        errors_html = f"<section><h2>Raised Errors</h2><ul>{items}</ul></section>"

    schemas_html = ""
    if detail.schemas:
        cards: list[str] = []
        for schema in detail.schemas:
            rows = "".join(
                f"<tr><td><code>{esc(f.name)}</code></td>"
                f"<td><code>{esc(f.annotation or 'Any')}</code></td>"
                f"<td>{'required' if f.required else esc(f'default {f.default}' if f.default else 'optional')}</td></tr>"
                for f in schema.fields
            )
            cards.append(
                f'<div class="card"><h3>{esc(schema.name)} '
                f'<span class="tag">{esc(schema.kind.upper())}</span></h3>'
                f'<div class="muted">{esc(schema.file)}:{schema.line}</div>'
                f'<table><tbody>{rows}</tbody></table></div>'
            )
        schemas_html = f"<section><h2>Schemas</h2>{''.join(cards)}</section>"

    mermaid_text = graph_to_mermaid(route, detail.graph)
    steps_html = "".join(
        f'<div class="card step"><div class="step-head">'
        f'<span class="tag">{step.index} · {esc(step.kind.upper())}</span> '
        f"<strong>{esc(step.title)}</strong></div>"
        f"<p>{esc(step.summary)}</p>"
        f"{_render_snippet_html(step.call_snippet or step.target_snippet)}</div>"
        for step in detail.lesson
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Atlas Report — {esc(title)}</title>
<style>
  :root {{ color-scheme: light; --bg: #f8f5ef; --card: #fffdf9; --border: #d8cfc0; --text: #181615; --muted: #625b52; --accent: #c2410c; --teal: #0f766e; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; padding: 24px; background: var(--bg); color: var(--text); font-family: system-ui, -apple-system, 'Segoe UI', sans-serif; line-height: 1.5; }}
  main {{ max-width: 920px; margin: 0 auto; }}
  header {{ border-bottom: 1px solid var(--border); padding-bottom: 14px; margin-bottom: 20px; }}
  h1 {{ margin: 4px 0 8px; font-family: ui-monospace, Consolas, monospace; font-size: 1.35rem; }}
  h2 {{ font-family: ui-monospace, Consolas, monospace; font-size: 0.9rem; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); margin: 24px 0 10px; }}
  h3 {{ margin: 0 0 6px; font-family: ui-monospace, Consolas, monospace; font-size: 0.95rem; }}
  .repo {{ font-family: ui-monospace, Consolas, monospace; font-size: 0.78rem; color: var(--muted); }}
  .chips {{ display: flex; flex-wrap: wrap; gap: 6px; }}
  .chip, .tag {{ font-family: ui-monospace, Consolas, monospace; font-size: 0.72rem; padding: 2px 7px; border-radius: 4px; border: 1px solid var(--border); background: var(--card); }}
  .chip.warn {{ background: #fef2f2; border-color: #fecaca; color: #991b1b; }}
  .chip.fw-fastapi {{ background: #eefaf7; border-color: #99f6e4; color: #0f766e; }}
  .chip.fw-flask {{ background: #eff6ff; border-color: #bfdbfe; color: #1d4ed8; }}
  .chip.fw-django {{ background: #ecfdf5; border-color: #a7f3d0; color: #065f46; }}
  .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 7px; padding: 12px 14px; margin-bottom: 10px; }}
  .muted, .snippet-loc {{ color: var(--muted); font-family: ui-monospace, Consolas, monospace; font-size: 0.74rem; margin-top: 6px; }}
  pre.code, pre.mermaid {{ background: #1e1c1a; color: #f6f3ed; padding: 10px 12px; border-radius: 6px; overflow: auto; font-family: ui-monospace, Consolas, monospace; font-size: 0.76rem; margin: 6px 0 0; }}
  .code-line {{ display: flex; gap: 12px; white-space: pre; }}
  .code-line.is-hl {{ background: rgba(194, 65, 12, 0.28); }}
  .ln {{ color: #9c9283; user-select: none; min-width: 28px; text-align: right; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 8px; font-size: 0.8rem; }}
  td {{ border-top: 1px solid var(--border); padding: 4px 6px 4px 0; }}
  ul {{ padding-left: 20px; }}
</style>
</head>
<body>
<main>
  <header>
    <div class="repo">Atlas static report · {repo_label}</div>
    <h1>{esc(title)}</h1>
    <div class="chips">{''.join(meta_chips)}</div>
    {f'<p>{esc(route.summary)}</p>' if route.summary else ''}
  </header>
  {params_html}
  {errors_html}
  {schemas_html}
  <section>
    <h2>Call Graph (Mermaid)</h2>
    <pre class="mermaid">{esc(mermaid_text)}</pre>
  </section>
  <section>
    <h2>Walkthrough</h2>
    {steps_html}
  </section>
</main>
</body>
</html>"""
