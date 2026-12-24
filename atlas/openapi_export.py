"""Static OpenAPI 3.1.0 document generator backed by Atlas AST metadata."""

from __future__ import annotations

import re
from typing import Any

from atlas.models import AnalysisSummary, RouteDetail, SchemaModel

_HTTP_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD", "TRACE"}

_SIMPLE_TYPE_MAP: dict[str, dict[str, Any]] = {
    "str": {"type": "string"},
    "string": {"type": "string"},
    "uuid": {"type": "string", "format": "uuid"},
    "datetime": {"type": "string", "format": "date-time"},
    "date": {"type": "string", "format": "date"},
    "charfield": {"type": "string"},
    "textfield": {"type": "string"},
    "emailfield": {"type": "string", "format": "email"},
    "slugfield": {"type": "string"},
    "uuidfield": {"type": "string", "format": "uuid"},
    "urlfield": {"type": "string", "format": "uri"},
    "int": {"type": "integer"},
    "integer": {"type": "integer"},
    "integerfield": {"type": "integer"},
    "autofield": {"type": "integer"},
    "bigautofield": {"type": "integer"},
    "float": {"type": "number"},
    "number": {"type": "number"},
    "floatfield": {"type": "number"},
    "decimalfield": {"type": "number"},
    "bool": {"type": "boolean"},
    "boolean": {"type": "boolean"},
    "booleanfield": {"type": "boolean"},
    "dict": {"type": "object"},
    "any": {},
    "object": {"type": "object"},
}


def normalize_openapi_path(raw_path: str) -> str:
    """Convert FastAPI, Flask, and Django path syntax into OpenAPI `{param}` templates."""
    path = re.sub(
        r"\(\?P<([A-Za-z_][A-Za-z0-9_]*)(?:>[^)]*)\)",
        r"{\1}",
        raw_path,
    )
    path = re.sub(
        r"<(?:[A-Za-z_][A-Za-z0-9_]*:)?([A-Za-z_][A-Za-z0-9_]*)>",
        r"{\1}",
        path,
    )
    path = re.sub(r"\{([A-Za-z_][A-Za-z0-9_]*):[^}]+\}", r"{\1}", path)
    if not path.startswith("/"):
        path = "/" + path
    return path


def _annotation_to_json_schema(
    annotation: str | None, known_schemas: set[str]
) -> dict[str, Any]:
    if not annotation:
        return {}
    ann = annotation.strip()

    if ann.endswith("| None") or ann.startswith("None |"):
        inner = ann.replace("| None", "").replace("None |", "").strip()
        return {"anyOf": [_annotation_to_json_schema(inner, known_schemas), {"type": "null"}]}

    opt_match = re.match(r"^(?:typing\.)?Optional\[(.+)\]$", ann)
    if opt_match:
        inner = opt_match.group(1).strip()
        return {"anyOf": [_annotation_to_json_schema(inner, known_schemas), {"type": "null"}]}

    list_match = re.match(r"^(?:typing\.)?(?:List|list|Sequence|set|Set)\[(.+)\]$", ann)
    if list_match:
        return {
            "type": "array",
            "items": _annotation_to_json_schema(list_match.group(1).strip(), known_schemas),
        }

    dict_match = re.match(r"^(?:typing\.)?(?:Dict|dict)\[.+\]$", ann)
    if dict_match:
        return {"type": "object"}

    leaf = ann.rsplit(".", 1)[-1]
    if leaf in known_schemas:
        return {"$ref": f"#/components/schemas/{leaf}"}
    mapped = _SIMPLE_TYPE_MAP.get(leaf.lower())
    if mapped is not None:
        return dict(mapped)
    return {}


def _extract_numeric_status(raw: str | None, default: str = "200") -> str:
    if not raw:
        return default
    m = re.search(r"\b([1-5]\d{2})\b", raw)
    if m:
        return m.group(1)
    upper = raw.upper()
    named = {
        "OK": "200",
        "CREATED": "201",
        "NO_CONTENT": "204",
        "BAD_REQUEST": "400",
        "UNAUTHORIZED": "401",
        "FORBIDDEN": "403",
        "NOT_FOUND": "404",
        "CONFLICT": "409",
        "UNPROCESSABLE": "422",
    }
    for key, code in named.items():
        if key in upper:
            return code
    return default


def _build_component_schemas(schemas: list[SchemaModel]) -> dict[str, Any]:
    known_names = {s.name for s in schemas}
    components: dict[str, Any] = {}
    for schema in schemas:
        properties: dict[str, Any] = {}
        required: list[str] = []
        for field in schema.fields:
            properties[field.name] = _annotation_to_json_schema(
                field.annotation, known_names
            )
            if field.required:
                required.append(field.name)
        obj: dict[str, Any] = {"type": "object", "properties": properties}
        if required:
            obj["required"] = required
        components[schema.name] = obj
    return components


