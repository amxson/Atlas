"""Static diff engine comparing two analyzed Atlas snapshots."""

from __future__ import annotations

from atlas.models import AnalysisDiff, RouteDetail, RouteDiffChange, SchemaDiffChange
from atlas.service import AnalysisService


def _coverage_pct(svc: AnalysisService, analysis_id: str) -> float:
    ov = svc.get_overview(analysis_id)
    total = ov.total_resolved_nodes + ov.total_unresolved_nodes
    return round((ov.total_resolved_nodes / total * 100.0), 1) if total > 0 else 0.0


def _route_key(detail: RouteDetail) -> str:
    return f"{detail.route.method} {detail.route.path}"


def diff_analyses(
    before_svc: AnalysisService,
    before_id: str,
    after_svc: AnalysisService,
    after_id: str,
) -> AnalysisDiff:
    """Compare routes, dependencies, calls, params, errors, schemas, and coverage."""
    b_cached = before_svc._cache[before_id]
    a_cached = after_svc._cache[after_id]

    b_details = {
        _route_key(d): d
        for d in (
            before_svc.get_route_detail(before_id, r.id)
            for r in b_cached.summary.routes
        )
    }
    a_details = {
        _route_key(d): d
        for d in (
            after_svc.get_route_detail(after_id, r.id)
            for r in a_cached.summary.routes
        )
    }

    b_keys = set(b_details)
    a_keys = set(a_details)
    added_routes = sorted(a_keys - b_keys)
    removed_routes = sorted(b_keys - a_keys)

    changed_routes: list[RouteDiffChange] = []
    for key in sorted(b_keys & a_keys):
        bd = b_details[key]
        ad = a_details[key]

        b_deps = {n.label for n in bd.graph.nodes if n.kind == "dependency"}
        a_deps = {n.label for n in ad.graph.nodes if n.kind == "dependency"}
        b_calls = {n.label for n in bd.graph.nodes if n.kind in ("function", "class")}
        a_calls = {n.label for n in ad.graph.nodes if n.kind in ("function", "class")}
        b_params = {f"{p.name}:{p.source}" for p in bd.params}
        a_params = {f"{p.name}:{p.source}" for p in ad.params}
        b_errs = {e.status_code for e in bd.errors}
        a_errs = {e.status_code for e in ad.errors}

        status_changed = (
            f"{bd.route.status_code or 'default'} -> {ad.route.status_code or 'default'}"
            if bd.route.status_code != ad.route.status_code
            else None
        )
        rm_changed = (
            f"{bd.route.response_model or 'none'} -> {ad.route.response_model or 'none'}"
            if bd.route.response_model != ad.route.response_model
            else None
        )
        dep_changed = (
            f"{bd.route.deprecated} -> {ad.route.deprecated}"
            if bd.route.deprecated != ad.route.deprecated
            else None
        )

        change = RouteDiffChange(
            key=key,
            method=ad.route.method,
            path=ad.route.path,
            added_deps=sorted(a_deps - b_deps),
            removed_deps=sorted(b_deps - a_deps),
            added_calls=sorted(a_calls - b_calls),
            removed_calls=sorted(b_calls - a_calls),
            added_params=sorted(a_params - b_params),
            removed_params=sorted(b_params - a_params),
            added_errors=sorted(a_errs - b_errs),
            removed_errors=sorted(b_errs - a_errs),
            status_changed=status_changed,
            response_model_changed=rm_changed,
            deprecated_changed=dep_changed,
        )
        if any(
            (
                change.added_deps,
                change.removed_deps,
                change.added_calls,
                change.removed_calls,
                change.added_params,
                change.removed_params,
                change.added_errors,
                change.removed_errors,
                change.status_changed,
                change.response_model_changed,
                change.deprecated_changed,
            )
        ):
            changed_routes.append(change)

    b_schemas = {s.name: s for s in before_svc.get_schemas(before_id).schemas}
    a_schemas = {s.name: s for s in after_svc.get_schemas(after_id).schemas}
    added_schemas = sorted(set(a_schemas) - set(b_schemas))
    removed_schemas = sorted(set(b_schemas) - set(a_schemas))
    changed_schemas: list[SchemaDiffChange] = []
    for name in sorted(set(b_schemas) & set(a_schemas)):
        bf = {f.name for f in b_schemas[name].fields}
        af = {f.name for f in a_schemas[name].fields}
        if af != bf:
            changed_schemas.append(
                SchemaDiffChange(
                    name=name,
                    added_fields=sorted(af - bf),
                    removed_fields=sorted(bf - af),
                )
            )

    b_cov = _coverage_pct(before_svc, before_id)
    a_cov = _coverage_pct(after_svc, after_id)

    return AnalysisDiff(
        before_label=b_cached.summary.repo.repo,
        after_label=a_cached.summary.repo.repo,
        added_routes=added_routes,
        removed_routes=removed_routes,
        changed_routes=changed_routes,
        added_schemas=added_schemas,
        removed_schemas=removed_schemas,
        changed_schemas=changed_schemas,
        before_coverage_pct=b_cov,
        after_coverage_pct=a_cov,
        coverage_delta_pct=round(a_cov - b_cov, 1),
    )


def format_diff_text(diff: AnalysisDiff) -> str:
    """Format an AnalysisDiff as a concise human-readable report."""
    sign = "+" if diff.coverage_delta_pct >= 0 else ""
    lines = [
        f"Diff: {diff.before_label} -> {diff.after_label}",
        f"Coverage: {diff.before_coverage_pct:.1f}% -> {diff.after_coverage_pct:.1f}% ({sign}{diff.coverage_delta_pct:.1f}%)",
    ]
    if diff.added_routes:
        lines.append("Added routes:")
        for r in diff.added_routes:
            lines.append(f"  + {r}")
    if diff.removed_routes:
        lines.append("Removed routes:")
        for r in diff.removed_routes:
            lines.append(f"  - {r}")
    if diff.changed_routes:
        lines.append("Changed routes:")
        for ch in diff.changed_routes:
            lines.append(f"  ~ {ch.key}")
            for label, vals in (
                ("deps+", ch.added_deps),
                ("deps-", ch.removed_deps),
                ("calls+", ch.added_calls),
                ("calls-", ch.removed_calls),
                ("params+", ch.added_params),
                ("params-", ch.removed_params),
                ("errors+", ch.added_errors),
                ("errors-", ch.removed_errors),
            ):
                if vals:
                    lines.append(f"      {label}: {', '.join(vals)}")
            if ch.status_changed:
                lines.append(f"      status: {ch.status_changed}")
            if ch.response_model_changed:
                lines.append(f"      response_model: {ch.response_model_changed}")
            if ch.deprecated_changed:
                lines.append(f"      deprecated: {ch.deprecated_changed}")
    if diff.added_schemas or diff.removed_schemas or diff.changed_schemas:
        lines.append("Schemas:")
        for s in diff.added_schemas:
            lines.append(f"  + {s}")
        for s in diff.removed_schemas:
            lines.append(f"  - {s}")
        for sc in diff.changed_schemas:
            parts = []
            if sc.added_fields:
                parts.append(f"+{', '.join(sc.added_fields)}")
            if sc.removed_fields:
                parts.append(f"-{', '.join(sc.removed_fields)}")
            lines.append(f"  ~ {sc.name} ({'; '.join(parts)})")
    if (
        not diff.added_routes
        and not diff.removed_routes
        and not diff.changed_routes
        and not diff.added_schemas
        and not diff.removed_schemas
        and not diff.changed_schemas
    ):
        lines.append("No route or schema changes detected.")
    return "\n".join(lines)
