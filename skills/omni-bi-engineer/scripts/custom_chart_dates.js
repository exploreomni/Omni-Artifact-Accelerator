// Embedded in first-party Omni chart modules. Calendar dates and instants have distinct semantics.
function oaaCalendarDate(value) {
  if (value === null || value === undefined) return null;
  let day;
  if (typeof value === "string") {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
    day = new Date(value + "T00:00:00.000Z");
    if (!Number.isFinite(day.getTime()) || day.toISOString().slice(0, 10) !== value) return null;
  } else {
    if (Number.isSafeInteger(value)) day = new Date(value);
    else {
      try { day = new Date(Date.prototype.getTime.call(value)); }
      catch { return null; }
    }
    if (!Number.isFinite(day.getTime()) || day.getTime() % 86400000 !== 0) return null;
  }
  const local = new Date(2000, 0, 1);
  local.setFullYear(day.getUTCFullYear(), day.getUTCMonth(), day.getUTCDate());
  local.setHours(0, 0, 0, 0);
  if (local.getFullYear() !== day.getUTCFullYear() || local.getMonth() !== day.getUTCMonth() ||
      local.getDate() !== day.getUTCDate() || local.getHours() !== 0) return null;
  return local;
}

function oaaTimestamp(value) {
  let instant;
  if (typeof value === "string") {
    if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})$/.test(value)) return null;
    const datePart = value.slice(0, 10);
    const midnight = new Date(datePart + "T00:00:00Z");
    if (!Number.isFinite(midnight.getTime()) || midnight.toISOString().slice(0, 10) !== datePart) return null;
    instant = new Date(value);
  } else if (Number.isSafeInteger(value)) instant = new Date(value);
  else {
    try { instant = new Date(Date.prototype.getTime.call(value)); }
    catch { return null; }
  }
  return Number.isFinite(instant.getTime()) ? instant : null;
}

function oaaTimestampLabel(value, zone) {
  const instant = oaaTimestamp(value);
  if (!instant || typeof zone !== "string" || zone === "") return null;
  return new Intl.DateTimeFormat("en-US", {timeZone: zone, year: "numeric", month: "2-digit",
    day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
    timeZoneName: "short"}).format(instant);
}