def build_openapi_spec(
    summary: AnalysisSummary,
    details: list[RouteDetail],
    schemas: list[SchemaModel],
) -> dict[str, Any]:
    """Build an OpenAPI 3.1.0 dictionary from analyzed route details and schemas."""
    known_schema_names = {s.name for s in schemas}
    component_schemas = _build_component_schemas(schemas)
    paths: dict[str, dict[str, Any]] = {}

    fw_text = ", ".join(summary.frameworks) if summary.frameworks else "Python"
    for detail in details:
        route = detail.route
        method_upper = route.method.upper()
        if method_upper == "WS":
            continue
        is_any = method_upper == "ANY"
        op_method = "get" if is_any else method_upper.lower()
        if not is_any and method_upper not in _HTTP_METHODS:
            continue

        oa_path = normalize_openapi_path(route.path)
        op: dict[str, Any] = {
            "operationId": f"{op_method}_{route.handler_name}_{route.id[:6]}",
            "summary": route.summary or route.handler_name,
        }
        if route.tags:
            op["tags"] = list(route.tags)
        if route.deprecated:
            op["deprecated"] = True
        if is_any:
            op["x-atlas-any-method"] = True
        op["x-atlas-framework"] = route.framework
        op["x-atlas-source"] = f"{route.file}:{route.decorator_line}"

        parameters: list[dict[str, Any]] = []
        body_props: dict[str, Any] = {}
        body_required: list[str] = []
        body_content_type = "application/json"
        body_schema_ref: dict[str, Any] | None = None

        for p in detail.params:
            if p.source in ("depends",):
                continue
            if p.source in ("path", "query", "header", "cookie"):
                param_obj: dict[str, Any] = {
                    "name": p.name,
                    "in": p.source,
                    "required": p.source == "path" or p.default is None,
                    "schema": _annotation_to_json_schema(p.annotation, known_schema_names),
                }
                parameters.append(param_obj)
            elif p.source in ("body", "form", "file"):
                if p.source == "form":
                    body_content_type = "application/x-www-form-urlencoded"
                elif p.source == "file":
                    body_content_type = "multipart/form-data"
                p_schema = _annotation_to_json_schema(p.annotation, known_schema_names)
                if "$ref" in p_schema and body_schema_ref is None and p.source == "body":
                    body_schema_ref = p_schema
                else:
                    body_props[p.name] = p_schema
                    if p.default is None:
                        body_required.append(p.name)

        # Ensure every template `{param}` in the path exists in parameters.
        converter_types: dict[str, str] = {}
        for cname, pname in re.findall(r"<([A-Za-z_][A-Za-z0-9_]*):([A-Za-z_][A-Za-z0-9_]*)>", route.path):
            converter_types[pname] = cname.lower()
        for pname, cname in re.findall(r"\{([A-Za-z_][A-Za-z0-9_]*):([A-Za-z_][A-Za-z0-9_]*)\}", route.path):
            converter_types[pname] = cname.lower()

        existing_path_params = {
            p["name"] for p in parameters if p.get("in") == "path"
        }
        for pname in re.findall(r"\{([A-Za-z_][A-Za-z0-9_]*)\}", oa_path):
            if pname not in existing_path_params:
                inferred = _SIMPLE_TYPE_MAP.get(converter_types.get(pname, ""))
                parameters.append(
                    {
                        "name": pname,
                        "in": "path",
                        "required": True,
                        "schema": dict(inferred) if inferred else {"type": "string"},
                    }
                )

        if parameters:
            op["parameters"] = parameters

        if body_schema_ref is not None:
            op["requestBody"] = {
                "required": True,
                "content": {body_content_type: {"schema": body_schema_ref}},
            }
        elif body_props:
            obj_schema: dict[str, Any] = {"type": "object", "properties": body_props}
            if body_required:
                obj_schema["required"] = body_required
            op["requestBody"] = {
                "content": {body_content_type: {"schema": obj_schema}}
            }

        responses: dict[str, Any] = {}
        ok_status = _extract_numeric_status(route.status_code, default="200")
        ok_resp: dict[str, Any] = {"description": "Successful Response"}
        if route.response_model:
            resp_schema = _annotation_to_json_schema(
                route.response_model, known_schema_names
            )
            if resp_schema:
                ok_resp["content"] = {"application/json": {"schema": resp_schema}}
        elif detail.schemas and route.framework == "django" and op_method != "delete":
            ok_resp["content"] = {
                "application/json": {
                    "schema": {
                        "$ref": f"#/components/schemas/{detail.schemas[0].name}"
                    }
                }
            }
        responses[ok_status] = ok_resp

        for err in detail.errors:
            code = _extract_numeric_status(err.status_code, default="500")
            if code not in responses:
                responses[code] = {
                    "description": err.detail or f"Raised error ({err.status_code})"
                }

        op["responses"] = responses
        path_item = paths.setdefault(oa_path, {})
        path_item[op_method] = op

    spec: dict[str, Any] = {
        "openapi": "3.1.0",
        "info": {
            "title": f"{summary.repo.owner}/{summary.repo.repo}",
            "version": "0.1.0",
            "description": f"Generated statically by Atlas from {fw_text} AST metadata ({summary.stats.routes_found} routes).",
        },
        "paths": dict(sorted(paths.items())),
    }
    if component_schemas:
        spec["components"] = {"schemas": dict(sorted(component_schemas.items()))}
    return spec
