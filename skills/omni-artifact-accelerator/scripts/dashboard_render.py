"""Review private, pinned dashboard renders and reconcile the exact saved query inventory.

These are checks on supplied observations. They never authenticate an operator,
write a native document, or turn an export or image-similarity score into sign-off.
"""
import base64
import copy
import hashlib
import html
import importlib.util
import json
from pathlib import Path, PurePosixPath
import re
import struct
import zlib
from urllib.parse import urlsplit


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HERE = Path(__file__).resolve().parent
P = _load("dashboard_render_project", HERE / "analyst_project.py")
IMAGE = _load("dashboard_render_structure", HERE / "experience_contract.py")
LOOKER = _load("dashboard_render_looker", HERE.parents[1] / "omni-artifact-translator/scripts/looker_parity.py")
CUSTOM = _load("dashboard_render_custom", HERE / "dashboard_render_custom.py")
VISUAL = _load("dashboard_render_native", HERE.parents[1] / "omni-bi-engineer/scripts/dashboard_visual_native.py")


def chart_api():
    return _load("dashboard_render_inventory", HERE / "custom_chart_inventory.py")


def qualify_looker_runtime(project, operator):
    """Independent synthetic AU-2 runtime gate. A tenant observation cannot satisfy this check."""
    runtime = _load("looker_chart_runtime", HERE / "looker_chart_runtime.py")
    return runtime.qualify(project, operator, chart_api(), CUSTOM)


WIDTHS = (1280, 1440)
CONTEXT = {"width", "page", "filters", "time_window", "timezone", "persona", "theme", "data_cutoff"}
CHECKS = {"content", "clipping", "scroll", "images", "chart_error"}
# Runtime actions cannot be inferred from static exports.
ACTIONS = {
    "CH-9": ("hide_series", "restore_series"),
    "FL-1": ("select_parent", "change_parent", "clear_parent"),
    "FL-2": ("initial", "select_value", "clear_value"),
    "LY-2": ("allowed_rows", "restricted_rows"),
}
LIMIT_EXAMPLES = {
    "CH-2": "Y-axis title placement",
    "CH-13": "Pie geometry and legend percentages",
    "FM-1": "Currency in a Vega-Lite label expression",
    "TB-6": "Population included in a displayed total",
}


def need(condition, reason):
    if not condition:
        raise ValueError("dashboard_render." + reason)


def digest(value):
    return hashlib.sha256(P.canonical(value)).hexdigest()


def text(value):
    return isinstance(value, str) and 0 < len(value.strip()) <= 2048


def sha(value):
    return isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value) is not None


class Evidence:
    def __init__(self, root):
        self.root = Path(root).absolute()
        self.pins = {}

    def read(self, pin):
        need(isinstance(pin, dict) and isinstance(pin.get("path"), str) and sha(pin.get("sha256")), "pin_required")
        need(not any(c in pin["path"] for c in (":", "\\", "\x00")), "private_relative_path_required")
        path = P.relative_file(self.root, pin["path"])
        raw = P.read_bytes(path)
        observed = {"path": pin["path"], "sha256": P.digest(raw), "bytes": len(raw)}
        need(observed["sha256"] == pin["sha256"] and pin.get("bytes", len(raw)) == len(raw), "evidence_changed")
        previous = self.pins.setdefault(pin["path"], observed)
        need(previous == observed, "evidence_changed")
        return raw

    def json(self, pin):
        def invalid(_):
            raise ValueError("dashboard_render.nonfinite_json")
        return json.loads(self.read(pin), object_pairs_hook=P.reject_duplicate, parse_constant=invalid)

    def document(self, pin):
        data = self.json(pin)
        need(isinstance(data, dict), "document_required")
        return data


def _scope(spec):
    target = spec.get("target")
    need(isinstance(target, dict) and all(text(target.get(k)) for k in
         ("origin", "folder_id", "document_id", "owner_id", "revision")), "exact_target_required")
    origin = urlsplit(target["origin"])
    need(origin.scheme == "https" and origin.hostname and not origin.username and not origin.password
         and not origin.path and not origin.query and not origin.fragment, "exact_origin_required")
    need(sha(spec.get("candidate_sha256")) and spec.get("phase") in ("candidate", "published"),
         "candidate_and_phase_required")
    return {k: spec[k] for k in ("target", "candidate_sha256", "phase")}


def _bound(data, scope):
    need(all(data.get(key) == value for key, value in scope.items()), "stale_or_wrong_target")


def _inventory(evidence, spec, scope):
    readback = evidence.document(spec["readback"])
    _bound(readback, scope)
    presentations = readback.get("state", {}).get("queryPresentations", {}).get("data")
    need(isinstance(presentations, dict), "saved_readback_inventory_required")
    for key, row in presentations.items():
        need(text(key) and isinstance(row, dict) and row.get("type") in ("query", "blank", "linked"), "unknown_saved_presentation")
        if row.get("type") == "query" or "query" in row and row["query"] is not None:
            need(isinstance(row.get("query"), dict) and row["query"], "saved_query_definition_missing")
    return readback["state"], presentations


def saved_query_requests(root, spec):
    """Prepare exact persisted requests for an authorized CLI, MCP or other read host."""
    scope = _scope(spec)
    with P.validation_operation(root):
        _, presentations = _inventory(Evidence(root), spec, scope)
        requests = [{**scope, "operation":"run_saved_query", "key":key,
                     "readback_sha256":spec["readback"]["sha256"], "query":row["query"],
                     "query_sha256":digest(row["query"])}
                    for key,row in presentations.items() if row.get("query") is not None]
        linked = [key for key,row in presentations.items() if row["type"]=="linked" and row.get("query") is None]
        return {**scope, "schema_version":"dashboard-saved-query-requests.v1",
                "readback":spec["readback"], "requests":requests, "unresolved_linked_keys":linked,
                "executed":False}


def audit_saved_queries(root, spec, host):
    """Read port contract: authorize(request) then run_saved_query(request), returning actual response metadata."""
    scope = _scope(spec)
    requests = saved_query_requests(root,spec)["requests"]
    rows = []
    for request in requests:
        key = request["key"]
        query_hash = request["query_sha256"]
        status, result_hash = "denied", None
        if host.authorize(copy.deepcopy(request)) is True:
            try:
                response = host.run_saved_query(copy.deepcopy(request))
            except OSError:
                # Keep independent saved queries auditable when a connection fails mid-run.
                response = None
            if isinstance(response, dict) and response.get("status") == "succeeded":
                _bound(response, scope)
                need(response.get("key") == key and response.get("query_sha256") == query_hash and
                     sha(response.get("result_sha256")), "saved_query_response_mismatch")
                status, result_hash = "succeeded", response["result_sha256"]
            else:
                status = "error"
        rows.append({"key": key, "query_sha256": query_hash, "result_sha256": result_hash, "status": status})
    return {**scope, "schema_version": "dashboard-saved-audit.v1",
            "readback_sha256": spec["readback"]["sha256"], "queries": rows}


