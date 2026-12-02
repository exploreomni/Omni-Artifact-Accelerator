#!/usr/bin/env python3
"""Package checked, state-specific Looker compiler evidence for local DMA intake."""

import argparse
import importlib.util
import re
import sys
from pathlib import Path


def sibling(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


capture = sibling("looker_capture")
F, need = capture.F, capture.need
OBSERVATIONS = {"physical_table", "join", "measure", "parameter_effect", "access_context", "revision_gap"}


def write_identical(root, name, raw):
    """Publish once; concurrent or repeated exports may reuse only identical bytes."""
    path = root / name
    if not path.exists():
        try:
            F.write_once(root, name, raw)
        except (FileExistsError, F.CaptureError):
            if not path.is_file():
                raise
    need(F.read_file(path, F.MAX_JSON) == raw, "handoff_output_conflict")


def checked_observations(spec, known):
    need(type(spec) is dict and len(spec) <= len(known), "handoff_review_map_required")
    need(set(spec) <= known, "handoff_review_references_unknown_or_changed_case")
    for notes in spec.values():
        need(type(notes) is list and len(notes) <= 32, "handoff_observation_limit")
        for note in notes:
            need(type(note) is dict and set(note) == {"kind", "description"}
                 and note["kind"] in OBSERVATIONS and capture.text(note["description"], 2000),
                 "handoff_reviewed_observation_required")
            F.safe_text(note["description"].encode())
    return spec


def make_case(row, intake_context, checked, archive, blobs):
    ev = row["evidence"]
    dash, element, state = row["dashboard_id"], row["element_id"], row["state_id"]
    sql_sha = ev["sql_sha256"]
    raw = blobs.get(sql_sha)
    if "capture_hash" in ev:
        key = (ev["capture_hash"], ev["binding_id"])
        need(key in checked, "handoff_compile_binding_missing")
        root, envelope, item = checked[key]
        request = envelope["request"]
        need((request["dashboard_id"], item["element_id"]) == (ev["dashboard_id"], ev["element_id"])
             and request["state"] == row["requested_state"]
             and item["query_fingerprint"] == row["query_fingerprint"], "handoff_compile_binding_mismatch")
        need(item["source_query_id"] == row["source_query_id"] and
             item["source_query_sha256"] == row["source_query_sha256"], "handoff_query_changed")
        if raw is None:
            raw = F.read_pin(root, item["sql_file"])
        query_hash = item["query_fingerprint"]
        identity = envelope["source"]["identity"]
        ctx = {"source_instance": request["source_instance"], "source_revision": request["source_revision"],
               "principal": identity["observed_user_id"], "timezone": request["state"]["timezone"],
               "requested_state": request["state"], "workspace": "production",
               "evidence_mode": request["evidence_mode"], "query_timezone": item["context"]["query_timezone"],
               "revision_evidence": item["context"]["revision_evidence"]}
        base = next(d["payload"] for d in envelope["source"]["dependencies"]
                    if d["kind"] == "query" and d["id"] == row["source_query_id"])
        model, explore = base.get("model"), base.get("view")
        origin = {"kind": "looker_compiler_response", "capture_hash": key[0], "binding_id": key[1],
                  "observed_dashboard_id": ev["dashboard_id"], "observed_element_id": ev["element_id"]}
    else:
        # The caller has just rematched this receipt to the current intake and archive.
        need(archive is not None, "handoff_archive_required")
        rel = F.source_path(ev["sql_path"])
        if raw is None:
            raw = F.read_file(Path(archive) / rel)
        need(len(raw) == ev["bytes"] and ev["source_query_sha256"] == row["source_query_sha256"],
             "handoff_archive_binding_mismatch")
        query_hash = ev["query_fingerprint"]
        receipt_context = ev["context"]
        ctx = {"source_instance": intake_context["source_instance"], "source_revision": intake_context["source_revision"],
               "principal": receipt_context.get("observed_user_id") or receipt_context.get("expected_user_id"),
               "timezone": row["requested_state"].get("timezone"), "requested_state": row["requested_state"],
               "workspace": receipt_context["workspace"], "evidence_mode": ev["evidence_mode"],
               "query_timezone": receipt_context.get("query_timezone"),
               "revision_evidence": receipt_context.get("revision_evidence")}
        model, explore = row.get("model"), row.get("explore")
        origin = {"kind": "reviewed_archive_sql", "receipt_sha256": ev["receipt_sha256"],
                  "receipt_reference": ev["receipt_reference"], "archive_manifest_sha256": ev["archive_manifest_sha256"]}
    if sql_sha not in blobs:
        need(F.raw_sha(raw) == sql_sha, "handoff_sql_changed")
        capture.validate_sql(raw)
    need(type(query_hash) is str and re.fullmatch(r"[0-9a-f]{64}", query_hash), "handoff_query_pin_required")
    case_id = "case-" + F.sha([dash, element, state, row["source_query_sha256"], query_hash, sql_sha, ctx])[:32]
    return {"case_id": case_id, "dashboard_id": dash, "element_id": element, "state_id": state,
            "source_query_id": row["source_query_id"], "source_query_sha256": row["source_query_sha256"],
            "query_fingerprint": query_hash, "model": model, "explore": explore, "context": ctx,
            "origin": origin, "sql_file": {"path": "sql/" + sql_sha + ".sql", "sha256": sql_sha,
                                           "bytes": len(raw)}}, raw


def export(intake, directory, *, archive=None, capture_paths=(), archive_receipts=None, observations=None):
    planner = sibling("looker_compile_plan")
    # Rebuild from the original evidence. The planner indexes the envelopes it checked in this pass.
    checked = {}
    report = planner.build_plan(intake, archive=archive, capture_paths=capture_paths,
                                archive_receipts=archive_receipts, checked_captures=checked)["report"]
    cases, coverage, blobs = [], [], {}
    total = 0
    for row in report["coverage"]:
        entry = {k: row[k] for k in ("dashboard_id", "element_id", "state_id", "status", "reason")}
        if row.get("definition_gaps"):
            entry["definition_gaps"] = row["definition_gaps"]
        if entry["status"] == "observed":
            case, sql = make_case(row, intake["context"], checked, archive, blobs)
            digest = case["sql_file"]["sha256"]
            if digest not in blobs:
                need(len(blobs) < F.MAX_FILES, "handoff_file_limit_split_by_domain")
                total += len(sql)
                need(total <= F.MAX_TOTAL, "handoff_sql_byte_limit_split_by_domain")
                blobs[digest] = sql
            entry["case_id"] = case["case_id"]
            cases.append(case)
        coverage.append(entry)
    findings = checked_observations({} if observations is None else observations,
                                    {c["case_id"] for c in cases})
    for case in cases:
        case["observations"] = findings.get(case["case_id"], [])
    packet = {"schema_version": 1, "kind": "looker_compiled_sql_evidence", "cases": cases, "coverage": coverage}
    F.secret_check(packet)
    packet_bytes = F.encoded(packet)
    need(len(packet_bytes) <= F.MAX_FILE, "handoff_metadata_limit_split_by_domain")
    root = F.private_directory(directory)
    packet_hash = F.raw_sha(packet_bytes)
    if (root / "packet.json").exists():
        need(F.read_file(root / "packet.json", F.MAX_FILE) == packet_bytes, "handoff_output_conflict")
    # Reserve this directory before writing private sidecars. Interrupted runs can resume the same packet.
    write_identical(root, "packet-intent.sha256", packet_hash.encode("ascii"))
    if blobs:
        sql_dir = F.private_directory(root / "sql")
        for digest, raw in blobs.items():
            write_identical(sql_dir, digest + ".sql", raw)
    write_identical(root, "packet.json", packet_bytes)
    return {"packet": str(root / "packet.json"), "cases": len(cases), "coverage_rows": len(coverage),
            "sha256": packet_hash}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", type=Path, required=True, help="Same reviewed intake used by the planner")
    parser.add_argument("--directory", type=Path, required=True, help="Private handoff directory")
    parser.add_argument("--capture", type=Path, action="append", default=[])
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--archive-receipts", type=Path)
    parser.add_argument("--observations", type=Path, help="Local JSON mapping stable case IDs to reviewed findings")
    args = parser.parse_args(argv)
    try:
        report = export(F.decode(F.read_file(args.request)), args.directory, archive=args.archive,
                        capture_paths=args.capture, archive_receipts=args.archive_receipts,
                        observations=F.decode(F.read_file(args.observations)) if args.observations else None)
        print(F.encoded(report).decode())
    except (OSError, ValueError) as exc:
        code = str(exc)
        print(code if re.fullmatch(r"[a-z.0-9_]{1,120}", code) else "looker_handoff_failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
