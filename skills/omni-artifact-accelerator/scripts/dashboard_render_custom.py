"""Bind custom-chart render observations to the saved visual, typed rows and runtime."""
from datetime import date, datetime, timedelta, timezone
import sys
import json
import math
import re
import secrets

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


def typed_fixture(evidence, pin, chart, *, looker_query=None):
    fixture = evidence.document(pin)
    metadata = evidence.document(fixture["field_metadata"])
    require(metadata.get("schema_version") == "chart-field-metadata.v1" and
            metadata.get("query_sha256") == chart["query_sha256"] and
            metadata.get("fields") == fixture.get("field_types") and
            isinstance(metadata.get("model_ref"), str) and metadata["model_ref"].strip(),
            "field_types_differ_from_model_evidence")
    if looker_query is not None:
        types = fixture.get("field_types")
        fields = looker_query.get("fields")
        pivots = looker_query.get("pivots") or []
        require(isinstance(types,dict) and isinstance(fields,list) and fields
                and set(fields) <= types.keys(), "saved_query_field_types_required")
        # Validate long-form input against the saved pivot dimensions, never display headers.
        require(isinstance(pivots,list) and set(pivots) <= types.keys()
                and all(isinstance(r,dict) and set(pivots) <= r.keys() for r in fixture.get("rows",[])),
                "saved_query_long_pivots_required")
        require(all(kind == "DATE" for field,kind in types.items() if field.lower().endswith("[date]")),
                "calendar_projection_type_required")
    return fixture


def requests(fixture, chart, fixture_digest, *, looker=False):
    positions = fixture_rows(fixture, chart)
    dates = "DATE" in fixture["field_types"].values()
    shapes = DATE_SHAPES if dates else ("typed",)
    zones = DATE_ZONES if dates else (fixture.get("timestamp_zone", "UTC"),)
    contract = {}
    if looker:
        if "TIMESTAMP" in fixture["field_types"].values():
            zones_allowed = ("UTC",) if chart["renderer"] == "vegalite" else ("UTC","America/Chicago")
            require(fixture["timestamp_zone"] in zones_allowed, "timestamp_display_zone_required")
        if dates:
            # Only the helper unit tests need all three shapes. The renderer gets its native shape.
            shapes = ("utc-midnight-date",) if chart["renderer"] == "vegalite" else ("iso-day",)
            contract["input_contract"] = "looker-calendar.v1"
    # The renderer version/closure comes from the qualified host, never from chart code.
    return [{**chart, **contract, "operation":"offline_custom_chart_render", "runtime_profile_sha256":fixture["runtime_profile_sha256"],
             "fixture_sha256": fixture_digest, "input_shape": shape, "zone": zone,
             "sample_indices": positions} for zone in zones for shape in shapes]


def external_resource(value, key="", depth=0):
    """Reject resource references before dispatch, including serialized config envelopes.

    This is a preflight, never a substitute for denying network/file access in the host.
    """
    if depth > 64 or key in {"url", "href", "xlink:href", "src", "srcset"}:
        return True
    if isinstance(value, dict):
        # Only the empty datum for a rotated title may accompany the bound probe.
        if (key == "data" and "values" in value and value["values"] != [{}]) or value.get("datasets"):
            return True
        return any(external_resource(child, name.lower(), depth + 1) for name, child in value.items())
    if isinstance(value, list):
        return any(external_resource(child, key, depth + 1) for child in value)
    if not isinstance(value, str):
        return False
    if key == "$schema" and re.fullmatch(r"https://vega\.github\.io/schema/vega(?:-lite)?/v[\d.]+\.json", value):
        return False  # Inert Vega schema identifier, never resolve it.
    if value.lstrip().startswith(("{", "[")):
        try:
            return external_resource(json.loads(value), key, depth + 1)
        except RecursionError:
            return True
        except ValueError:
            pass  # Non-JSON expression or module text.
    if key in {"mark", "type"} and value.lower() == "image":
        return True
    if key in {"module", "moduletext", "modulecode", "code"}:
        value = re.sub(r"""http://www\.w3\.org/2000/svg(?=["'])""", "", value)
        if re.search(r"\b(?:import|require|fetch|XMLHttpRequest|WebSocket|EventSource|sendBeacon|importScripts)\b", value):
            return True
    return bool(re.search(r"\b(?:https?|wss?|ftp|file|blob|javascript):|^\s*//\S|\burl\s*\((?!#)", value, re.I))


