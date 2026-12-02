"""Plan Looker SQL-only evidence from a customer's local sources (no network)."""

import argparse
import json
import importlib.util
import re
from pathlib import Path
import sys

_spec = importlib.util.spec_from_file_location("looker_capture", Path(__file__).with_name("looker_capture.py"))
C = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(C)
F, need = C.F, C.need
INTAKE = "looker-compile-intake.v1"
REPORT = "looker-compile-plan.v1"
RECEIPTS = "looker-archive-sql-receipts.v1"
MAX_ROWS = 5000
CONTEXT_FIELDS = {"source_instance", "expected_user_id", "principal_ref", "authorization_ref",
                  "source_revision", "timezone", "locale", "data_time_policy", "evidence_mode"}


def read_json(path):
    raw = F.read_file(path, F.MAX_JSON)
    return F.decode(raw), F.raw_sha(raw)


def string_map(value):
    return (isinstance(value, dict) and len(value) <= 100 and all(
        C.text(k, 256) and isinstance(v, str) and len(v) <= 4000 for k, v in value.items()))


def id_list(value):
    return isinstance(value, list) and len(value) <= 200 and all(C.opaque(x) for x in value) and len(set(value)) == len(value)


def validate_intake(intake):
    need(isinstance(intake, dict) and set(intake) == {"schema_version", "context", "dashboards"}
         and intake["schema_version"] == INTAKE, "compile_intake_required")
    ctx = intake["context"]
    need(isinstance(ctx, dict) and set(ctx) == CONTEXT_FIELDS, "compile_context_required")
    scopes = intake["dashboards"]
    need(isinstance(scopes, list) and 0 < len(scopes) <= 50, "dashboard_scope_required")
    ids = set()
    for scope in scopes:
        need(isinstance(scope, dict) and set(scope) <= {"id", "element_ids", "cases", "definition_gaps", "auto_control_limit"}
             and C.opaque(scope.get("id")) and scope["id"] not in ids, "dashboard_scope_invalid")
        ids.add(scope["id"])
        need(type(scope.get("auto_control_limit", 0)) is int and 0 <= scope.get("auto_control_limit", 0) <= 16,
             "auto_control_limit_invalid")
        if "element_ids" in scope:
            need(id_list(scope["element_ids"]) and scope["element_ids"], "element_scope_invalid")
        cases = scope.get("cases", [])
        need(isinstance(cases, list) and len(cases) <= 64, "case_budget_exceeded")
        state_ids = {"default"}
        for case in cases:
            need(isinstance(case, dict) and set(case) <= {"state_id", "controls", "parameters", "element_ids"}
                 and C.local_id(case.get("state_id")) and case["state_id"] not in state_ids
                 and string_map(case.get("controls", {})) and string_map(case.get("parameters", {}))
                 and (case.get("controls") or case.get("parameters")), "reviewed_case_invalid")
            if "element_ids" in case:
                need(id_list(case["element_ids"]) and case["element_ids"], "case_element_scope_invalid")
                if "element_ids" in scope:
                    need(set(case["element_ids"]) <= set(scope["element_ids"]), "case_outside_scope")
            state_ids.add(case["state_id"])
        gaps = scope.get("definition_gaps", [])
        need(isinstance(gaps, list) and len(gaps) <= 100, "definition_gap_limit")
        for gap in gaps:
            need(isinstance(gap, dict) and set(gap) == {"element_id", "state_id", "kind", "required_source", "reference"}
                 and C.opaque(gap["element_id"]) and gap["state_id"] in state_ids
                 and gap["kind"] in ("materialized_table_only", "unseen_branch", "source_file_required")
                 and C.text(gap["required_source"]) and C.text(gap["reference"]), "definition_gap_invalid")
            matching_case = next((c for c in cases if c["state_id"] == gap["state_id"]), {})
            for owner in (scope, matching_case):
                need("element_ids" not in owner or gap["element_id"] in owner["element_ids"], "definition_gap_outside_scope")
    F.secret_check(intake)


def requested_state(ctx, state_id, filters, parameters):
    return {"state_id": state_id, "filters": filters, "parameters": parameters,
            "timezone": ctx["timezone"], "locale": ctx["locale"], "principal": ctx["expected_user_id"],
            "data_time_policy": ctx["data_time_policy"]}


