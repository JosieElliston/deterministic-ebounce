// A TCP proxy that delays traffic like a network: node tools/netem.js LISTEN_PORT TARGET_HOST:PORT CONFIG.json
//
// For the real game client, whose packets the bot's built-in delays can't reach. Each direction of
// each connection is a FIFO: data is delayed, never reordered, like TCP. CONFIG is re-read when it
// changes, so tools/matrix can switch conditions between cases without restarting the client:
//   { "up": ms, "down": ms, "share": 0-1, "mean": ms,  (that share of chunks gets an exponential extra)
//     "stall_every_s": s, "stall_ms": ms,              (one direction stops, then delivers at once)
//     "step_every_s": s, "step_ms": ms }               (the base delay moves up or down)
'use strict';
const fs = require('fs');
const netlib = require('net');

const [listenPort, target, configPath] = process.argv.slice(2);
const [targetHost, targetPort] = target.split(':');
let cfg = {};
let cfgMtime = 0;
function reload() {
  try {
    const m = fs.statSync(configPath).mtimeMs;
    if (m === cfgMtime) return;
    cfgMtime = m;
    cfg = JSON.parse(fs.readFileSync(configPath, 'utf8'));
    console.log('netem config', JSON.stringify(cfg));
  } catch (e) {
    // keep the last good one
  }
}
reload();
setInterval(reload, 1000);

const now = () => Number(process.hrtime.bigint()) / 1e6;
const expo = (mean) => -mean * Math.log(1 - Math.random());
let stepOffset = 0;
(function step() {
  if (cfg.step_every_s) stepOffset = stepOffset ? 0 : cfg.step_ms || 0;
  else stepOffset = 0;
  setTimeout(step, cfg.step_every_s ? expo(cfg.step_every_s * 1000) : 1000);
})();

class Leg {
  constructor(base, sink) {
    this.base = base;
    this.sink = sink;
    this.queue = [];
    this.last = 0;
    this.stallUntil = 0;
    this.nextStall = 0;
  }
  push(chunk) {
    const t = now();
    if (cfg.stall_every_s) {
      if (!this.nextStall) this.nextStall = t + expo(cfg.stall_every_s * 1000);
      if (t >= this.nextStall) {
        this.stallUntil = t + (cfg.stall_ms || 0);
        this.nextStall = t + expo(cfg.stall_every_s * 1000);
      }
    }
    let at = t + (cfg[this.base] || 0) + stepOffset + (cfg.share && Math.random() < cfg.share ? expo(cfg.mean || 0) : 0);
    at = Math.max(at, this.last, this.stallUntil);
    this.last = at;
    this.queue.push({ at, chunk });
  }
  pump() {
    const t = now();
    while (this.queue.length && this.queue[0].at <= t) this.sink.write(this.queue.shift().chunk);
  }
}

netlib.createServer((client) => {
  client.setNoDelay(true);
  const server = netlib.connect(+targetPort, targetHost);
  server.setNoDelay(true);
  const up = new Leg('up', server);
  const down = new Leg('down', client);
  const timer = setInterval(() => {
    up.pump();
    down.pump();
  }, 1);
  client.on('data', (d) => up.push(d));
  server.on('data', (d) => down.push(d));
  const close = () => {
    clearInterval(timer);
    client.destroy();
    server.destroy();
  };
  client.on('close', close);
  server.on('close', close);
  client.on('error', close);
  server.on('error', close);
}).listen(+listenPort, () => console.log(`netem ${listenPort} -> ${target}`));
