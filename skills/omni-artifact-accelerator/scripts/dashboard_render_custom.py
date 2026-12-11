"""Bind custom-chart render observations to the saved visual, typed rows and runtime."""
from datetime import date, datetime
import math
import re

RENDERERS = {"vegalite", "omni-custom-vis"}
DATE_SHAPES = ("iso-day", "utc-midnight-date", "epoch-ms")
DATE_ZONES = ("America/Chicago", "UTC", "Asia/Tokyo")


def require(ok, message):
    if not ok:
        raise ValueError("dashboard_render.custom_chart." + message)


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def binding(tile, key, api):
    renderer, _ = api.presentation(tile)
    if renderer not in RENDERERS:
        return None
    return {"tile_key": key, "renderer": renderer,
            "config_sha256": api.digest(tile["visConfig"]), "query_sha256": api.digest(tile.get("query"))}


def fixture_rows(fixture, chart):
    """Independent query rows and display labels; positions are measured against the chart's own axis."""
    require(fixture.get("schema_version") == "chart-probe.v1" and
            fixture.get("query_sha256") == chart["query_sha256"], "wrong_query_fixture")
    require(isinstance(fixture.get("runtime_profile_sha256"),str) and
            re.fullmatch("[0-9a-f]{64}",fixture["runtime_profile_sha256"]), "pinned_runtime_profile_required")
    types, fields = fixture.get("field_types"), fixture.get("probe", {})
    axis, value = fields.get("axis_field"), fields.get("value_field")
    rows, labels = fixture.get("rows"), fixture.get("expected_labels")
    require(isinstance(types, dict) and axis in types and value in types and
            all(kind in ("DATE", "TIMESTAMP", "number", "string", "boolean") for kind in types.values())
            and isinstance(rows, list) and 0 < len(rows) <= 10000
            and isinstance(labels, list) and len(labels) == len(rows), "invalid_typed_fixture")
    require(isinstance(fixture.get("field_metadata_ref"), str) and fixture["field_metadata_ref"].strip(),
            "field_type_provenance_required")
    if "TIMESTAMP" in types.values():
        require(isinstance(fixture.get("timestamp_zone"), str) and fixture["timestamp_zone"].strip(),
                "timestamp_display_zone_required")
    for row, label in zip(rows, labels):
        require(isinstance(row, dict) and set(types) <= row.keys() and number(row[value])
                and isinstance(label, dict) and set(label) == {"axis", "value"}
                and all(isinstance(x, str) and x for x in label.values()), "invalid_probe_row")
        for field, kind in types.items():
            item = row[field]
            if item is None:
                continue
            if kind == "DATE":
                require(isinstance(item, str) and len(item) == 10 and date.fromisoformat(item).isoformat() == item,
                        "invalid_calendar_day")
            elif kind == "TIMESTAMP":
                require(isinstance(item, str) and datetime.fromisoformat(item.replace("Z", "+00:00")).tzinfo is not None,
                        "timestamp_offset_required")
    indices = [i for i, row in enumerate(rows) if row[axis] is not None]
    require(indices, "no_comparable_marks")
    peak = max(indices, key=lambda i: rows[i][value])
    return sorted({indices[0], indices[-1], peak})


def typed_fixture(evidence, pin, chart):
    fixture = evidence.document(pin)
    metadata = evidence.document(fixture["field_metadata"])
    require(metadata.get("schema_version") == "chart-field-metadata.v1" and
            metadata.get("query_sha256") == chart["query_sha256"] and
            metadata.get("fields") == fixture.get("field_types") and
            isinstance(metadata.get("model_ref"), str) and metadata["model_ref"].strip(),
            "field_types_differ_from_model_evidence")
    return fixture


def requests(fixture, chart, fixture_digest):
    positions = fixture_rows(fixture, chart)
    dates = "DATE" in fixture["field_types"].values()
    shapes = DATE_SHAPES if dates else ("typed",)
    zones = DATE_ZONES if dates else (fixture.get("timestamp_zone", "UTC"),)
    # The renderer version/closure comes from the qualified host, never from chart code.
    return [{**chart, "operation":"offline_custom_chart_render", "runtime_profile_sha256":fixture["runtime_profile_sha256"],
             "fixture_sha256": fixture_digest, "input_shape": shape, "zone": zone,
             "sample_indices": positions} for zone in zones for shape in shapes]