def request_for(ctx, did, state, bindings):
    key = F.sha([ctx, did, state, bindings])[:24]
    request = {"schema_version": C.REQUEST, "capture_id": "sql-" + key, "api_version": "4.0",
               "dashboard_id": did, "source_instance": ctx["source_instance"],
               "expected_user_id": ctx["expected_user_id"], "principal_ref": ctx["principal_ref"],
               "authorization_ref": ctx["authorization_ref"], "source_revision": ctx["source_revision"],
               "evidence_mode": ctx["evidence_mode"], "target_surface": "both", "route": "unselected",
               "route_reference": None, "state": state, "queries": [], "renders": [],
               "views": [{"element_id": x, "tab_id": None, "layout_id": None}
                         for x in dict.fromkeys(r["element_id"] for r in bindings)]}
    if bindings:
        request["compilations"] = bindings
    return C.validate_request(request, require_service=True)


def archive_inputs(root, ids, instance):
    if root is None:
        return {}, None
    manifest, digest = read_json(Path(root) / "manifest.json")
    need(isinstance(manifest, dict) and str(manifest.get("schema_version")) in ("1.0", "1.1", "1.2")
         and isinstance(manifest.get("archive"), dict) and manifest["archive"].get("source_type", "looker") == "looker"
         and isinstance(manifest.get("items"), list), "looker_archive_required")
    origin = manifest["archive"].get("source_instance")
    need(not origin or origin == instance, "archive_instance_mismatch")
    selected = {}
    total_bytes = 0
    for item in manifest["items"]:
        if not isinstance(item, dict) or item.get("type") != "dashboard" or str(item.get("id")) not in ids:
            continue
        did = str(item["id"])
        need(did not in selected, "ambiguous_archived_dashboard")
        tiles = selected[did] = {}
        rows = item.get("tiles")
        need(isinstance(rows, list) and len(rows) <= 2000, "archive_tiles_invalid")
        for tile in rows:
            need(isinstance(tile, dict) and tile.get("id") is not None, "archive_tile_missing_id")
            eid = str(tile["id"])
            if ids[did] is not None and eid not in ids[did]:
                continue
            need(C.opaque(eid) and eid not in tiles, "ambiguous_archive_tile")
            qid = tile.get("query_id")
            entry = {"kind": tile.get("kind"), "query_id": str(qid) if qid is not None else None,
                     "model": tile.get("model"), "explore": tile.get("explore"), "sql": None}
            if tile.get("sql"):
                path = F.source_path(tile["sql"])
                need(path.startswith("content/") and path.lower().endswith(".sql"), "archive_sql_path_rejected")
                try:
                    raw = F.read_file(Path(root) / path)
                except FileNotFoundError:
                    entry["sql"] = {"path": path, "missing": True}
                else:
                    total_bytes += len(raw)
                    need(total_bytes <= F.MAX_TOTAL, "archive_sql_budget_exceeded")
                    entry["sql"] = {"path": path, "sha256": F.raw_sha(raw), "bytes": len(raw)}
                    try:
                        C.validate_sql(raw)
                    except C.CaptureError as exc:
                        entry["sql"]["issue"] = str(exc)
            tiles[eid] = entry
    return selected, digest


