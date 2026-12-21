// First-party synthetic Looker calendar probe. Mounted in an approved isolated DOM only.
// The caller assembles this module together with the packaged custom_chart_dates.js.
export function render(ctx, root, early) {
  const dates = ctx.column("day");
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("width", 720);
  svg.setAttribute("height", 280);
  root.append(svg);
  function text(id) {
    const node = document.createElement("span");
    node.id = id;
    root.append(node);
    return node;
  }
  const day = text("day"), count = text("count"), instant = text("instant");
  const coordinate = d => Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()) / 86400000;
  const origin = Date.parse(dates[0] + "T00:00:00Z") / 86400000;
  const format = d => (d.getMonth() + 1) + "/" + d.getDate() + "/" + d.getFullYear();
  for (const [i, row] of ctx.data.entries()) {
    if (typeof row.day !== "string" || dates[i] !== row.day ||
        !(row.instant instanceof Date) || row.instant.getUTCHours() !== 23) throw Error("wrong input");
    const d = early ? new Date(row.day) : oaaCalendarDate(dates[i]);
    const bar = document.createElementNS(svg.namespaceURI, "rect");
    bar.id = "point" + i;
    bar.setAttribute("x", 175 + 140 * (coordinate(d) - origin));
    bar.setAttribute("y", 60);
    bar.setAttribute("width", 10);
    bar.setAttribute("height", 40 + row.n / 100);
    bar.addEventListener("pointerenter", () => {
      day.textContent = format(d);
      count.textContent = row.n.toLocaleString("en-US");
      instant.textContent = oaaTimestamp(row.instant).toISOString().slice(0,19).replace("T", " ") + " UTC";
    });
    svg.append(bar);
    const tick = document.createElementNS(svg.namespaceURI, "text");
    tick.id = "tick" + i;
    tick.setAttribute("text-anchor", "middle");
    tick.setAttribute("x", 180 + 140 * i);
    tick.setAttribute("y", 240);
    const [year, month, date] = row.day.split("-").map(Number);
    tick.textContent = month + "/" + date + "/" + year;
    svg.append(tick);
  }
}
