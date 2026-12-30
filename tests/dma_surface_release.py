"""Source-only release fixtures for synthetic DMA journeys. No vendor or tenant access."""
import json
import subprocess

import test_experience_continuity as continuity

P = continuity.P
G = continuity.G
D = P.routing_helper("dma_topics")


def _dashboard_controls(has_region):
    controls = {"other": {"label": "unowned", "syntheticField": "events.recorded_at", "syntheticScope": ["1"]}}
    if has_region:
        controls["region"] = {"syntheticField": "events.recorded_at", "syntheticScope": ["2"], "mode": "single"}
    return controls


def _dashboard_transport(case, config, expected):
    """Simulate a Topic-only save. The general dashboard fake creates a workbook extension."""
    fake, adapter = config["fake"], config["adapter"]
    previous = adapter.runner

    def runner(args, **kwargs):
        if args[1:3] != ["documents", "v2-patch-draft-by-identifier"] or "--help" in args:
            return previous(args, **kwargs)
        case.assertIs(kwargs["shell"], False)
        case.assertTrue(kwargs["env"].get("OMNI_API_TOKEN") == fake.credential_marker)
        case.assertEqual(args[3:5], ["sales", "sales-draft"])
        case.assertEqual(args[args.index("--base-url") + 1], adapter.target.base_url)
        case.assertEqual(args[args.index("--profile") + 1], "migration")
        case.assertEqual(args[-2:], ["--body", "-"])
        intents = list((case.root / ".omni-native/executions").glob("*/intent.json"))
        case.assertEqual(len(intents), 1)
        case.assertEqual(P.read_json(intents[0])[0]["status"], "intent_persisted")
        payload = json.loads(kwargs["input"])
        case.assertEqual(payload, expected)
        tile = payload["queryPresentations"]["data"]["2"]
        case.assertEqual(tile["name"], "Reviewed revenue")
        D.tile_fields(tile)
        with case.assertRaisesRegex(ValueError, "unsupported_query_source"):
            D.tile_fields(dict(tile, model_extension_id="unexpected-binding"))
        fake.state["queryPresentations"]["data"]["2"] = tile
        fake.meta["updatedAt"] = "2026-10-21T00:01:00Z"
        fake.patch_count += 1
        response = {"identifier": "sales", "draftIdentifier": "sales-draft", "name": fake.state["name"]}
        return subprocess.CompletedProcess(args, 0, json.dumps(response).encode("utf-8"), b"")

    adapter.runner = runner


def _bind_queries(case, fixture, config):
    root = fixture.root
    fake = config["fake"]
    tile = fake.state["queryPresentations"]["data"]
    tile["1"].update(topicName="activity", query={"fields": ["events.recorded_at"]})
    for item in tile.values():
        item["query"].update(table="events", join_paths_from_topic_name="activity")
    spec = P.read_json(root / config["baseline_spec"])[0]
    spec["bindings"][0]["query"] = tile["2"]["query"]
    fixture.save(config["baseline_spec"], spec)
    if "payload_path" in config:
        controls = _dashboard_controls("region" in fake.state["controls"]["data"])
        fake.state["controls"] = {"order": list(controls), "data": controls}
        payload = P.read_json(root / config["payload_path"])[0]
        # Only rename the owned query. A renderer change requires independent placement evidence.
        payload["queryPresentations"]["data"]["2"] = dict(tile["2"], name="Reviewed revenue")
        fixture.save(config["payload_path"], payload)
        _dashboard_transport(case, config, payload)


