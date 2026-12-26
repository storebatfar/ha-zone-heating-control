let CFG = null;
let lastBeat = 0;
let cycleStart = {};

function uptime() { return Shelly.getComponentStatus("sys").uptime; }

function zhcReload() {
  Shelly.call("KVS.Get", { key: "zhc_cfg" }, function (res) {
    CFG = res && res.value ? JSON.parse(res.value) : null;
  });
}

function zhcBeat() {
  lastBeat = uptime();
  cycleStart = {};
}

function tick() {
  if (!CFG || CFG.stand_down || CFG.outputs.length === 0) return;
  let t = uptime();
  if (t - lastBeat < CFG.timeout_s) return;
  for (let i = 0; i < CFG.outputs.length; i++) {
    let o = CFG.outputs[i];
    let start = cycleStart[o.id];
    if (start !== undefined && t - start < o.cycle) continue;
    cycleStart[o.id] = t;
    let openS = Math.round(o.cycle * CFG.share / 100);
    if (openS > 0) Shelly.call("Switch.Set", { id: o.id, on: o.on, toggle_after: openS });
  }
}

// Boot counts as last contact, so after a power cut the timeout runs from boot.
zhcBeat();
zhcReload();
Timer.set(30000, true, tick);