def _audit(evidence, spec, scope, presentations, blockers):
    blockers.extend("linked_query_definition_unverified:" + key for key,row in presentations.items()
                    if row["type"] == "linked" and row.get("query") is None)
    expected = {key: digest(row["query"]) for key, row in presentations.items() if row.get("query") is not None}
    if not spec.get("saved_audit"):
        if expected:
            blockers.append("saved_query_audit_missing")
        return []
    audit = evidence.document(spec["saved_audit"])
    _bound(audit, scope)
    need(audit.get("schema_version") == "dashboard-saved-audit.v1" and
         audit.get("readback_sha256") == spec["readback"]["sha256"], "saved_audit_readback_mismatch")
    rows = audit.get("queries")
    need(isinstance(rows, list) and all(isinstance(r, dict) and text(r.get("key")) for r in rows),
         "saved_audit_rows_required")
    indexed = {row["key"]: row for row in rows}
    need(len(indexed) == len(rows) and not indexed.keys() - expected.keys(), "saved_audit_foreign_or_duplicate_query")
    result = []
    for key, expected_hash in expected.items():
        row = indexed.get(key, {})
        ok = (row.get("query_sha256") == expected_hash and row.get("status") == "succeeded"
              and sha(row.get("result_sha256")))
        if not ok:
            blockers.append("saved_query_unverified:" + key)
        result.append({"key": key, "query_sha256": expected_hash, "status": "verified" if ok else "held"})
    return result