def _topic_evidence(case, fixture, flow, config, native):
    """Run the real topic selection, access, and analysis gates against the selected DMA catalog."""
    root = case.root
    fake, target = config["fake"], config["adapter"].target
    project = P.load_project(root)[1]
    _, _, catalog = D.current(root, project, P)
    case.assertTrue({"events.total", "events.recorded_at"} <= D.candidate_fields(catalog, "activity"),
                    sorted(D.candidate_fields(catalog, "activity")))
    ctx = {name: getattr(target, name) for name in ("base_url", "model_id", "branch_id", "principal_id")}
    ctx["workbook_model_id"] = fake.state["workbookModelId"]

    def pin(name, value):
        return D.pin(root, fixture.save("evidence/fixture-" + name + ".json", value), P)

    choice = pin("topic-choice", {"kind": "dma_topic_choice", "role": "user", "reference": "synthetic-brief",
        "topics": ["activity"], "surfaces": project["surfaces"], "request_text": "Use the activity Topic.",
        "destination": {key: ctx[key] for key in ("base_url", "model_id", "branch_id")}})
    scope = {"context": ctx, "effective_model_id": ctx["workbook_model_id"]}
    trial = {**scope, "topic": "activity", "query_ref": "synthetic-access-trial"}
    query = {"fields": ["events.total"], "table": "events", "limit": 1}
    result = pin("result", {**trial, "kind": "omni_topic_trial_result", "status": "complete",
        "query_sha256": P.digest(P.canonical(query)), "columns": query["fields"], "rows": [{"events.total": 100}]})
    observation = pin("observation", {"kind": "dma_topic_observation", "schema_version": 1, "context": ctx,
        "observed_at": "2025-01-01T00:00:00Z", "review_sha256": catalog["source"]["original_sha256"],
        "identity": pin("identity", fake.identity), "models": pin("models", fake.models),
        "topics": {"activity": pin("topic", {**scope, "topic_name": "activity", "response": fake.topic})},
        "trials": {"activity": pin("trial", {**trial, "query": query, "result": result, "status": "succeeded"})}})
    selection = fixture.save("contracts/activity-selection.json", {"kind": "dma_topic_selection", "schema_version": 1,
        "topics": ["activity"], "selection_evidence": choice, "context": ctx, "observation": observation})
    access = D.prepare(root, P, selection, "contracts/activity-access.json")
    P.stage_record(root, {"stage": "access", "user_identity": ctx["principal_id"], "source_scope": "Activity",
        "evidence": {"data": access["path"], "user_access": observation["path"]}})

    runtime = P.read_json(root / config["runtime_path"])[0]
    app_controls = {key: {name: entry[name] for name in ("component_id", "query_keys", "topic", "field_ids")}
                    for entry in runtime["controls"] for key in entry["source_asset_keys"]}
    destinations = [("app", target.document_id, app_controls)]
    scope = P.read_json(root / "contracts/migration-scope-spec.json")[0]
    if any("dashboard" in unit["surfaces"] for unit in scope["units"]):
        requirements = P.read_json(root / "contracts/visual.json")[0]
        dashboard_controls = _dashboard_controls(bool(native.s.control_source_keys(requirements)))
        # The second app exercises the same-document collision rejection.
        destinations.extend([("dashboard", "sales", dashboard_controls), ("app", "sales", app_controls)])
    consumers, controls = [], []
    expected = pin("expected", {"2025-01-01": 100, "2025-01-02": 75})
    for surface, document, inventory in destinations:
        for key, tile in fake.state["queryPresentations"]["data"].items():
            consumers.append({"consumer_id": f"{surface}-{document}-{key}", "surface": surface,
                "document_id": document, "query_key": key, "topic": "activity", "disposition": "new", "tile": tile,
                "question": "Which dates?" if key == "1" else "What is the activity total?",
                "grain": "day", "population": "selected activity", "access_case": "synthetic editor",
                "expectation": expected, "expectation_text": "2025-01-01 and 2025-01-02 with independent totals"})
        for key, cfg in inventory.items():
            control = {"surface": surface, "document_id": document, "control_key": key, "config": cfg,
                "query_keys": cfg.get("query_keys", cfg.get("syntheticScope")),
                "field_bindings": [{"field_id": "events.recorded_at", "topic": "activity",
                    "pointer": "/field_ids/0" if surface == "app" else "/syntheticField"}]}
            if surface == "dashboard":
                control["scope_pointer"] = "/syntheticScope"
            controls.append(control)
    path = fixture.save("contracts/activity-plan.json", {"kind": "dma_topic_consumer_plan", "schema_version": 1,
        "access": access, "consumers": consumers, "controls": controls})
    analysis = D.prepare(root, P, path, "contracts/activity-analysis.json", True)
    P.stage_record(root, {"stage": "analysis", "analyst": "analyst", "bi_engineer": "bi-engineer",
        "evidence": {"queries": analysis["path"], "expectations": expected["path"],
            "profile": flow.evidence("profile"), "insights": flow.evidence("insights")}})


