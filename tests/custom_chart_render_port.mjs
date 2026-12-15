// Contract tests for both observations, using first-party test doubles. These do
// not import a vendor runtime or qualify a browser or isolation implementation.
import assert from "node:assert/strict";
import {renderModule, renderVega} from "../skills/omni-artifact-accelerator/scripts/dashboard_render_custom.mjs";

const request = {renderer:"vegalite", zone:"America/Chicago", input_shape:"utc-midnight-date", sample_indices:[0]};
const fixture = {rows:[{id:"one", d:"2026-08-14", n:7340}], field_types:{d:"DATE",n:"number",id:"string"},
  probe:{channel:"x",record_id:"id",data_name:"one",scale_name:"x",mark_name:"marks",
    axis_field:"d",value_field:"n",axis_title:"Day",value_title:"Count"}};
const marks = [{x:10, mark:{name:"marks",role:"mark"},datum:{id:"one"},tooltip:{Day:"8/14/2026",Count:"7,340"}}];
let finalized = 0;
class SyntheticView {
  initialize() {}
  data(name,rows) {
    assert.equal(name,"one");
    assert.equal(rows[0].d.toISOString(),"2026-08-14T00:00:00.000Z");
  }
  async runAsync() {}
  async toSVG() { return "<svg><circle cx='10'/></svg>"; }
  scenegraph() { return {root:{items:marks}}; }
  scale(name) {
    assert.equal(name,"x");
    return date => {assert.equal(date.getDate(),14); return 10};
  }
  finalize() {finalized++}
}
const runtime = {vega:{parse(x){return x},View:SyntheticView,version:"fixture"},
  vegaLite:{compile(spec){return {spec}}, version:"fixture"},profileSha256:"a".repeat(64)};
const vega = await renderVega(request,fixture,{},runtime);
assert.deepEqual(vega.marks,[{row_index:0,coordinate:10,axis_coordinate:10,tooltip:{axis:"8/14/2026",value:"7,340"}}]);
marks.push(marks[0]);
await assert.rejects(renderVega(request,fixture,{},runtime),/ambiguous or missing/);
assert.equal(finalized,2);

let unmounted = 0;
let fallback = false;
const drawn = {getBoundingClientRect:() => ({x:8,width:4,y:20,height:14})};
const tick = {textContent:"Aug 14",getBoundingClientRect:() => ({x:6,width:8,y:39,height:3})};
const labels = {".bar":drawn,".tick":tick,".axis":{textContent:"8/14/2026"},".val":{textContent:"7,340"}};
const host = {runtimeVersion:"fixture-dom",profileSha256:"c".repeat(64),async mount(input){
  assert(input[0].d instanceof Date);
  return {querySelector:s=>s === "table" ? fallback : s === "svg",
    querySelectorAll:s=>labels[s] ? [labels[s]] : []};
}, async unmount(){unmounted++}, async hover(node){assert.equal(node,drawn)}};
Object.assign(fixture.probe,{chart_selector:"svg",tooltip_axis:".axis",tooltip_value:".val",
  dom_rows:[{mark:".bar",axis_tick:".tick",expected_tick:"Aug 14"}]});
const moduleReq = {...request,renderer:"omni-custom-vis"};
const dom = await renderModule(moduleReq,fixture,host);
assert.deepEqual(dom.marks,vega.marks);
fallback = true;
await assert.rejects(renderModule(moduleReq,fixture,host),/fallback/);
assert.equal(unmounted,2);

// Production input shapes for the Looker host differ. Preserve the generic contract above.
fallback = false;
const contract = "looker-calendar.v1";
host.mountLooker = async ctx => {
  assert.equal(ctx.data[0].d,"2026-08-14");
  assert.equal(ctx.column("d")[0],"2026-08-14");
  assert.deepEqual(ctx.column("n"),[7340]);
  return {querySelector:s=>s === "svg",querySelectorAll:s=>labels[s] ? [labels[s]] : []};
};
const actual = await renderModule({...moduleReq,input_shape:"iso-day",input_contract:contract},fixture,host);
assert.equal(actual.marks[0].tick,"Aug 14");
marks.pop();
marks.push({mark:{role:"axis-label"},datum:{value:new Date(2026,7,14)},text:"Aug 15"});
const shifted = await renderVega({...request,input_contract:contract},fixture,{},runtime);
assert.deepEqual(shifted.ticks,[{day:"2026-08-14",label:"Aug 15"}]);
await assert.rejects(renderModule({...moduleReq,input_contract:contract},fixture,host),/ISO text/);