def verified_captures(paths, ctx, ids, checked_captures):
    metadata, observations, interrupted = {}, {}, {}
    need(len(paths) <= 100, "capture_budget_exceeded")
    for path in paths:
        cap = C.check_capture(path)
        src, req = cap["source"], cap["request"]
        did = req["dashboard_id"]
        need(did in ids and req["source_instance"] == ctx["source_instance"]
             and req["principal_ref"] == ctx["principal_ref"] and req["source_revision"] == ctx["source_revision"]
             and (req["evidence_mode"] == ctx["evidence_mode"] or
                  (req["evidence_mode"] == "manual_transfer" and ctx["evidence_mode"] == "live_tenant")),
             "capture_does_not_match_intake")
        user = src["identity"].get("observed_user_id")
        need(ctx["expected_user_id"] is None or user is None or ctx["expected_user_id"] == user, "capture_principal_mismatch")
        supplied = cap["producer"]["mode"] in ("supplied_api", "supplied_files")
        if cap["status"] in ("partial", "blocked") and not supplied:
            interrupted.setdefault(cap["request_sha256"], []).append({
                "capture_id": cap["capture_id"], "capture_hash": cap["content_hash"], "status": cap["status"]})
        if not src.get("dashboard_export") or cap["status"] != "complete" and not supplied:
            continue
        wrapped = src["dashboard_export"]
        if wrapped.get("kind") == "looker_dashboard_export":
            body = C.dashboard(wrapped)
            deps = list(src["dependencies"])
            for group, kind in (("looks", "look"), ("queries", "query")):
                entries = wrapped.get(group, [])
                need(isinstance(entries, list), "wrapped_dependency_list_invalid")
                for entry in entries:
                    need(isinstance(entry, dict) and C.opaque(entry.get("id")), "wrapped_dependency_identity_invalid")
                    deps.append({"kind": kind, "id": entry["id"], "payload": entry, "payload_sha256": F.sha(entry)})
            need(len({(d["kind"], d["id"]) for d in deps}) == len(deps), "ambiguous_wrapped_dependency")
            src = {**src, "dashboard_export": body, "dashboard_export_sha256": F.sha(body), "dependencies": deps}
        src = {**src, "supplied_metadata": supplied}
        previous = metadata.get(did)
        if previous:
            need(previous["dashboard_export_sha256"] == src["dashboard_export_sha256"], "dashboard_changed_between_captures")
            deps = {(d["kind"], d["id"]): d for d in previous["dependencies"]}
            for d in src["dependencies"]:
                key = d["kind"], d["id"]
                need(key not in deps or deps[key]["payload_sha256"] == d["payload_sha256"], "query_changed_between_captures")
                deps[key] = d
            metadata[did] = {**src, "dependencies": list(deps.values()),
                             "supplied_metadata": supplied and previous["supplied_metadata"]}
        else:
            metadata[did] = src
        if (not supplied and req["evidence_mode"] == ctx["evidence_mode"]
                and (ctx["expected_user_id"] is None or user == ctx["expected_user_id"])):
            for result in cap.get("compilations", []):
                key = (result["source_query_id"], result["source_query_sha256"], result["query_fingerprint"], result["state_sha256"])
                observations.setdefault(key, []).append((did, result, cap["content_hash"]))
                if checked_captures is not None:
                    checked_captures[cap["content_hash"], result["binding_id"]] = (Path(path).parent, cap, result)
    return metadata, observations, interrupted


def listeners(element, query):
    mapping = {}
    direct = element.get("listen")
    maker = element.get("result_maker") or {}
    filterables = maker.get("filterables") if isinstance(maker, dict) else None
    known = isinstance(direct, dict) or isinstance(filterables, list)
    pairs = list(direct.items()) if isinstance(direct, dict) else []
    for target in filterables or []:
        if not isinstance(target, dict):
            return None
        if target.get("model") not in (None, query.get("model")) or target.get("view") not in (None, query.get("view")):
            continue
        rules = target.get("listen") or []
        if not isinstance(rules, list) or any(not isinstance(rule, dict) for rule in rules):
            return None
        pairs.extend((rule.get("dashboard_filter_name"), rule.get("field")) for rule in rules)
    for name, field in pairs:
        if not C.text(name) or not C.text(field) or mapping.get(name, field) != field:
            return None
        mapping[name] = field
    return mapping if known else None


def filter_defaults(dashboard):
    defaults = {}
    filters = dashboard.get("dashboard_filters")
    if not isinstance(filters, list):
        return None
    for f in filters:
        if not isinstance(f, dict) or not C.text(f.get("name")) or f["name"] in defaults:
            return None
        defaults[f["name"]] = f
    return defaults