def _select_design(case, fixture, config, native):
    root = case.root
    flow = fixture.prepare()
    spec = fixture.current_spec()
    source = fixture.save("inputs/summary-reference.json", {
        "synthetic": True, "view": "summary", "2025-01-01": [40, 60], "2025-01-02": [35, 40]})
    spec["product"]["scope"] = "migration"
    spec["product"]["note_paths"].append(source)
    spec["requirements"] = [row for row in spec["requirements"] if row["id"] != "workspace-hypothesis"]
    mode = continuity.F.requirement("source-workspace", {"kind": "experience_mode", "mode": "workspace",
        "rationale": "Preserve the selected activity and return to its summary."}, basis="reused_decision")
    promise = next(row for row in spec["requirements"] if row["id"] == "record-investigation")
    promise["surfaces"] = mode["surfaces"] = spec["surfaces"]
    promise["delivery"]["destinations"].append("summary")
    mode["decision_ref"] = source
    mode["product"]["source_refs"] = [source]
    spec["requirements"].append(mode)
    spec["product"]["experience_intent"]["mode_requirement_ids"] = [mode["id"]]
    fixture.save("contracts/design-intent.json", spec)
    G.refresh_request_review(root, P)
    _topic_evidence(case, fixture, flow, config, native)
    flow.stage("narrative")
    flow.stage("brief")
    scenarios = [("open", "2025-01-01", 100), ("filter", "2025-01-02", 75)]
    baseline = fixture.save("contracts/activity-baseline.json", {
        "schema_version": 1, "source_evidence": [source, *case.source_paths],
        "views": [{"id": "summary", "title": "Activity", "layout": "Selected activity total",
                   "components": ["total"], "controls": ["region"], "evidence": [source]}],
        "controls": [{"id": "region", "label": "Date", "kind": "selector", "default": "2025-01-01",
                      "affected": ["total"], "exempt": [], "evidence": [source]}],
        "cases": [{"id": key, "action": key, "controls": ["region"], "persona": "reader",
                   "state": {"region": region}, "outputs": {"total": amount}, "evidence": [source]}
                  for key, region, amount in scenarios], "deviations": []})
    offer = P.stage_record(root, {"stage": "options", "migration_treatment": "preserve",
                                  "evidence": {"source_baseline": baseline}})
    digest = offer["migration_baseline"]["baseline_sha256"]
    binding = offer["choice_bindings"]["source-baseline"]
    case.enterContext(P.trusted_stage_provider(flow.host))
    flow.host.grants[(P.canonical(binding), "synthetic-baseline-choice")] = "fixture-user"
    P.stage_record(root, {"stage": "choice", "option_id": "source-baseline",
                          "receipt_ref": "synthetic-baseline-choice"})

    def preserve(spec, design):
        handoff = design["experience_handoff"]
        del handoff["concept_manifest_path"]
        design["destinations"].append(dict(design["destinations"][0], id="summary",
                                        surface="dashboard", journey_id="inspect-record"))
        design["journeys"][0]["destination_ids"].append("summary")
        for row in handoff["quality_coverage"]:
            row["destination_ids"].append("summary")
        destinations = ["workspace", "detail", "summary"]
        handoff.update(schema_version=2, source_baseline_path=baseline, source_baseline_sha256=digest,
            view_coverage=[{"view_id": "summary", "destination_ids": destinations}],
            control_coverage=[{"control_id": "region", "destination_ids": destinations,
                               "target_binding": "events.recorded_at"}],
            treatment_coverage=[{"requirement_id": item, "destination_ids": destinations,
                "implementation": "Preserve each synthetic comparison."}
                for item in spec["product"]["visual_experience"]["follow_up"]["requirement_ids"]])
        design["experience_intent_handoff"]["selected_mode_ids"] = [mode["id"]]

    path = fixture.handoff(selected_path=baseline, extend=preserve)
    P.stage_record(root, {"stage": "design", "resolved": True, "evidence": {"design": path}})
    P.stage_require(root, "build")
    return flow, path, digest