class Png:
    """Decode bounded non-interlaced PNG scanlines to measure uniform tile regions.

    Pixel comparisons deliberately operate on flatness only. Human findings supply
    the interpretation of axes, text, image identity and intended blank states.
    """
    def __init__(self, raw):
        IMAGE._raster(raw, ".png")
        self.width, self.height, depth, color, compression, filtering, interlace = struct.unpack(">IIBBBBB", raw[16:29])
        channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
        depths = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
        need(depth in depths.get(color, ()) and (compression, filtering, interlace) == (0, 0, 0), "png_encoding_unsupported")
        self.bits = channels[color] * depth
        stride = (self.width * self.bits + 7) // 8
        size = self.height * (stride + 1)
        need(size <= 64 * 1024 * 1024 and self.width * self.height <= 16000000, "png_decoded_size_limit")
        pos, compressed, palette, transparency = 8, bytearray(), None, b""
        while pos < len(raw):
            length, kind = struct.unpack(">I4s", raw[pos:pos+8])
            if kind == b"IDAT":
                compressed.extend(raw[pos+8:pos+8+length])
            elif kind == b"PLTE":
                palette = raw[pos+8:pos+8+length]
            elif kind == b"tRNS":
                transparency = raw[pos+8:pos+8+length]
            elif pos > 8 and kind[0] & 32 == 0:
                need(kind == b"IEND", "png_critical_chunk_unsupported")
            pos += length + 12
        need(color != 3 or palette and len(palette) <= 768 and len(palette) % 3 == 0, "invalid_png_palette")
        self.palette = None
        if color == 3:
            need(len(transparency) <= len(palette)//3, "invalid_png_transparency")
            self.palette = [None if alpha == 0 else (palette[i*3:i*3+3],alpha) for i,alpha in
                            enumerate(transparency.ljust(len(palette)//3, b"\xff"))]
        inflater = zlib.decompressobj()
        try:
            scan = inflater.decompress(compressed, size + 1)
        except zlib.error as exc:
            raise ValueError("dashboard_render.invalid_png_compression") from exc
        need(len(scan) == size and inflater.eof and not inflater.unused_data and not inflater.unconsumed_tail,
             "invalid_png_scanlines")
        self.stride = stride
        self.pixels = bytearray(stride * self.height)
        bpp = max(1, (self.bits + 7) // 8)
        previous = bytearray(stride)
        for y in range(self.height):
            offset = y * (stride + 1)
            method = scan[offset]
            need(method <= 4, "invalid_png_filter")
            row = bytearray(scan[offset+1:offset+1+stride])
            if method == 2:
                row = bytearray((a+b)&255 for a,b in zip(row, previous))
            elif method:
                for x in range(stride):
                    left = row[x-bpp] if x >= bpp else 0
                    up = previous[x]
                    if method == 1:
                        predictor = left
                    elif method == 3:
                        predictor = (left + up) // 2
                    else:
                        upper_left = previous[x-bpp] if x >= bpp else 0
                        p = left + up - upper_left
                        dl, du, dc = abs(p-left), abs(p-up), abs(p-upper_left)
                        predictor = left if dl <= du and dl <= dc else up if du <= dc else upper_left
                    row[x] = (row[x] + predictor) & 255
            previous = row
            if color in (4, 6):
                sample_bytes = depth//8
                alpha_offset = bpp - sample_bytes
                if 0 in row[alpha_offset::bpp]:
                    # Invisible RGB can vary in a fully transparent export. Keep original
                    # scanlines for unfiltering but normalize transparent colors for the check.
                    row = row.copy()
                    clear = bytes(bpp)
                    for x in range(0, stride, bpp):
                        if not any(row[x+alpha_offset:x+bpp]):
                            row[x:x+bpp] = clear
            self.pixels[y*stride:(y+1)*stride] = row

    def uniform(self, rect):
        need(isinstance(rect, list) and len(rect) == 4 and all(type(v) is int for v in rect), "crop_required")
        x,y,w,h = rect
        need(x >= 0 and y >= 0 and w > 0 and h > 0 and x+w <= self.width and y+h <= self.height,
             "crop_outside_image")
        if self.bits < 8 or self.palette is not None:
            def sample(col, row):
                pos = col * self.bits
                index = self.pixels[row * self.stride + pos//8] >> (8 - self.bits - pos%8) & ((1 << self.bits)-1)
                if self.palette is None:
                    return index
                need(index < len(self.palette), "invalid_png_palette_index")
                return self.palette[index]
            first = sample(x, y)
            return all(sample(col,row) == first for row in range(y, y+h) for col in range(x,x+w))
        bpp = self.bits//8
        start = y*self.stride + x*bpp
        line = self.pixels[start:start+bpp] * w
        return all(self.pixels[row*self.stride+x*bpp:row*self.stride+(x+w)*bpp] == line for row in range(y, y+h))


def _coordinates(row):
    keys = ("element_id", "layout_id", "placement_id")
    need(isinstance(row, dict) and all(row.get(k) is None or text(row.get(k)) for k in keys)
         and text(row.get("element_id")) and text(row.get("placement_id")), "placement_identity_required")
    return tuple(row.get(k) for k in keys)


def _container_nodes(containers):
    nodes = {}
    def visit(item):
        if isinstance(item, dict):
            if "instanceKey" in item:
                key = item["instanceKey"]
                need(text(key) and key not in nodes, "duplicate_or_invalid_target_container")
                nodes[key] = item
            for value in item.values():
                visit(value)
        elif isinstance(item, list):
            for child in item:
                visit(child)
    visit(containers)
    return nodes


def _display_nodes(node):
    if node.get("as") in {"chart", "table"}:
        yield node
    for child in node.get("children") or ():
        if not isinstance(child, dict):
            continue
        metadata = child.get("metadata")
        if not isinstance(metadata, dict) or not metadata.get("attachedQueryKey"):
            yield from _display_nodes(child)


def _renderer_review(visual, binding, tile, node, protected, cases=()):
    """Compare the source-derived decision with the actual saved presentation."""
    try:
        decision = VISUAL.renderer_decision(visual, binding)
    except ValueError as exc:
        return {"status": "unresolved", "reason": str(exc), "preserved_external": protected}
    if decision is None and tile is None:
        return {"status": "source_text"}
    if decision and decision.get("region_fallback"):
        return {"status": "unresolved", "reason": "region_map_requires_native_example",
                "expected": decision, "preserved_external": protected}
    actual = (tile or {}).get("visConfig")
    outer = actual if isinstance(actual, dict) else {}
    inner = outer.get("visConfig", outer)
    result = {
        "expected": decision,
        "saved_renderer": inner.get("visType") if isinstance(inner, dict) else None,
        "saved_chart_type": outer.get("chartType"),
    }
    displays = list(_display_nodes(node))
    if tile is not None and (node.get("type") == "inline-text" or
            any(item.get("id") != binding["query_key"] for item in displays)):
        return {**result, "status": "mismatch", "reason": "placement_displays_different_content"}
    table_override = (decision is not None and decision["chart_type"] != "table" and
                      any(item.get("as") == "table" for item in displays))
    component = VISUAL.source_binding_id(visual, binding)
    case = next((row for row in cases if row.get('binding_id')==component), {})
    if decision is not None and tile is not None and not table_override and VISUAL.renderer_matches(decision, tile, binding, case):
        result["status"] = "matched"
        if protected:
            result["preserved_external"] = True
    elif decision is not None and protected:
        if (decision.get('custom_exception') or {}).get('need')=='source_plugin':
            result.update(status='mismatch',preserved_external=True,reason='protected_tile_differs_from_reviewed_source_plugin')
        else:
            result["status"] = "preserved_external"
    else:
        result["status"] = "mismatch"
    return result


def _tiles(fidelity, bindings, capture, readback, scope_ids, blockers, preserved):
    dashboard_id, capture_hash = fidelity.get("dashboard_id"), fidelity.get("capture_sha256")
    need(text(dashboard_id) and sha(capture_hash), "source_identity_required")
    need(bindings.get("schema_version") == "dashboard-native-bindings.v1" and
         bindings.get("dashboard_id") == dashboard_id and bindings.get("capture_sha256") == capture_hash,
         "binding_source_drift")
    source = capture.get("source", {}).get("dashboard_export")
    if isinstance(source, dict) and source.get("kind") == "looker_dashboard_export":
        source = source.get("dashboard")
    need(isinstance(source, dict) and source.get("id") == dashboard_id, "source_dashboard_drift")
    source_ids = {e["id"] for e in source["dashboard_elements"]}
    if scope_ids is None:
        selected = {v["element_id"] for v in capture.get("request", {}).get("views",[]) if v.get("element_id")}
        scope_ids = sorted(selected or source_ids)
    need(isinstance(scope_ids, list) and scope_ids and len(set(scope_ids)) == len(scope_ids) and
         set(scope_ids) <= source_ids, "invalid_source_scope")
    assets = fidelity.get("assets")
    need(isinstance(assets, list) and len(assets) == len(scope_ids) and
         {a["element_id"] for a in assets} == set(scope_ids), "fidelity_asset_scope_mismatch")
    source_placements = {}
    for i, layout in enumerate(source.get("dashboard_layouts", [])):
        layout_id = str(layout.get("id") or f"layout-index-{i}")
        for j, placement in enumerate(layout.get("dashboard_layout_components", [])):
            element = placement.get("dashboard_element_id")
            if element in scope_ids:
                identity = (element, layout_id, str(placement.get("id") or f"component-index-{j}"))
                need(identity not in source_placements, "ambiguous_capture_placement")
                source_placements[identity] = placement
    crosswalk = {_coordinates(b):b for b in bindings["placements"]}
    need(len(crosswalk) == len(bindings["placements"]) and set(crosswalk) == set(source_placements), "binding_placement_scope")
    nodes = _container_nodes(readback.get("containers", []))
    containers_seen = set()
    presentations = readback["queryPresentations"]["data"]
    tiles = {}
    for asset in fidelity["assets"]:
        key = asset["element_id"]
        visual = asset.get("visual_parity", {})
        if visual.get("schema_version") != "looker-visual-presentation.v1":
            blockers.append("visual_fidelity_missing:" + key)
            continue
        if asset.get("gaps") or any(row.get("gaps") for row in asset.get("cases", [])):
            blockers.append("source_fidelity_gap:" + key)
        settings = visual.get("settings")
        requirements = visual.get("requirements")
        need(isinstance(settings, list) and isinstance(requirements, dict) and
             isinstance(visual.get("placements"), list), "visual_fidelity_shape")
        need(all(isinstance(item, dict) and text(item.get("path")) and
                 item.get("disposition") in ("honored","unsupported","approximated","unverified") and
                 type(item.get("effective")) is bool for item in settings), "source_setting_invalid")
        need(len({item["path"] for item in settings}) == len(settings), "duplicate_source_setting")
        if not visual["placements"]:
            blockers.append("source_placement_missing:" + key)
        for placement in visual["placements"]:
            identity = _coordinates(placement)
            need(key == identity[0] and identity not in tiles and identity in crosswalk and
                 placement.get("layout") == source_placements[identity], "duplicate_foreign_or_changed_source_placement")
            binding = crosswalk[identity]
            container_key, native_key = binding["container_key"], binding["query_key"]
            need(container_key in nodes and container_key not in containers_seen, "missing_or_duplicate_target_placement")
            containers_seen.add(container_key)
            node = nodes[container_key]
            if native_key is None:
                need(node.get("type") == "inline-text", "unlinked_text_container_required")
            else:
                need(native_key in presentations and node.get("metadata",{}).get("attachedQueryKey") == native_key,
                     "wrong_target_query_placement")
            if asset.get("cases") and (native_key is None or presentations[native_key].get("query") is None):
                blockers.append("source_data_tile_without_saved_query:" + key)
            renderer = _renderer_review(visual, binding, presentations.get(native_key), node, native_key in preserved,
                                        asset.get('cases',[]))
            if renderer["status"] in {"mismatch", "unresolved"}:
                blockers.append(f"source_renderer_{renderer['status']}:{key}:{container_key}")
            tiles[identity] = {"element_id": key, "layout_id": identity[1], "placement_id": identity[2],
                              "native_key": native_key, "container_key": container_key, "settings": settings, "requirements": requirements,
                              "renderer": renderer,
                              "rebuilt_merge": any(h.get("kind") == "merge_reconciliation"
                                                   for h in asset.get("builder_handoff", []))}
    need(set(tiles) == set(source_placements), "fidelity_placement_scope_mismatch")
    return tiles


def _scope_context(item):
    unknown = {"unknown", "unverified", "not observed"}
    return (isinstance(item, dict) and CONTEXT <= set(item) and
            type(item["width"]) is int and item["width"] in WIDTHS and
            isinstance(item["filters"], dict) and all(text(item[key]) and item[key].lower() not in unknown for key in CONTEXT - {"width","filters"}))


def _source_findings(report, scope, selected):
    need(report.get("schema_version") == "looker-parity-receipt.v1" and
         report.get("dashboard_id") == scope["dashboard_id"] and report.get("capture_sha256") == scope["capture_sha256"],
         "source_parity_identity_mismatch")
    findings = []
    for case in report["cases"]:
        if case.get("element_id") not in selected:
            continue
        cause = str(case.get("cause",""))
        gaps = case.get("gaps", [])
        if case.get("status") == "source_broken":
            kind = "source_broken"
        elif case.get("suggested_end_exclusive") or any("stale" in str(gap) for gap in gaps) or "stale" in cause:
            kind = "stale_source"
        elif any(word in cause or any(word in str(gap) for gap in gaps) for word in ("access","identity","permission","credential","visibility","restricted")):
            detail = " ".join([cause,*(str(gap) for gap in gaps)])
            # Prior target-user findings are context for repro. Current target access is
            # assessed against the candidate; an old target error is not a source defect.
            kind = "previous_target_access" if "target_" in detail and "source_" not in detail else "access_requires_review"
        else:
            continue
        findings.append({"element_id":case["element_id"], "binding_id":case["binding_id"], "kind":kind,
                         "cause":cause, "substitute":case.get("substitute")})
    return {"status":"assessed", "cases":findings, "owner_retirement_review":report.get("retirement_candidate") is True and set(report.get("scope",[])) == selected,
            "retirement_authorized":False}


def _lane(evidence, lane, record, scope, tiles, readback_hash, saved_definitions):
    required = {tile["element_id"] for tile in tiles.values() if tile["native_key"] is not None}
    if not required and record.get("status") == "not_applicable":
        return True
    if record.get("status") != "passed" or not record.get("evidence"):
        return False
    document = evidence.document(record["evidence"])
    merged_pairs = {(t["element_id"],t["native_key"]) for t in tiles.values()
                    if t.get("rebuilt_merge") and t["native_key"] is not None}
    if lane == "data" and merged_pairs:
        parity = document if document.get("schema_version") == "looker-parity-receipt.v1" else (
            evidence.document(record["merged_parity"]) if record.get("merged_parity") else {})
        if not parity:
            return False
        _source_findings(parity,scope,required)
        matches = {(r.get("element_id"),r.get("query_key")) for r in parity.get("merged_results",[])
                   if r.get("status") == "matched" and r.get("route") == "merged_result" and
                   r.get("readback_sha256") == readback_hash and r.get("candidate_sha256") == scope["candidate_sha256"]
                   and r.get("document_target") == scope["target"] and r.get("phase") == scope["phase"] and
                   r.get("query_sha256") == saved_definitions.get(r.get("query_key"))}
        if not merged_pairs <= matches:
            return False
    if lane == "data" and document.get("schema_version") == "looker-parity-receipt.v1":
        _source_findings(document, scope, required)
        cases = [*document.get("cases", []), *document.get("merged_results", [])]
        if (document.get("status") != "matched" or not required <=
                {case["element_id"] for case in cases if case.get("status") == "matched"}):
            return False
        # A query on the model can match even when the saved document points to
        # different fields. Reuse its source proof and require the target comparison.
        if not record.get("candidate_equivalence"):
            return False
        document = evidence.document(record["candidate_equivalence"])
        need(document.get("source_parity_sha256") == record["evidence"]["sha256"], "candidate_source_parity_mismatch")
    _bound(document,scope)
    need(document.get("schema_version") == "dashboard-equivalence.v1" and document.get("lane") == lane,
         "invalid_qualification_evidence")
    cases = document.get("cases")
    need(isinstance(cases,list) and cases, "qualification_cases_required")
    query_pairs = {(tile["element_id"],tile["native_key"]) for tile in tiles.values() if tile["native_key"] is not None}
    verified_queries = set()
    verified = set()
    if lane == "data":
        need(document.get("readback_sha256") == readback_hash, "candidate_equivalence_readback_mismatch")
    for case in cases:
        need(text(case.get("element_id")) and text(case.get("persona")) and text(case.get("case"))
             and "expected" in case and "observed" in case, "qualification_case_incomplete")
        if lane == "data":
            key = case.get("query_key")
            need((case["element_id"],key) in query_pairs and key in saved_definitions and
                 case.get("query_sha256") == saved_definitions[key], "candidate_equivalence_query_mismatch")
            verified_queries.add((case["element_id"],key))
        evidence.read(case["source_evidence"])
        evidence.read(case["target_evidence"])
        if P.canonical(case["expected"]) != P.canonical(case["observed"]):
            return False
        verified.add(case["element_id"])
    return required <= verified and (lane != "data" or verified_queries == query_pairs)


def _qualify(evidence, pin, scope, tiles, blockers, readback_hash, saved_definitions):
    if not pin:
        blockers.append("data_and_access_evidence_missing")
        return {}, []
    qualification = evidence.document(pin)
    _bound(qualification, scope)
    for lane in ("data","access"):
        record = qualification.get(lane, {})
        if not _lane(evidence, lane, record, scope, tiles, readback_hash, saved_definitions):
            blockers.append(lane + "_unverified")
    limits = []
    for row in qualification.get("platform_limits", []):
        need(all(text(row.get(key)) for key in ("rule","effect","version","workaround","owner")) and
             any(row["rule"] in tile["requirements"] and row.get("element_id") == tile["element_id"] for tile in tiles.values()),
             "inapplicable_platform_limit")
        evidence.read(row["evidence"])
        decision = evidence.document(row["decision"])
        _bound(decision,scope)
        need(decision.get("schema_version") == "dashboard-visual-decision.v1" and decision.get("decision") == "accept" and
             all(decision.get(k) == row.get(k) for k in ("rule","path","element_id","owner","effect","version"))
             and decision.get("evidence_sha256") == row["evidence"]["sha256"], "unbound_platform_limit_decision")
        limits.append({**row,"name":LIMIT_EXAMPLES.get(row["rule"],row["rule"])})
    actions = {}
    for row in qualification.get("interactions", []):
        record = evidence.document(row)
        _bound(record, scope)
        key = (record.get("element_id"),record.get("rule"),record.get("action"))
        need(key not in actions and key[2] in ACTIONS.get(key[1], ()) and text(record.get("persona")),
             "unexpected_interaction_record")
        need(record.get("method") in ("native_interaction","native_query") and
             ("expected" in record and "observed" in record), "interaction_observation_required")
        evidence.read(record["evidence"])
        actions[key] = (P.canonical(record["expected"]) == P.canonical(record["observed"]), record["persona"])
    for tile in tiles.values():
        for rule in tile["requirements"].keys() & ACTIONS.keys():
            for action in ACTIONS[rule]:
                if not actions.get((tile["element_id"],rule,action), (False,None))[0]:
                    blockers.append(f"{tile['element_id']}:{rule}:{action}:unverified")
            if rule == "LY-2":
                personas = {actions.get((tile["element_id"],rule,action), (False,None))[1] for action in ACTIONS[rule]}
                if len(personas) < 2 or None in personas:
                    blockers.append(tile["element_id"] + ":LY-2:distinct_restricted_identity_required")
    return qualification, limits


def _check_placement(row, tile, source, target, limits):
    source_blank = source.uniform(row.get("source_rect"))
    target_blank = target.uniform(row.get("target_rect"))
    findings = []
    if not source_blank and target_blank:
        findings.append("new_blank_region")
    checks = row.get("checks")
    if not isinstance(checks, dict) or set(checks) != CHECKS:
        findings.append("incomplete_render_observation")
    else:
        for name in CHECKS:
            allowed = {"matched"}
            if name == "scroll":
                allowed.add("intentional_in_source")
            elif name == "content":
                allowed.add("source_empty_observed")
            if checks[name] not in allowed:
                findings.append(name + "_unverified_or_changed")
        if target_blank and checks["content"] != "source_empty_observed":
            findings.append("blank_without_source_empty_evidence")

    observed = row.get("setting_checks", {})
    active = {s["path"]:s for s in tile["settings"] if s["effective"]}
    need(isinstance(observed, dict) and not observed.keys() - active.keys(), "unknown_setting_observation")
    setting_rows = []
    for path, setting in active.items():
        verified = observed.get(path) == "matched" and setting["disposition"] == "honored"
        if path == "/element/type" and tile["renderer"]["status"] == "source_text":
            verified = observed.get(path) == "matched"
        # The source adapter cannot certify rendering. Match a previously unresolved
        # supported rule only when the reviewer records both interpretations on the pinned crop.
        proof = row.get("setting_evidence", {}).get(path)
        if (observed.get(path) == "matched" and setting["disposition"] in ("unverified","approximated") and
                isinstance(proof, dict) and proof.get("rule") in tile["requirements"] and
                proof["rule"] in setting["rule_ids"] and proof["rule"] != "QA-2" and
                proof.get("method") == "paired_render" and "source_value" in proof and
                P.canonical(proof["source_value"]) == P.canonical(setting["value"]) and
                text(proof.get("source_observation")) and
                proof["source_observation"] == proof.get("target_observation")):
            verified = True
        accepted = (observed.get(path) == "accepted_difference" and any(
            item["element_id"] == tile["element_id"] and item["rule"] in setting["rule_ids"] and
            item.get("path") == path for item in limits))
        if not (verified or accepted):
            findings.append("setting_requires_review:" + path)
        setting_rows.append({"path": path, "disposition": setting["disposition"],
                             "native_observation": "matched" if verified else "accepted_difference" if accepted else "unverified"})
    rule_checks = row.get("rule_checks", {})
    need(isinstance(rule_checks, dict) and not rule_checks.keys() - tile["requirements"].keys(), "unknown_rule_observation")
    for rule, tasks in tile["requirements"].items():
        need(isinstance(tasks, list) and all(text(task) for task in tasks), "invalid_source_verification_tasks")
        seen = rule_checks.get(rule, {})
        if not isinstance(seen, dict) or set(seen) != set(tasks):
            findings.append("rule_checks_missing:" + rule)
        elif any(seen[task] != "matched" for task in tasks):
            if not (all(seen[task] in ("matched","accepted_difference") for task in tasks) and any(
                    item["element_id"] == tile["element_id"] and item["rule"] == rule for item in limits)):
                findings.append("rule_requires_review:" + rule)

    return {"element_id":tile["element_id"], "placement_id":tile["placement_id"], "layout_id":tile["layout_id"],
            "source_rect":row["source_rect"], "target_rect":row["target_rect"],
            "findings":sorted(findings), "settings":setting_rows}


def _compare(evidence, records, scope, tiles, limits, blockers):
    need(isinstance(records, list) and len(records) <= 128, "bounded_contexts_required")
    seen, comparisons = set(), []
    for entry in records:
        if not isinstance(entry, dict) or not all(entry.get(k) for k in ("source","target","observation")):
            blockers.append("source_or_target_render_or_observations_missing")
            continue
        observation = evidence.document(entry["observation"])
        _bound(observation, scope)
        need(observation.get("source_sha256") == entry["source"]["sha256"] and
             observation.get("target_sha256") == entry["target"]["sha256"], "observed_other_render")
        source_ctx, target_ctx = observation.get("source_context"), observation.get("target_context")
        if not (_scope_context(source_ctx) and _scope_context(target_ctx)):
            blockers.append("render_context_unknown")
            continue
        width = source_ctx["width"]
        if any(source_ctx[key] != target_ctx[key] for key in CONTEXT):
            blockers.append("render_context_mismatch")
            continue
        source_bytes = evidence.read(entry["source"])
        target_bytes = evidence.read(entry["target"])
        source = Png(source_bytes)
        target = source if source_bytes == target_bytes else Png(target_bytes)
        for image, context in ((source, source_ctx), (target, target_ctx)):
            ratio = context.get("pixel_ratio", 1)
            need(type(ratio) in (float,int) and 0 < ratio <= 4 and abs(image.width-width*ratio) <= 1, "export_width_mismatch")
        rows = observation.get("tiles")
        need(isinstance(rows,list) and rows, "empty_page_observations")
        views = []
        for row in rows:
            identity = _coordinates(row)
            need(identity in tiles and (identity,width) not in seen, "unknown_or_duplicate_render_placement")
            tile = tiles[identity]
            need(row.get("container_key") == tile["container_key"] and row.get("query_key") == tile["native_key"],
                 "observed_different_native_placement")
            seen.add((identity,width))
            view = _check_placement(row, tile, source, target, limits)
            blockers.extend(f"{identity[0]}/{identity[2]}@{width}:{finding}" for finding in view["findings"])
            views.append(view)
        comparisons.append({**entry, "width":width, "page":source_ctx["page"],
                            "source_dimensions":[source.width,source.height], "target_dimensions":[target.width,target.height],
                            "placements":views})
    for identity in tiles:
        for width in WIDTHS:
            if (identity,width) not in seen:
                blockers.append(f"{identity[0]}/{identity[2]}@{width}:render_missing")
    return comparisons


def _replay(evidence, spec, fidelity):
    """Recompute the complete inventory from the pinned source and per-binding metadata.

    The captured manifest contains the original dashboard, dependencies and their checksums.
    Replaying its pure mapping avoids executing source queries or opening unrelated exports.
    """
    recipe = evidence.document(spec["fidelity_spec"])
    base = PurePosixPath(spec["fidelity_spec"]["path"]).parent
    def relative_pin(pin):
        path = pin.get("path")
        need(isinstance(path, str) and path and not PurePosixPath(path).is_absolute() and
             not any(p in ("", ".", "..") for p in path.split("/")), "unsafe_fidelity_input")
        return {**pin,"path":(base / path).as_posix()}
    capture_pin = relative_pin(recipe["capture"])
    need(capture_pin["path"] == spec["capture"]["path"] and capture_pin["sha256"] == spec["capture"]["sha256"]
         and capture_pin["sha256"] == fidelity.get("capture_sha256"), "wrong_source_capture")
    capture = evidence.document(capture_pin)
    need(capture.get("schema_version") == LOOKER.C.ENVELOPE and
         capture["source"].get("dashboard_export_sha256") == LOOKER.C.sha(capture["source"].get("dashboard_export")) and
         capture.get("content_hash") == LOOKER.C.sha({k:v for k,v in capture.items() if k != "content_hash"}),
         "source_capture_integrity")
    regenerated = LOOKER.fidelity_from_capture(capture, recipe, lambda pin:evidence.document(relative_pin(pin)))
    need(P.canonical(regenerated) == P.canonical(fidelity), "fidelity_changed_from_captured_settings")
    return capture


def custom_chart_requests(root, spec, key):
    """Prepare a bound offline job for an existing isolated host. Supply fixture and readback pins."""
    scope = _scope(spec)
    with P.validation_operation(root):
        evidence = Evidence(root)
        _, rows = _inventory(evidence, spec, scope)
        need(key in rows, "custom_chart_stale_key")
        chart = CUSTOM.binding(rows[key], key, chart_api())
        need(chart is not None, "custom_chart_required")
        pin = spec["custom_chart_checks"][key]["fixture"]
        looker = CUSTOM.looker_fidelity(evidence,spec)
        fixture = CUSTOM.typed_fixture(evidence,pin,chart,looker_query=rows[key].get("query",{}) if looker else None)
        cases = CUSTOM.requests(fixture, chart, pin["sha256"], looker=looker)
        if looker:
            gap = CUSTOM.runtime_gap(fixture)
            if gap:
                return {"jobs": [], "status": "held", "reason": gap}
        return {"jobs": cases, "fixture":fixture, "vis_config":rows[key]["visConfig"]}


def collect_custom_chart(root, spec, key, host):
    """Dispatch synthetic probes only. The qualified host owns grants and enforces isolation."""
    job = custom_chart_requests(root, spec, key)
    if job.get("status") == "held":
        return {**job, "observations": []}
    payload = CUSTOM.diagnostic_input(job.get("fixture", {}))
    if payload is None:
        return {"status":"held", "reason":"synthetic_probe_required", "observations":[]}
    if CUSTOM.external_resource(job["vis_config"]):
        return {"status":"held", "reason":"external_chart_resources_disabled", "observations":[]}
    observations = []
    for request in job["jobs"]:
        grant = CUSTOM.offline_worker(host, copy.deepcopy(request), payload, digest)
        if grant is None:
            return {"status":"held","reason":"offline_renderer_unavailable","observations":observations}
        worker, expected = grant
        obs = worker(copy.deepcopy(request),copy.deepcopy(job["vis_config"]),copy.deepcopy(payload))
        need(isinstance(obs,dict) and obs.get("request") == request, "custom_chart_wrong_observation")
        runtime = obs.get("runtime")
        if not isinstance(runtime,dict) or any(runtime.get(k) != v for k,v in expected.items()):
            return {"status":"held","reason":"offline_runtime_mismatch","observations":observations}
        observations.append(obs)
    return {"status":"collected","observations":observations}


def collect_custom_hover(root, spec, key, known_row_pin, host):
    """Obtain one native point observation through an independently authorized read-only host."""
    scope = _scope(spec)
    need(scope["phase"] == "published", "published_chart_required")
    with P.validation_operation(root):
        evidence = Evidence(root)
        _, rows = _inventory(evidence, spec, scope)
        need(key in rows, "custom_chart_stale_key")
        chart = CUSTOM.binding(rows[key], key, chart_api())
        need(chart is not None, "custom_chart_required")
        known = evidence.document(known_row_pin)
        bind = {**chart, **scope, "readback_sha256":spec["readback"]["sha256"]}
        _bound(known, bind)
        need(known.get("schema_version") == "chart-hover-query-row.v1" and text(known.get("zone"))
             and isinstance(known.get("row"),dict), "hover_query_row_required")
        results = evidence.json(known["query_result_evidence"])
        need(isinstance(results,list) and any(digest(r)==digest(known["row"]) for r in results),
             "hover_row_absent_from_query")
    request = {**bind, "operation":"observe_published_point", "row":known["row"], "zone":known["zone"]}
    if host.authorize(copy.deepcopy(request)) is not True:
        return {"status":"unobserved", "reason":"native_observer_unavailable"}
    observation = host.hover_point(copy.deepcopy(request))
    _bound(observation,bind)
    need(observation.get("method") == "native_point_hover", "actual_native_hover_required")
    return {**observation,"schema_version":"chart-hover.v1","known_row":known_row_pin}


def preserved_external_charts(root, evidence, anchors, scope, state, review_spec):
    """Prove the compiler carried forward an independently observed presentation at its original placements."""
    if anchors is None:
        return set()
    need(isinstance(anchors,dict) and set(anchors) == {"published","build"}, "custom_chart_baseline_required")
    rebuild = _load("dashboard_render_rebuild", HERE / "dashboard_rebuild.py")
    target = {k:scope["target"][k] for k in rebuild.TARGET}
    before = evidence.document(anchors["published"])
    build = evidence.document(anchors["build"])
    need(before.get("phase") == "published" and all(before.get("target",{}).get(k) == v for k,v in target.items())
         and text(before["target"].get("revision")) and build.get("schema_version") == "dashboard-native-build.v1"
         and build.get("target") == target and build.get("revision") == before["target"]["revision"]
         and build.get("document_sha256") == digest(before.get("state"))
         and rebuild.reviewed_bindings(build, review_spec), "custom_chart_baseline_mismatch")
    # Freeze binds both compiler provenance and changed presentation keys to the candidate being reviewed.
    rebuild.freeze_check(root,build,anchors["build"],scope["candidate_sha256"])
    payload = evidence.document(build["pins"]["payload"])
    prior = rebuild.prior_target(root,target)
    originally = before["state"]["queryPresentations"]["data"]
    updates = payload.get("queryPresentations",{}).get("data",{})
    report = build.get("report", {})
    generated = set(report.get("generated_custom_keys", []))
    # A protected key must have been skipped by the frozen compiler for each scoped placement.
    skipped = {(tuple(op["placement"]), op["query_key"]) for op in report.get("operations", [])
               if op.get("result") == "externally_managed_preserved"}
    bindings = evidence.document(review_spec["bindings"])
    expected = {}
    for binding in bindings["placements"]:
        key = binding["query_key"]
        if key is not None:
            expected.setdefault(key, set()).add((_coordinates(binding), key))
    old_locations = rebuild.CHARTS.placements(before["state"])
    live_locations = rebuild.CHARTS.placements(state)
    old_nodes = _container_nodes(before["state"].get("containers", []))
    live_nodes = _container_nodes(state.get("containers", []))
    protected = rebuild.CHARTS.drift(before["state"], prior, preserve_markdown=True)["protected"]
    preserved = set()
    for key in protected.keys() - updates.keys() - generated:
        if not expected.get(key) or not expected[key] <= skipped:
            continue
        if (not old_locations.get(key) or old_locations[key] != live_locations.get(key)
                or any(digest(old_nodes[p]) != digest(live_nodes[p]) for p in old_locations[key])):
            continue
        old = (prior or {}).get("tiles", {}).get(key)
        intended = originally[key]
        live = state["queryPresentations"]["data"].get(key)
        if live is None or digest(live) != digest(intended):
            continue
        facts = rebuild.CHARTS.entry(live)
        if (not isinstance(live.get("visConfig"), dict) or not live["visConfig"] or
                facts["vis_type"] in {"unknown", "query", "linked", "blank"}):
            continue
        if old and old["origin"] in {"generated", "reviewed_native"} and (
                facts["config_sha256"] == old["config_sha256"] and facts["vis_type"] == old["vis_type"]):
            continue
        # First enrollment protects an unclaimed custom tile already observed in the published baseline.
        # A generated candidate cannot self-enroll via its own marker or a claimed skip.
        if facts["marker_verified"] and (old or {}).get("origin") != "external":
            continue
        preserved.add(key)
    return preserved


def _map_checks(evidence, spec, scope, presentations, tiles, blockers):
    """A saved point-map config alone cannot prove that the basemap pans and zooms."""
    keys = {t["native_key"] for t in tiles.values()
            if (t["renderer"].get("expected") or {}).get("native_map_sha256")
            and t["renderer"].get("status") == "matched"}
    if not keys:
        return
    checks = spec.get("map_checks",{})
    need(isinstance(checks,dict) and set(checks)<=keys,"foreign_map_observation")
    def point(p):
        return (isinstance(p,list) and len(p)==2 and all(type(n) in (int,float) for n in p)
                and -90<=p[0]<=90 and -180<=p[1]<=180)
    for key in sorted(keys):
        if key not in checks:
            blockers.append("map_interaction_unobserved:"+key)
            continue
        obs = evidence.document(checks[key])
        expected = {**scope,"tile_key":key,"readback_sha256":spec["readback"]["sha256"],
                    "config_sha256":digest(presentations[key]["visConfig"]),
                    "query_sha256":digest(presentations[key]["query"])}
        before, after = obs.get("before",{}), obs.get("after",{})
        if not (obs.get("schema_version")=="looker-point-map-observation.v1" and
                all(obs.get(k)==v for k,v in expected.items()) and obs.get("street_basemap") is True
                and all(isinstance(p,dict) and point(p.get("center")) and type(p.get("zoom")) in (float,int)
                        and 0 <= p["zoom"] < float("inf") for p in (before,after))
                and before["center"] != after["center"] and before["zoom"] != after["zoom"]):
            blockers.append("map_interaction_mismatch:"+key)


def batch_guide(reports):
    """Consolidate reviewed evidence without turning any defect into a platform exception."""
    need(type(reports) is list and reports, "batch_reports_required")
    groups, reviews, seen = {}, [], set()
    for report in reports:
        need(report.get("schema_version") == "dashboard-render-review.v1", "invalid_batch_report")
        target = report["target"]
        identity = (target["origin"], target["document_id"])
        need(identity not in seen, "duplicate_batch_document")
        seen.add(identity)
        reviews.append(dict(document_id=identity[1], origin=identity[0], status=report["status"],
                            blockers=report["blockers"], source_health=report["source_health"],
                            report_sha256=digest(report)))
        for limit in report["platform_limits"]:
            rule = limit["rule"]
            need(limit["element_id"] in report["element_ids"] and sha(limit["evidence"]["sha256"])
                 and sha(limit["decision"]["sha256"]), "unbound_batch_limit")
            item = groups.setdefault(rule, dict(rule=rule, name=LIMIT_EXAMPLES.get(rule,rule), tiles=[]))
            ref = dict(document_id=identity[1], origin=identity[0], element_id=limit["element_id"],
                       **{key:limit[key] for key in ("version","effect","workaround","evidence","decision")})
            if ref not in item["tiles"]:
                item["tiles"].append(ref)
    status = "verified" if all(r["status"] == "verified" and not r["blockers"] for r in reviews) else "held"
    return dict(schema_version="looker-batch-guide.v1", status=status, limits=[groups[k] for k in sorted(groups)],
                reviews=reviews, publication_authorized=False)


def review(root, spec):
    """Reconcile source-derived obligations, pinned target readback and supplied observations."""
    with P.validation_operation(root):
        evidence = Evidence(root)
        scope = _scope(spec)
        fidelity = evidence.document(spec["fidelity"])
        need(fidelity.get("schema_version") in ("looker-dashboard-fidelity.v1","looker-dashboard-fidelity.v2"),
             "unsupported_fidelity_contract")
        blockers = []
        state, presentations = _inventory(evidence, spec, scope)
        capture = _replay(evidence, spec, fidelity)
        preserved = preserved_external_charts(root, evidence, spec.get("custom_chart_baseline"), scope, state, spec)
        tiles = _tiles(fidelity, evidence.document(spec["bindings"]), capture, state,
                       spec.get("scope"), blockers, preserved)
        case_scope = {**scope, "dashboard_id":fidelity["dashboard_id"], "capture_sha256":fidelity["capture_sha256"],
                      "fidelity_sha256":spec["fidelity"]["sha256"]}
        saved_definitions = {k:digest(v["query"]) for k,v in presentations.items() if v.get("query") is not None}
        qualification, limits = _qualify(evidence, spec.get("qualification"), case_scope, tiles, blockers,
                                         spec["readback"]["sha256"], saved_definitions)
        parity = (evidence.document(spec["source_parity"]) if spec.get("source_parity") else None)
        if parity is None and qualification.get("data",{}).get("evidence"):
            original = evidence.document(qualification["data"]["evidence"])
            if original.get("schema_version") == "looker-parity-receipt.v1":
                parity = original
        source_health = (_source_findings(parity, case_scope, {row["element_id"] for row in fidelity["assets"]}) if parity else
                         {"status":"unassessed", "cases":[],"owner_retirement_review":False,"retirement_authorized":False})
        if spec.get("source_inventory"):
            inventory = evidence.document(spec["source_inventory"])
            tracker = _load("render_looker_tracker", HERE / "migration_tracker.py")
            need(inventory["instance"] == capture["request"]["source_instance"], "wrong_usage_origin")
            report = tracker.looker_review(inventory)
            status = [r for r in report["assets"] if r["asset_type"] == "dashboard"
                      and r["asset_id"] == str(fidelity["dashboard_id"])]
            need(len(status) == 1, "missing_usage_asset")
            source_health["inventory"] = {**status[0], "captured_at":report["captured_at"],
                                         "stale_after_days":report["stale_after_days"],
                                         "evidence_sha256":report["evidence_sha256"]}
            if status[0]["source_status"] == "confirmed_missing":
                blockers.append("source_missing_requires_review")
        if any(row["kind"] in ("source_broken","access_requires_review") for row in source_health["cases"]):
            blockers.append("source_health_requires_review")
        comparisons = _compare(evidence, spec.get("contexts", []), case_scope, tiles, limits, blockers)
        audit = _audit(evidence, spec, scope, presentations, blockers)
        _map_checks(evidence, spec, scope, presentations, tiles, blockers)
        selected_keys = {tile["native_key"] for tile in tiles.values() if tile["native_key"] is not None}
        charts = CUSTOM.checked(evidence, spec, scope, presentations, selected_keys, chart_api(), blockers,
                                preserved_external=preserved)
        pins = sorted(evidence.pins.values(), key=lambda p:p["path"])
        return {**case_scope, "schema_version":"dashboard-render-review.v1", "status":"held" if blockers else "verified",
                "element_ids":sorted(a["element_id"] for a in fidelity["assets"]),
                "blockers":sorted(set(blockers)), "comparisons":comparisons, "saved_queries":audit, "custom_charts":charts,
                "tiles":[{**tile, "settings":[{k:v for k,v in setting.items() if k != "value"}
                                             for setting in tile["settings"]]} for tile in tiles.values()],
                "platform_limits":limits, "source_health":source_health, "readback":spec["readback"],
                "pins":pins, "evidence_sha256":digest(pins), "source_evidence_mode":capture["evidence_mode"],
                "basis":"checks_on_supplied_evidence", "business_accepted":False, "publication_authorized":False}


def comparison_html(root, report, index):
    """An offline side-by-side review sheet, including the exact source and target crops."""
    record = report["comparisons"][index]
    evidence = Evidence(root)
    output = ['<!DOCTYPE html><html lang="en"><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" '
              'content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'"><title>Dashboard render comparison</title>'
              '<style>body{font:16px system-ui;margin:1rem}section{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1rem}'
              'img,svg{display:block;width:100%;height:auto}figure{margin:0}h2{margin-top:2rem}</style><body>']
    # Embed each pinned image once. SVG crops are inert uses within this local document.
    output.append('<h1>Dashboard render comparison</h1><p>' + html.escape(report["target"]["document_id"]) +
                  ' · ' + html.escape(report["target"]["revision"]) + ' · ' + str(record["width"]) + ' CSS px</p>')
    pairs = []
    output.append('<svg aria-hidden="true" style="position:absolute;width:0;height:0"><defs>')
    for name, label in (("source","Source"),("target","Omni")):
        data = evidence.read(record[name])
        IMAGE._raster(data, ".png")
        width, height = struct.unpack(">II", data[16:24])
        src = base64.b64encode(data).decode("ascii")
        output.append(f'<image id="{name}" width="{width}" height="{height}" href="data:image/png;base64,{src}"/>')
        pairs.append((name,label,[0,0,width,height]))
    output.append('</defs></svg>')
    def figure(name, label, rect):
        bounds = " ".join(str(int(n)) for n in rect)
        return f'<figure><figcaption>{label}</figcaption><svg role="img" aria-label="{label}" viewBox="{bounds}"><use href="#{name}"/></svg></figure>'
    output.append('<section>' + ''.join(figure(*p) for p in pairs) + '</section>')
    for view in record["placements"]:
        identity = html.escape(str(view["element_id"]) + ' / ' + str(view["placement_id"]))
        output.append('<h2>' + identity + '</h2><section>')
        for name, label, _ in pairs:
            output.append(figure(name, label, view[name+"_rect"]))
        output.append('</section>')
        findings = ', '.join(view["findings"]) or 'No open render findings'
        output.append('<p>' + html.escape(findings) + '</p>')
    summary = report.get("source_health",{})
    if summary.get("cases"):
        output.append('<h2>Source health</h2><ul>')
        for item in summary["cases"]:
            output.append('<li>' + html.escape(item['element_id'] + ' · ' + item['kind'] + ' · ' + item['cause']) + '</li>')
        output.append('</ul>')
        if summary.get("owner_retirement_review"):
            output.append('<p>Retirement decision belongs to the dashboard owner.</p>')
    if report.get("platform_limits"):
        output.append('<h2>Observed platform differences</h2><ul>')
        for limit in report["platform_limits"]:
            output.append('<li>' + html.escape(limit["rule"] + ' · ' + limit["effect"] + ' · ' + limit["workaround"]) + '</li>')
        output.append('</ul>')
    return ''.join(output) + '</body></html>'