def tile_query(element, deps):
    refs = C.references("dashboard", {"dashboard_elements": [element]})
    if any(kind == "merge_query" for kind, _ in refs):
        return None, "merged_result_needs_native_merge_definition_and_validation"
    query_ids = {oid for kind, oid in refs if kind == "query"}
    for kind, oid in refs:
        if kind != "look":
            continue
        if (kind, oid) in deps:
            query_ids.update(qid for k, qid in C.references(kind, deps[kind, oid]) if k == "query")
        elif not query_ids:
            return None, "retrieve_saved_look_by_id"
    if len(query_ids) != 1:
        return None, "retrieve_unambiguous_tile_query_definition"
    qid = query_ids.pop()
    query = deps.get(("query", qid))
    if query is None:
        for owner in (element, element.get("look"), element.get("result_maker")):
            candidate = owner.get("query") if isinstance(owner, dict) else None
            if isinstance(candidate, dict) and candidate.get("id") == qid:
                query = candidate
                break
    if not query or not query.get("model") or not query.get("view") or not query.get("fields"):
        return None, "retrieve_saved_query_by_id"
    return query, None


def tile_binding(dash, element, defs, query, case, row, context):
    if defs is None:
        return "retrieve_dashboard_filter_definitions"
    listen = listeners(element, query)
    if defs and listen is None:
        return "verify_tile_filter_listeners"
    listen = listen or {}
    changes = case.get("controls", {})
    parameters = case.get("parameters", {})
    if (set(changes) | set(listen)) - set(defs):
        return "verify_named_dashboard_control"
    if changes and not set(changes).intersection(listen) and not parameters:
        row["status"] = "outside_scope"
        return "control_does_not_apply_to_tile"
    applied = {}
    for name, field in listen.items():
        definition = defs[name]
        if name not in changes and "default_value" not in definition:
            return "verify_dashboard_default_value"
        value = changes.get(name, definition.get("default_value"))
        if value is None or value == "":
            if definition.get("required") or field in (query.get("filters") or {}):
                return "verify_empty_dashboard_filter_behavior"
            continue
        if not isinstance(value, str):
            return "verify_dashboard_filter_value_type"
        if field in applied and applied[field] != value:
            return "conflicting_controls_target_same_field"
        applied[field] = value
    for field, value in parameters.items():
        if field not in (query.get("filters") or {}) and field not in listen.values():
            return "verify_parameter_binding_in_source_query_or_listener"
        if field in applied and applied[field] != value:
            return "conflicting_parameter_and_dashboard_control"
        applied[field] = value
    zone = dash.get("query_timezone")
    if zone and zone != query.get("query_timezone"):
        return "verify_dashboard_timezone_in_saved_query"
    if zone and context["timezone"] != zone:
        return "review_capture_timezone_for_dashboard"
    digest = F.sha(query)
    row["source_query_sha256"] = digest
    row["filter_overrides"] = {k: v for k, v in applied.items() if (query.get("filters") or {}).get(k) != v}
    return None


def load_receipts(path, manifest_hash):
    if path is None:
        return {}, None
    data, digest = read_json(path)
    need(manifest_hash and isinstance(data, dict) and set(data) == {"schema_version", "archive_manifest_sha256", "rows"}
         and data["schema_version"] == RECEIPTS and data["archive_manifest_sha256"] == manifest_hash
         and isinstance(data["rows"], list) and len(data["rows"]) <= MAX_ROWS, "archive_receipts_invalid")
    fields = {"dashboard_id", "element_id", "state_id", "sql_path", "sql_sha256", "source_query_id",
              "source_query_sha256", "query_fingerprint", "context", "receipt_reference", "evidence_mode"}
    rows = {}
    for item in data["rows"]:
        need(isinstance(item, dict) and set(item) == fields and C.text(item["receipt_reference"])
             and item["evidence_mode"] in ("live_tenant", "manual_transfer", "synthetic_fixture")
             and all(C.opaque(item[k]) for k in ("dashboard_id", "element_id", "state_id", "source_query_id")),
             "archive_receipt_invalid")
        key = item["dashboard_id"], item["element_id"], item["state_id"]
        need(key not in rows, "ambiguous_archive_receipt")
        rows[key] = item
    return rows, digest


def effective_context(ctx, state, query):
    request = {**ctx, "state": state, "api_version": "4.0"}
    return C.compilation_context(request, ctx["expected_user_id"], query)