def _application(case, fixture, native, config, iteration):
    """Bind the exact synthetic consumer to the reviewed query and expected HTML."""
    root = case.root
    fake = config["fake"]
    if "body_path" in config:
        body = P.read_json(root / config["body_path"])[0]
        display = 'document.getElementById("result").textContent=JSON.stringify(value.governed||null);'
        fragment = 'if (boundQuery === "2") ' + display
        body["html"] = body["html"].replace('<pre id="result">', '<pre id="result" data-oaa-consumer="result">')
        body["html"] = body["html"].replace(display, fragment)
        fixture.save(config["body_path"], body)
        html = body["html"]
    else:
        fragment = 'document.getElementById("result").textContent=JSON.stringify(syntheticNativeRead("2"));'
        fake.app["html"] = fake.app["html"].replace("</main>",
            '<output id="result" data-oaa-consumer="result"></output></main>').replace("</script>", fragment + "</script>")
        patch = P.read_json(root / config["patch_path"])[0]
        spec = P.read_json(root / config["candidate_spec"])[0]
        html = native.apply_edits(fake.app["html"], patch, spec["owned_regions"])
    reference = 'document.getElementById("regions").textContent=JSON.stringify(syntheticNativeRead("1"));'
    markup = '<output id="regions" data-oaa-consumer="regions"></output><script>' + reference + '</script>'
    html += markup
    if "body_path" in config:
        fixture.save(config["body_path"], dict(body, html=html))
    else:
        fake.app["html"] += markup
    app_path = "deliverables/" + iteration + ".html"
    (root / app_path).write_bytes(html.encode("utf-8"))
    presentations = fake.state["queryPresentations"]
    expectation = fixture.save("evidence/" + iteration + "-expected.json",
        {"synthetic": True, "totals": {"2025-01-01": sum((40, 60)), "2025-01-02": sum((35, 40))}})
    manifest = fixture.save("contracts/native-data-consumers.json", {
        "schema_version": 1, "kind": "native_data_consumers", "document_id": fake.document_id,
        "html_sha256": P.digest(html.encode("utf-8")), "presentations_sha256": P.digest(P.canonical(presentations)),
        "refresh_policy": P.routing_helper("product_intent").refresh_report(fixture.current_spec())["policy"],
        "consumers": [{"id": "result", "element_id": "result", "mode": "live",
            "expectation": {"path": expectation, "sha256": fixture.pin(expectation)["sha256"]},
            "expectation_basis": "independent_calculation", "sources": [{"query_key": "2",
                "tile_sha256": P.digest(P.canonical(presentations["data"]["2"])),
                "fields": ["events.total"], "script_fragment": fragment}]}]})
    data = P.read_json(root / manifest)[0]
    data["consumers"].append({**data["consumers"][0], "id": "regions", "element_id": "regions",
        "sources": [{"query_key": "1", "tile_sha256": P.digest(P.canonical(presentations["data"]["1"])),
                     "fields": ["events.recorded_at"], "script_fragment": reference}]})
    fixture.save(manifest, data)
    # Keep the exact bytes reviewed for each App when the current document changes.
    snapshot = "contracts/" + iteration + "-native-data-consumers.json"
    (root / snapshot).write_bytes((root / manifest).read_bytes())
    panel_request = fixture.save("contracts/" + iteration + "-panels.json", {"kind": "dma_topic_panels",
        "document_id": fake.document_id, "html_path": app_path, "panels": [
            {"consumer_id": f"app-{fake.document_id}-{key}", "query_key": key,
             "element_id": ident, "script_fragment": script}
            for key, ident, script in [("1", "regions", reference), ("2", "result", fragment)]]})
    mapping = D.prepare_panels(root, P, panel_request)
    return app_path, snapshot, mapping["path"]


def review_surface(case, config, native, iteration):
    if not hasattr(case, "release_fixture"):
        fixture = continuity.ExperienceContinuity()
        fixture.root = case.root
        _bind_queries(case, fixture, config)
        case.release_fixture = fixture, _select_design(case, fixture, config, native)
    else:
        _bind_queries(case, case.release_fixture[0], config)
    fixture, (flow, design, digest) = case.release_fixture
    if "payload_path" in config:
        artifacts = [*case.app_artifacts, config["payload_path"]]
    else:
        case.app_artifacts = _application(case, fixture, native, config, iteration)
        artifacts = list(case.app_artifacts)

    spec = fixture.current_spec()
    for selection in spec["selections"]:
        surface = selection["surface"]
        path = case.app_artifacts[0] if surface == "app" else config.get("payload_path")
        if path:
            selection.update(candidate_path=path, target={"surface": surface, "state": "local"})
    selected = fixture.save("contracts/" + iteration + "-selected-spec.json", spec)
    P.intent_helper().select(case.root, case.root / selected, "contracts/" + iteration + "-selected-intent.json")
    G.refresh_request_review(case.root, P)
    P.stage_record(case.root, {"stage": "design", "resolved": True, "evidence": {"design": design}})
    candidate = P.stage_record(case.root, {"stage": "candidate", "iteration_id": iteration,
        "builders": ["engineer"], "artifacts": artifacts})["candidate"]
    for scope in flow.S.REVIEW_SCOPES:
        path = "evidence/" + iteration + "-" + scope
        review = (fixture.save(path + ".json", fixture.fit(candidate, scope))
                  if scope in {"product_owner", "ui_ux"} else flow.evidence(iteration + "-" + scope))
        evidence = {"review": review}
        if scope == "qa":
            target = fixture.save(path + "-target.json", {"synthetic": True, "2025-01-01": 100, "2025-01-02": 75})
            values = P.read_json(case.root / target)[0]
            evidence["migration_observations"] = fixture.save(path + "-observations.json", {
                "schema_version": 1, "baseline_sha256": digest, "candidate_sha256": candidate["candidate_sha256"],
                "controls": [{"id": "region", "target_locator": "region", "evidence": [target]}],
                "cases": [{"id": name, "persona": "reader", "state": {"region": region},
                           "outputs": {"total": values[region]}, "evidence": [target]}
                          for name, region in (("open", "2025-01-01"), ("filter", "2025-01-02"))]})
        P.stage_record(case.root, {"stage": "review", "scope": scope, "reviewer": scope + "-reviewer",
            "iteration_sha256": candidate["event_sha256"], "candidate_sha256": candidate["candidate_sha256"],
            "outcome": "resolved", "basis": "source", "evidence": evidence})
    status = P.stage_require(case.root, "release")
    case.assertTrue(status["release_ready"])
    case.assertEqual(status["migration_parity"], "matched")