def diagnostic_input(fixture):
    """Minimize the worker input. The host must independently verify synthetic provenance."""
    if (fixture.get("data_origin") != "synthetic" or "query_result_evidence" in fixture or
            any(row.keys() != fixture["field_types"].keys() for row in fixture["rows"])):
        return None
    return {k: fixture[k] for k in ("data_origin", "rows", "field_types", "probe")}


def exact_runtime_version(value):
    """Support three-part releases and four-part browser builds only."""
    return isinstance(value, str) and re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,10}){2,3}", value) is not None


def pinned_runtime(profile, request, digest):
    """Check exact pin shape and binding. Only the host can verify bytes and approval."""
    if type(profile) is not dict or not 1 <= len(profile) <= 512:
        return False
    required = {"vega", "vega-lite"} if request["renderer"] == "vegalite" else {"browser"}
    if not required <= profile.keys():
        return False
    for name, pin in profile.items():
        if (not isinstance(name, str) or not re.fullmatch(r"(?:@[\w.-]+/)?[\w.-]{1,128}", name, re.ASCII)
                or type(pin) is not dict or set(pin) != {"version", "sha256"}
                or not exact_runtime_version(pin["version"])
                or not isinstance(pin["sha256"], str) or not re.fullmatch("[0-9a-f]{64}", pin["sha256"])):
            return False
    return digest(profile) == request["runtime_profile_sha256"]


def offline_worker(host, request, payload, digest):
    """The external host issues a one-use render capability for this exact job or declines."""
    acquire = getattr(host, "acquire_offline_chart", None)
    if not callable(acquire):
        return None
    scope = {"request": request, "payload_sha256": digest(payload), "nonce": secrets.token_hex(16),
             "isolation": "local-credential-free", "network": "denied", "data_origin": "synthetic"}
    binding = digest(scope)
    worker = acquire(scope)
    profile = getattr(worker, "runtime_profile", None)
    if (not callable(worker) or getattr(worker, "binding_sha256", None) != binding or digest(scope) != binding
            or not pinned_runtime(profile, request, digest)):
        return None
    # Snapshot the expected runtime before the callback can change its profile.
    vega = request["renderer"] == "vegalite"
    names = ("vega", "vega-lite") if vega else ("browser",)
    return worker, {"engine": "vega-scenegraph" if vega else "isolated-dom",
                    "version": "/".join(profile[name]["version"] for name in names),
                    "profile_sha256": request["runtime_profile_sha256"]}


def _central_windows(instant):
    """Use the OS dynamic Central time rules, independent of the desktop's zone."""
    import ctypes as C
    system_time = C.c_ushort * 8

    class Rule(C.Structure):
        _fields_ = [('bias', C.c_int32), ('standard', C.c_wchar * 32), ('standard_date', system_time),
                    ('standard_bias', C.c_int32), ('summer', C.c_wchar * 32), ('summer_date', system_time),
                    ('summer_bias', C.c_int32), ('key', C.c_wchar * 128), ('disabled', C.c_ubyte)]

    kernel = C.WinDLL('kernel32', use_last_error=True)
    enum = kernel.EnumDynamicTimeZoneInformation
    enum.argtypes, enum.restype = [C.c_uint32, C.POINTER(Rule)], C.c_uint32
    convert = kernel.SystemTimeToTzSpecificLocalTimeEx
    convert.argtypes, convert.restype = [C.POINTER(Rule), C.POINTER(system_time), C.POINTER(system_time)], C.c_int
    utc = instant.astimezone(timezone.utc).replace(tzinfo=None, microsecond=0)
    source = system_time(utc.year, utc.month, 0, utc.day, utc.hour, utc.minute, utc.second, 0)
    rule, target = Rule(), system_time()
    for index in range(1024):
        if enum(index, C.byref(rule)) != 0:
            return None
        if rule.key != 'Central Standard Time':
            continue
        if rule.disabled or not convert(C.byref(rule), C.byref(source), C.byref(target)):
            return None
        local = datetime(target[0], target[1], target[3], target[4], target[5], target[6])
        offset = local - utc
        name = {timedelta(hours=-5): 'CDT', timedelta(hours=-6): 'CST'}.get(offset)
        return instant.astimezone(timezone(offset, name)) if name else None
    return None