def select_observation(row, context, evidence_mode, archive_tile, manifest_hash, receipts, receipt_hash, observations):
    key = (row["source_query_id"], row["source_query_sha256"], row["query_fingerprint"], F.sha(row["requested_state"]))
    candidates = []
    shareable = C.shareable_compilation_context(context)
    for did, result, cap_hash in observations.get(key, ()):
        direct = (did == row["dashboard_id"] and result["element_id"] == row["element_id"]
                  and result["binding_id"] == row["binding_id"])
        expected_context = context
        if direct and context["observed_user_id"] is None:
            expected_context = {**context, "observed_user_id": result["context"]["observed_user_id"]}
        if (shareable or direct) and result["context"] == expected_context:
            sql = result["sql_file"]
            evidence = {"capture_hash": cap_hash, "binding_id": result["binding_id"], "sql_sha256": sql["sha256"],
                        "bytes": sql["bytes"], "dashboard_id": did, "element_id": result["element_id"]}
            candidates.append((0 if direct else 1, cap_hash, "checked_compilation", evidence))
    receipt = receipts.get((row["dashboard_id"], row["element_id"], row["state_id"]))
    if receipt and receipt["evidence_mode"] == evidence_mode and archive_tile and shareable:
        sql = archive_tile["sql"] or {}
        if (not sql.get("issue") and archive_tile["query_id"] == row["source_query_id"] and sql.get("sha256") == receipt["sql_sha256"]
                and sql.get("path") == receipt["sql_path"] and receipt["context"] == context
                and all(receipt[k] == row[k] for k in ("source_query_id", "source_query_sha256", "query_fingerprint"))):
            evidence = {**receipt, "archive_manifest_sha256": manifest_hash, "receipt_sha256": receipt_hash,
                        "bytes": sql["bytes"]}
            candidates.append((2, receipt_hash, "reviewed_archive_compilation", evidence))
    if len({c[3]["sql_sha256"] for c in candidates}) > 1:
        row["reason"] = "conflicting_sql_observations_review_context"
    elif candidates:
        _, _, reason, evidence = min(candidates, key=lambda c: (c[0], c[1], c[3].get("binding_id", "")))
        row.update(status="observed", reason=reason, evidence=evidence)


def control_cases(scope, defs, room, options):
    """Offer only discrete values recorded by the dashboard. Expansion is explicitly bounded."""
    named = scope.get("cases", [])
    cases = [{"state_id": "default"}, *named]
    matches = {(name, value): c["state_id"] for c in named if len(c.get("controls", {})) == 1
               and not c.get("parameters") and not c.get("element_ids") for name, value in c["controls"].items()}
    limit = min(scope.get("auto_control_limit", 0), max(0, room - len(cases)), 64 - len(named))
    for name, f in sorted((defs or {}).items()):
        ui = f.get("ui_config")
        choices = ui.get("options") if isinstance(ui, dict) else None
        if not isinstance(choices, list):
            continue
        need(len(choices) <= MAX_ROWS, "control_option_budget_exceeded")
        for value in dict.fromkeys(x for x in choices if C.text(x, 256)):
            need(len(options) < MAX_ROWS, "control_option_budget_exceeded")
            state_id = matches.get((name, value))
            selection = "reviewed_case" if state_id else "unselected"
            if value == f.get("default_value"):
                state_id, selection = "default", "default"
            elif not state_id and limit and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _]{0,127}", value):
                state_id = "control-" + F.sha([scope["id"], name, value])[:24]
                need(all(c["state_id"] != state_id for c in cases), "generated_case_id_collision")
                cases.append({"state_id": state_id, "controls": {name: value}})
                selection = "from_control_options"
                limit -= 1
            options.append({"dashboard_id": scope["id"], "filter_name": name, "value": value,
                            "selection": selection, "state_id": state_id})
    return cases


