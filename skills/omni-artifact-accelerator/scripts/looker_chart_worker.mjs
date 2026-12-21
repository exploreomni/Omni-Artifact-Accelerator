// Worker-side AU-2 entry for the independently approved immutable image.
// The broker checks the whole job, worker sources, runtime bytes and execution lease before entry.
// No shell, dynamic package name, executable path, remote resource or chart module comes from a job.
import {readFile} from "node:fs/promises";
import {createHash} from "node:crypto";
import {renderVega} from "./dashboard_render_custom.mjs";

function need(ok) {
  if (!ok) throw new Error("Looker synthetic runtime hold");
}

async function source(job, name, path = name) {
  const bytes = await readFile(new URL(path, import.meta.url));
  need(createHash("sha256").update(bytes).digest("hex") === job.sources[name]);
  return bytes.toString("utf8");
}

async function renderChromium(job, runtime) {
  const observer = await source(job, "dashboard_render_custom.mjs");
  const helpers = await source(job, "custom_chart_dates.js", "../../omni-bi-engineer/scripts/custom_chart_dates.js");
  const probe = await source(job, "looker_calendar_probe.mjs");
  const browser = await runtime.chromium.launch({headless:true, chromiumSandbox:true,
    executablePath:runtime.chromiumPath, env:runtime.cleanBrowserEnvironment, timeout:15000});
  try {
    const version = browser.version();
    need(version === runtime.manifest.chromium.version);
    const context = await browser.newContext({timezoneId:job.request.zone, locale:"en-US", offline:true,
      serviceWorkers:"block", acceptDownloads:false, viewport:{width:920,height:480}});
    await context.route("**/*", route => route.abort());
    const page = await context.newPage();
    const instants = [];
    await page.exposeFunction("hoverProbe", async index => {
      need(Number.isInteger(index) && index === instants.length && index < 3);
      await page.locator("#point" + index).hover({timeout:3000});
      instants.push(await page.locator("#instant").innerText({timeout:3000}));
    });
    const result = await page.evaluate(async ({job, observer, module, version}) => {
      const load = async text => {
        const url = URL.createObjectURL(new Blob([text],{type:"text/javascript"}));
        try { return await import(url); } finally { URL.revokeObjectURL(url); }
      };
      const {renderModule} = await load(observer);
      const {render} = await load(module);
      return renderModule(job.request, job.fixture, {
        runtimeVersion:version, profileSha256:job.request.runtime_profile_sha256,
        mountLooker(ctx) {
          render(ctx, document.body, job.variant === "early");
          return document.body;
        },
        hover: node => window.hoverProbe(Number(node.id.slice(5))),
        unmount() { document.body.replaceChildren(); }
      });
    }, {job, observer, module:helpers + "\n" + probe, version});
    await context.close();
    return {...result, instants};
  } finally {
    await browser.close();
  }
}

// The host imports this entry inside a new isolated worker, with TZ already set.
// resolveApprovedRuntime authenticates the exact job against its immutable synthetic
// manifest and supplies the pre-authorized dependency closure only inside this worker.
export async function observe(job, broker) {
  need(job.schema_version === "looker-runtime-probe.v1" && job.request.input_contract === "looker-calendar.v1");
  need(job.fixture?.data_origin === "synthetic" && !Object.hasOwn(job.fixture, "query_result_evidence"));
  need(job.request.zone === "America/Chicago" && process.env.TZ === job.request.zone);
  need(Intl.DateTimeFormat().resolvedOptions().timeZone === job.request.zone);
  await source(job, "looker_chart_worker.mjs");
  await source(job, "dashboard_render_custom.mjs");
  const runtime = await broker.resolveApprovedRuntime(structuredClone(job));
  need(runtime.profileSha256 === job.request.runtime_profile_sha256);
  need(runtime.manifest.node.version === process.versions.node);
  if (job.request.renderer === "vegalite") {
    need(runtime.vega.version === runtime.manifest.vega.version);
    need(runtime.vegaLite.version === runtime.manifest["vega-lite"].version);
    return renderVega(job.request, job.fixture, job.spec, runtime);
  }
  need(job.request.renderer === "omni-custom-vis" && job.spec === null);
  return renderChromium(job, runtime);
}