def _central(instant):
    try:
        if sys.platform == 'win32':
            return _central_windows(instant)
        from zoneinfo import ZoneInfo
        return instant.astimezone(ZoneInfo('America/Chicago'))
    except (ImportError, KeyError, AttributeError, OSError, ValueError, OverflowError):
        return None


def runtime_gap(fixture):
    if 'TIMESTAMP' not in fixture['field_types'].values():
        return None
    zone = fixture.get('timestamp_zone')
    if zone == 'UTC':
        return None
    if zone != 'America/Chicago':
        return 'unsupported_timestamp_zone'
    # A fixed offset or missing time-zone database cannot certify both seasons.
    for month, offset in ((1, -6), (7, -5)):
        local = _central(datetime(2024, month, 15, 12, tzinfo=timezone.utc))
        if local is None or local.utcoffset() != timedelta(hours=offset):
            return 'timestamp_zone_unavailable'
    return None


def _axis_label(raw, fixture, tick=False):
    """Recompute the label from the actual row. Never parse a reported label as the expected date."""
    probe = fixture["probe"]
    kind = fixture["field_types"][probe["axis_field"]]
    if kind not in ("DATE","TIMESTAMP"):
        return str(raw)
    if not isinstance(raw,str):
        return None
    if kind == "TIMESTAMP":
        instant = datetime.fromisoformat(raw.replace("Z","+00:00"))
        if instant.utcoffset() is None:
            return None
        zone = fixture["timestamp_zone"]
        if zone == "UTC":
            d = instant.astimezone(timezone.utc)
        else:
            d = _central(instant) if zone == "America/Chicago" else None
            if d is None:
                return None
        # The custom JS helper uses en-US, the Vega UTC expression uses ISO order.
        if probe.get("timestamp_format") == "en-US":
            return d.strftime("%m/%d/%Y, %H:%M:%S %Z")
        return d.strftime("%Y-%m-%d %H:%M:%S %Z")
    d = date.fromisoformat(raw)
    if raw != d.isoformat():
        return None
    fmt = probe.get("axis_format","%-m/%-d/%Y")
    if tick:
        fmt = probe.get("tick_format",fmt)
    if not isinstance(fmt,str) or not re.fullmatch(r"(?:%(?:-?[md]|[YyebB])|[ /.,-]){1,32}",fmt):
        return None
    # Do not depend on the operating system's locale or supported strftime directives.
    month = ("January February March April May June July August September October November December"
             .split()[d.month-1])
    tokens = {"Y":f"{d.year:04}","y":f"{d.year%100:02}","m":f"{d.month:02}","d":f"{d.day:02}",
              "-m":str(d.month),"-d":str(d.day),"e":f"{d.day:2}","B":month,"b":month[:3]}
    return re.sub(r"%(-?\w)",lambda m:tokens[m[1]],fmt)


def _tooltip(row, fixture):
    probe = fixture["probe"]
    raw = row[probe["value_field"]]
    fmt = probe.get("value_format",",")
    if not number(raw) or not isinstance(fmt,str) or not re.fullmatch(r",?(?:\.[0-9]{1,2}[f%])?",fmt):
        return None
    value = format(raw,fmt)
    prefix, suffix = probe.get("value_prefix",""), probe.get("value_suffix","")
    axis = _axis_label(row[probe["axis_field"]],fixture)
    if not axis or not isinstance(prefix,str) or not isinstance(suffix,str):
        return None
    return {"axis":axis, "value":prefix+value+suffix}


def _saved_rows(evidence, spec, chart, scope, fixture):
    pin = fixture.get("query_result_evidence")
    if not pin or not spec.get("saved_audit"):
        return False
    audit = evidence.document(spec["saved_audit"])
    rows = evidence.json(pin)
    matches = [r for r in audit.get("queries",[]) if r.get("key")==chart["tile_key"]]
    return (all(audit.get(k)==v for k,v in scope.items()) and
            audit.get("schema_version")=="dashboard-saved-audit.v1" and
            audit.get("readback_sha256")==spec["readback"]["sha256"] and
            len(matches)==1 and matches[0].get("status")=="succeeded" and
            matches[0].get("query_sha256")==chart["query_sha256"] and
            matches[0].get("result_sha256")==pin["sha256"] and
            json.dumps(rows,sort_keys=True)==json.dumps(fixture["rows"],sort_keys=True))