def plan_dashboard(scope, ctx, dashboard, archive_tiles, evidence_sources, requests, remaining, options):
    did = scope["id"]
    dash = dashboard["dashboard_export"] if dashboard else {}
    element_list = dash.get("dashboard_elements")
    need(element_list is None or isinstance(element_list, list), "dashboard_elements_rejected")
    elements = {e["id"]: e for e in element_list or [] if isinstance(e, dict) and C.opaque(e.get("id"))}
    need(len(elements) == len(element_list or []), "dashboard_element_identity_ambiguous")
    declared_ids = [] if element_list is not None else [
        *[g["element_id"] for g in scope.get("definition_gaps", [])],
        *[x for c in scope.get("cases", []) for x in c.get("element_ids", [])]]
    ids = scope.get("element_ids") or list(dict.fromkeys([*elements, *archive_tiles, *declared_ids]))
    defs = filter_defaults(dash)
    if element_list is not None:
        need(all(g["element_id"] in elements for g in scope.get("definition_gaps", [])), "definition_gap_tile_not_in_inventory")
    deps = {(d["kind"], d["id"]): d["payload"] for d in dashboard["dependencies"]} if dashboard else {}
    cases = control_cases(scope, defs, remaining // max(1, len(ids)), options)
    need((len(ids) or 1) * len(cases) <= remaining, "plan_row_budget_exceeded")
    rows = []
    metadata_reasons = {"source_metadata_required"}
    def add_request(state, bindings):
        r = request_for(ctx, did, state, bindings)
        name = r["capture_id"] + ".json"
        requests[name] = r
        return name
    for case in cases:
        values = {name: f["default_value"] for name, f in (defs or {}).items()
                  if isinstance(f.get("default_value"), str)}
        values.update(case.get("controls", {}))
        state = requested_state(ctx, case["state_id"], values, case.get("parameters", {}))
        ready = []
        wanted = case.get("element_ids") or ids
        need(set(wanted) <= set(ids) or element_list is None, "case_element_not_in_inventory")
        for eid in ids or [None]:
            arch = archive_tiles.get(eid)
            row = {"dashboard_id": did, "element_id": eid, "state_id": case["state_id"], "requested_state": state,
                   "source_query_id": None, "source_query_sha256": None, "filter_overrides": {},
                   "archive_sql": (arch or {}).get("sql"), "evidence": None, "request_file": None,
                   "definition_gaps": [g for g in scope.get("definition_gaps", []) if g["element_id"] == eid and g["state_id"] == case["state_id"]],
                   "status": "unresolved", "reason": "source_metadata_required"}
            rows.append(row)
            if eid is not None and eid not in wanted:
                row.update(status="outside_scope", reason="outside_selected_case_elements")
                continue
            if element_list is None:
                if arch:
                    row.update(source_query_id=arch["query_id"], model=arch["model"], explore=arch["explore"])
                if arch and arch["kind"] == "text":
                    row.update(status="outside_scope", reason="non_query_tile")
                continue
            if eid is None or eid not in elements:
                row["reason"] = "tile_missing_from_retained_dashboard"
                continue
            element = elements[eid]
            if element.get("type") in ("text", "button") and not C.references("dashboard", {"dashboard_elements": [element]}):
                row.update(status="outside_scope", reason="non_query_tile")
                continue
            query, reason = tile_query(element, deps)
            if reason:
                row["reason"] = reason
                if dashboard.get("supplied_metadata") and reason in ("retrieve_saved_query_by_id", "retrieve_saved_look_by_id"):
                    metadata_reasons.add(reason)
                continue
            row.update(source_query_id=query["id"], model=query["model"], explore=query["view"])
            reason = tile_binding(dash, element, defs, query, case, row, ctx)
            if reason:
                row["reason"] = reason
                continue
            binding = {"binding_id": "b-" + F.sha([did, eid, state])[:24], "element_id": eid,
                       "source_query_id": query["id"], "expected_baseline_sha256": row["source_query_sha256"],
                       "context_reference": "reviewed compile state " + case["state_id"], "filter_overrides": row["filter_overrides"]}
            try:
                spec = C.compilation_spec(binding, query)
            except C.CaptureError as exc:
                row["reason"] = str(exc)
                continue
            row.update(binding_id=binding["binding_id"], query_fingerprint=F.sha(spec), reason="compile_selected_state")
            context = effective_context(ctx, state, query)
            row["query_timezone"] = context["query_timezone"]
            select_observation(row, context, ctx["evidence_mode"], arch, *evidence_sources)
            if row["reason"] == "compile_selected_state":
                ready.append((binding, row))
        for offset in range(0, len(ready), 100):
            chunk = ready[offset:offset + 100]
            name = add_request(state, [binding for binding, _ in chunk])
            for _, row in chunk:
                row["request_file"] = name
    if any(row["reason"] in metadata_reasons for row in rows):
        name = add_request(requested_state(ctx, "inventory", {}, {}), [])
        for row in rows:
            if row["reason"] in metadata_reasons:
                row["request_file"] = name
    return rows


def build_plan(intake, *, archive=None, capture_paths=(), archive_receipts=None, checked_captures=None):
    validate_intake(intake)
    ctx, scopes = intake["context"], intake["dashboards"]
    # Validate even when every tile is already covered and no outgoing request is emitted.
    request_for(ctx, scopes[0]["id"], requested_state(ctx, "inventory", {}, {}), [])
    selected = {s["id"]: s.get("element_ids") for s in scopes}
    archived, manifest_hash = archive_inputs(archive, selected, ctx["source_instance"])
    metadata, observations, interrupted = verified_captures(tuple(capture_paths), ctx, selected, checked_captures)
    receipts, receipt_hash = load_receipts(archive_receipts, manifest_hash)
    requests, rows, options = {}, [], []
    evidence_sources = (manifest_hash, receipts, receipt_hash, observations)
    for scope in scopes:
        rows.extend(plan_dashboard(scope, ctx, metadata.get(scope["id"]), archived.get(scope["id"], {}),
                                   evidence_sources, requests, MAX_ROWS - len(rows), options))
    for name, request in list(requests.items()):
        checkpoints = interrupted.get(F.sha(request), [])
        if checkpoints:
            del requests[name]
            reason = "review_blocked_capture" if any(c["status"] == "blocked" for c in checkpoints) else "resume_partial_capture"
            for row in rows:
                if row["request_file"] == name:
                    row.update(reason=reason, request_file=None, retained_checkpoints=checkpoints)
    counts = {s: sum(row["status"] == s for row in rows) for s in ("observed", "unresolved", "outside_scope")}
    pending = [r for r in rows if r["reason"] == "compile_selected_state"]
    operations = {(r["request_file"], r["source_query_id"], r["source_query_sha256"], r["query_fingerprint"],
                   None if C.shareable_compilation_context(effective_context(
                       ctx, r["requested_state"], {"query_timezone": r["query_timezone"]})) else r["binding_id"]) for r in pending}
    report = {"schema_version": REPORT, "source_instance": ctx["source_instance"], "source_revision": ctx["source_revision"],
              "intake_sha256": F.sha(intake), "archive_manifest_sha256": manifest_hash, "coverage": rows,
              "requests": {name: F.sha(req) for name, req in requests.items()},
              "counts": {**counts, "planned_bindings": len(pending), "planned_unique_compiles": len(operations),
                         "planned_duplicate_calls_avoided": len(pending) - len(operations),
                         "reused_observations": counts["observed"]},
              "control_options": options,
              "context_gaps": [k for k in ("source_revision", "timezone", "locale", "expected_user_id", "data_time_policy")
                               if not C.known_context_value(ctx[k])],
              "evidence_kind": "compiled_sql_for_selected_states", "source_lookml": False,
              "effective_access_verified": False, "result_parity_verified": False}
    return {"report": report, "requests": requests}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", required=True)
    parser.add_argument("--directory", required=True)
    parser.add_argument("--archive")
    parser.add_argument("--archive-receipts")
    parser.add_argument("--capture", action="append", default=[])
    args = parser.parse_args(argv)
    intake, _ = read_json(args.request)
    plan = build_plan(intake, archive=args.archive, capture_paths=args.capture, archive_receipts=args.archive_receipts)
    root = F.private_directory(args.directory)
    need(not any(root.iterdir()), "new_private_plan_directory_required")
    for name, payload in plan["requests"].items():
        F.write_once(root, name, F.encoded(payload))
    F.write_once(root, "plan.json", F.encoded(plan["report"]))
    print(json.dumps({"output": str(root / "plan.json"), "counts": plan["report"]["counts"]}))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit(str(exc) if isinstance(exc, C.CaptureError) else "compile_plan_failed")
