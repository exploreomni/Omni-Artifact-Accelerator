// Run only in an already-qualified offline worker. This module imports no renderer,
// loads no source modules, and supplies neither isolation nor a production host.
function check(condition, reason) {
  if (!condition) throw new Error("custom chart render: " + reason);
}

// The host has already verified the grant and synthetic input bytes. These
// consistency checks cannot authenticate the host or create a sandbox.
function diagnostic(request, fixture, profileSha256) {
  check(request.operation === "offline_custom_chart_render" &&
    /^[a-f0-9]{64}$/.test(profileSha256) && request.runtime_profile_sha256 === profileSha256,
    "offline runtime profile mismatch");
  check(fixture.data_origin === "synthetic" && !Object.hasOwn(fixture, "query_result_evidence"),
    "synthetic probe required");
}

function checkResources(node, depth = 0) {
  check(depth <= 64, "chart nesting limit");
  if (!node || typeof node !== "object") return;
  for (const [name, child] of Object.entries(node)) {
    const key = name.toLowerCase();
    check(!["url", "href", "xlink:href", "src", "srcset"].includes(key) &&
      !((key === "mark" || key === "type") && child === "image"), "external chart resources disabled");
    checkResources(child, depth + 1);
  }
}

export function shapedRows(fixture, shape) {
  return fixture.rows.map(raw => {
    const row = {...raw};
    for (const [field, type] of Object.entries(fixture.field_types)) {
      if (row[field] == null) continue;
      if (type === "TIMESTAMP") row[field] = new Date(row[field]);
      if (type !== "DATE") continue;
      check(typeof row[field] === "string" && /^\d{4}-\d\d-\d\d$/.test(row[field]), "ISO day required");
      const date = new Date(row[field] + "T00:00:00.000Z");
      check(Number.isFinite(+date) && date.toISOString().slice(0,10) === row[field], "invalid fixture date");
      if (shape === "utc-midnight-date") row[field] = date;
      else if (shape === "epoch-ms") row[field] = +date;
      else check(shape === "iso-day", "unsupported DATE input");
    }
    return row;
  });
}

function intendedAxis(raw, type) {
  if (type === "TIMESTAMP") return new Date(raw);
  if (type !== "DATE") return raw;
  const [year, month, day] = raw.split("-").map(Number);
  const result = new Date(2000, 0, 1);
  result.setFullYear(year, month - 1, day);
  result.setHours(0, 0, 0, 0);
  return result;
}

function sceneItems(node, probe, items) {
  if (node.mark?.name === probe.mark_name && node.datum && node.mark.role === "mark") items.push(node);
  for (const child of node.items ?? []) sceneItems(child, probe, items);
}

function calendarTicks(node, probe, ticks) {
  const value = node.datum?.value;
  if (node.mark?.role === "axis-label" && (value instanceof Date ||
      ((probe.axis_mark_name || probe.single_calendar_axis === true) && Number.isSafeInteger(value))) &&
      (!probe.axis_mark_name || node.mark.name === probe.axis_mark_name) && node.opacity !== 0) {
    const d = new Date(value);
    check(Number.isFinite(+d), "invalid calendar axis datum");
    const day = [String(d.getFullYear()).padStart(4,"0"),String(d.getMonth()+1).padStart(2,"0"),
                 String(d.getDate()).padStart(2,"0")].join("-");
    ticks.push({day,label:node.text});
  }
  for (const child of node.items ?? []) calendarTicks(child, probe, ticks);
}

function observed(request, runtime, marks) {
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  check(zone === request.zone, "worker timezone differs from requested zone");
  return {schema_version:"chart-render-observation.v1", request, runtime, marks,
    drawn_renderer:request.renderer, observed_zone:zone, fallback:false};
}