def samples_ok(record, fixture, indices):
    marks = record.get("marks")
    if not isinstance(marks, list) or len(marks) != len(indices):
        return False
    seen = set()
    for mark in marks:
        if not isinstance(mark, dict):
            return False
        i = mark.get("row_index")
        if type(i) is not int or i not in indices or i in seen:
            return False
        seen.add(i)
        if mark.get("tooltip") != fixture["expected_labels"][i]:
            return False
        x, expected = mark.get("coordinate"), mark.get("axis_coordinate")
        if not (number(x) and number(expected) and abs(x - expected) <= 0.5):
            return False
    return seen == set(indices)


def checked(evidence, spec, scope, presentations, selected, api, blockers, *, preserved_external=frozenset()):
    inputs = spec.get("custom_chart_checks", {})
    require(isinstance(inputs, dict), "invalid_render_evidence")
    charts = {}
    for key in selected:
        tile = presentations.get(key, {})
        if not isinstance(tile.get("visConfig"), dict):
            continue
        chart = binding(tile, key, api)
        if chart:
            charts[key] = chart
    require(set(inputs) <= set(charts), "foreign_tile_evidence")
    results = []
    for key, chart in sorted(charts.items()):
        supplied = inputs.get(key, {})
        require(isinstance(supplied, dict), "invalid_tile_evidence")
        row = {**chart, "offline": "unobserved", "post_publish_hover": "unobserved"
               if scope["phase"] == "published" else "after_publication"}
        if "fixture" in supplied:
            fixture = typed_fixture(evidence, supplied["fixture"], chart)
            cases = requests(fixture, chart, supplied["fixture"]["sha256"])
            expected = {(r["input_shape"], r["zone"]): r for r in cases}
            seen = set()
            for pin in supplied.get("offline", []):
                rec = evidence.document(pin)
                case = rec.get("request", {})
                pair = (case.get("input_shape"), case.get("zone"))
                require(pair in expected and case == expected[pair] and pair not in seen,
                        "duplicate_stale_or_foreign_render")
                seen.add(pair)
                engine = rec.get("runtime", {})
                appropriate = "vega-scenegraph" if chart["renderer"] == "vegalite" else "isolated-dom"
                if (rec.get("schema_version") != "chart-render-observation.v1" or
                        not isinstance(engine, dict) or engine.get("engine") != appropriate or
                        not isinstance(engine.get("version"), str) or not engine["version"].strip() or
                        engine.get("profile_sha256") != fixture["runtime_profile_sha256"] or
                        rec.get("drawn_renderer") != chart["renderer"] or rec.get("fallback") is not False or
                        rec.get("observed_zone") != case["zone"] or
                        not samples_ok(rec, fixture, case["sample_indices"])):
                    row["offline"] = "failed"
            if row["offline"] != "failed" and seen == set(expected):
                row["offline"] = "verified"
        if scope["phase"] == "published" and "hover" in supplied:
            rec = evidence.document(supplied["hover"])
            source = evidence.document(rec["known_row"])
            identity = {**chart, **scope, "readback_sha256": spec["readback"]["sha256"]}
            require(all(rec.get(k) == v for k,v in identity.items()) and
                    all(source.get(k) == v for k,v in identity.items()), "hover_revision_mismatch")
            require(source.get("schema_version") == "chart-hover-query-row.v1" and
                    isinstance(source.get("row"), dict) and source["row"] and
                    isinstance(source.get("expected_tooltip"), dict) and
                    set(source["expected_tooltip"]) == {"axis","value"} and
                    all(isinstance(x,str) and x for x in source["expected_tooltip"].values()),
                    "hover_known_row_required")
            saved = evidence.json(source["query_result_evidence"])
            require(isinstance(saved,list) and any(isinstance(r,dict) and
                    api.digest(r) == api.digest(source["row"]) for r in saved), "known_row_absent_from_saved_result")
            evidence.read(rec["observation_evidence"])
            row["post_publish_hover"] = ("verified" if rec.get("schema_version") == "chart-hover.v1"
                and rec.get("method") == "native_point_hover" and rec.get("drawn_renderer") == chart["renderer"]
                and rec.get("fallback") is False and rec.get("tooltip") == source["expected_tooltip"]
                and isinstance(source.get("zone"), str) and source["zone"] and rec.get("zone") == source["zone"]
                else "failed")
        if key in preserved_external and row["offline"] == "unobserved":
            row["offline"] = "preserved_external_static_only"
        if row["offline"] not in ("verified","preserved_external_static_only"):
            blockers.append("custom_chart_render_" + row["offline"] + ":" + key)
        if row["post_publish_hover"] == "failed":
            blockers.append("custom_chart_hover_mismatch:" + key)
        results.append(row)
    return results