def _captured_hover(evidence, rec, source, identity, fixture, rows_verified):
    if not rows_verified or source["query_result_evidence"] != fixture["query_result_evidence"]:
        return False
    try:
        capture = evidence.document(rec["observation_evidence"])
        expected = _tooltip(source["row"],fixture)
    except (ValueError,TypeError,KeyError,OverflowError):
        return False
    return (capture.get("schema_version") == "looker-chart-hover-observation.v1" and
            all(capture.get(k)==v for k,v in identity.items()) and
            capture.get("zone")==rec.get("zone") and capture.get("method")=="native_point_hover" and
            capture.get("tooltip")==rec.get("tooltip")==expected)


def samples_ok(record, fixture, indices, *, looker=False):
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
        if looker:
            raw = fixture["rows"][i]
            if mark.get("tooltip") != _tooltip(raw,fixture):
                return False
            axis = fixture["probe"]["axis_field"]
            if fixture["field_types"][axis] == "DATE" and record["drawn_renderer"]=="omni-custom-vis":
                if not mark.get("tick") or mark["tick"] != _axis_label(raw[axis],fixture,tick=True):
                    return False
        x, expected = mark.get("coordinate"), mark.get("axis_coordinate")
        if not (number(x) and number(expected) and abs(x - expected) <= 0.5):
            return False
    if looker and record["drawn_renderer"]=="vegalite" and fixture["field_types"][fixture["probe"]["axis_field"]]=="DATE":
        ticks = record.get("ticks")
        if not isinstance(ticks,list) or not ticks or not all(
                isinstance(t,dict) and t.get("label") and t["label"]==_axis_label(t.get("day"),fixture,tick=True)
                for t in ticks):
            return False
    return seen == set(indices)


def looker_fidelity(evidence, spec):
    return bool(spec.get("fidelity") and evidence.document(spec["fidelity"]).get("schema_version")
                in ("looker-dashboard-fidelity.v1","looker-dashboard-fidelity.v2"))


def checked(evidence, spec, scope, presentations, selected, api, blockers, *, preserved_external=frozenset()):
    looker = looker_fidelity(evidence, spec)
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
        fixture, rows_verified = None, False
        if "fixture" in supplied:
            fixture = typed_fixture(evidence, supplied["fixture"], chart,
                                    looker_query=presentations[key].get("query",{}) if looker else None)
            cases = requests(fixture, chart, supplied["fixture"]["sha256"], looker=looker)
            gap = runtime_gap(fixture) if looker else None
            if gap:
                blockers.append("custom_chart_" + gap + ":" + key)
                row["offline"] = "unverified"
            if looker:
                rows_verified = _saved_rows(evidence,spec,chart,scope,fixture)
                if not rows_verified and supplied.get("offline"):
                    blockers.append("custom_chart_saved_rows_unverified:" + key)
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
                        not samples_ok(rec, fixture, case["sample_indices"],looker=looker)):
                    row["offline"] = "failed"
            if not gap and row["offline"] != "failed" and seen == set(expected):
                row["offline"] = "verified" if not looker or rows_verified else "unverified"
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
                and (not looker or _captured_hover(evidence,rec,source,identity,fixture,rows_verified))
                and isinstance(source.get("zone"), str) and source["zone"] and rec.get("zone") == source["zone"]
                else "failed")
        if key in preserved_external and row["offline"] == "unobserved":
            row["offline"] = "preserved_external_static_only"
        if row["offline"] not in ("verified","preserved_external_static_only"):
            blockers.append("custom_chart_render_" + row["offline"] + ":" + key)
        if row["post_publish_hover"] == "failed":
            blockers.append("custom_chart_hover_mismatch:" + key)
        if looker and key not in preserved_external and row["post_publish_hover"] == "unobserved":
            blockers.append("custom_chart_hover_unobserved:" + key)
        results.append(row)
    return results