// The host extracts the named Vega-Lite spec from the bound config and pins the
// renderer package closure. Runtime functions are supplied by that host only.
export async function renderVega(request, fixture, spec, {vega, vegaLite, profileSha256}) {
  check(request.renderer === "vegalite", "wrong renderer");
  diagnostic(request, fixture, profileSha256);
  checkResources(spec);
  const calendar = request.input_contract === "looker-calendar.v1";
  if (calendar) check(request.input_shape === "utc-midnight-date", "Vega calendar data must be UTC Date objects");
  const probe = fixture.probe;
  check(["x", "y"].includes(probe.channel), "invalid coordinate channel");
  check(typeof probe.record_id === "string" && probe.record_id.length, "stable row ID required");
  let attempted = false;
  const disabled = async () => {
    attempted = true;
    throw new Error("external chart resources disabled");
  };
  const loader = {load:disabled, sanitize:disabled};
  const compiled = vegaLite.compile(spec).spec;
  checkResources(compiled);
  const view = new vega.View(vega.parse(compiled), {renderer:"none", loader});
  try {
    view.initialize();
    view.data(probe.data_name, shapedRows(fixture, request.input_shape));
    await view.runAsync();
    const svg = await view.toSVG();
    check(!attempted, "external chart resources disabled");
    check(svg.includes("<svg"), "Vega produced no SVG");
    const items = [];
    sceneItems(view.scenegraph().root, probe, items);
    const scale = view.scale(probe.scale_name);
    const instants = [];
    const marks = request.sample_indices.map(i => {
      const row = fixture.rows[i];
      const matches = items.filter(item => row[probe.record_id] != null &&
        item.datum[probe.record_id] === row[probe.record_id]);
      check(matches.length === 1, "ambiguous or missing drawn mark");
      const mark = matches[0];
      const end = mark[probe.channel + "2"];
      const coordinate = Number.isFinite(end) ? (mark[probe.channel] + end) / 2 : mark[probe.channel];
      const axis = intendedAxis(row[probe.axis_field], fixture.field_types[probe.axis_field]);
      const expected = scale(axis) + (typeof scale.bandwidth === "function" ? scale.bandwidth() / 2 : 0);
      const tip = mark.tooltip;
      check(Number.isFinite(coordinate) && Number.isFinite(expected) && tip &&
        Object.hasOwn(tip, probe.axis_title) && Object.hasOwn(tip, probe.value_title), "unobservable coordinate or tooltip");
      if (calendar && probe.instant_title) instants.push(tip[probe.instant_title]);
      return {row_index:i, coordinate, axis_coordinate:expected,
        tooltip:{axis:String(tip[probe.axis_title]), value:String(tip[probe.value_title])}};
    });
    const result = observed(request, {engine:"vega-scenegraph", version:vega.version + "/" + vegaLite.version,
      profile_sha256:profileSha256}, marks);
    if (instants.length) result.instants = instants;
    if (calendar && fixture.field_types[probe.axis_field] === "DATE") {
      result.ticks = [];
      calendarTicks(view.scenegraph().root, probe, result.ticks);
      check(result.ticks.length, "no visible calendar axis labels");
    }
    return result;
  } finally {
    view.finalize();
  }
}

// The qualified browser host imports the original generated module into its
// isolated DOM and supplies real pointer actions. Only synthetic rows enter that realm.
// For a DOM module select an actual mark and independently labelled axis tick;
// an unexpected fallback table, a coincident tooltip, or a missing tick holds.
export async function renderModule(request, fixture, host) {
  check(request.renderer === "omni-custom-vis", "wrong renderer");
  diagnostic(request, fixture, host.profileSha256);
  const calendar = request.input_contract === "looker-calendar.v1";
  const data = shapedRows(fixture, request.input_shape);
  if (calendar) check(request.input_shape === "iso-day", "custom calendar data must be ISO text");
  const probe = fixture.probe;
  try {
    const root = calendar ? await host.mountLooker({data, column:field => data.map(row => row[field])})
                          : await host.mount(data);
    check(root && !root.querySelector("table") && root.querySelector(probe.chart_selector), "missing chart or table fallback");
    check(["x","y"].includes(probe.channel), "invalid coordinate channel");
    const center = el => {
      const box = el.getBoundingClientRect();
      check(box.width > 0 || box.height > 0, "invisible mark or axis tick");
      return probe.channel === "x" ? box.x + box.width / 2 : box.y + box.height / 2;
    };
    const marks = [];
    for (const i of request.sample_indices) {
      const selectors = probe.dom_rows[i];
      const one = selector => {
        const nodes = root.querySelectorAll(selector);
        check(nodes.length === 1, "ambiguous or missing DOM probe");
        return nodes[0];
      };
      const mark = one(selectors.mark);
      const tick = one(selectors.axis_tick);
      check(tick.textContent.trim() === selectors.expected_tick, "axis label differs");
      await host.hover(mark);
      marks.push({row_index:i, coordinate:center(mark), axis_coordinate:center(tick),
        ...(calendar ? {tick:tick.textContent.trim()} : {}),
        tooltip:{axis:one(probe.tooltip_axis).textContent.trim(), value:one(probe.tooltip_value).textContent.trim()}});
    }
    return observed(request, {engine:"isolated-dom",version:host.runtimeVersion,profile_sha256:host.profileSha256}, marks);
  } finally {
    await host.unmount();
  }
}
