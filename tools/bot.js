// Scripted clients that bounce, for testing the plugin end to end without a game client.
//
// Each bot copies the vanilla client loop that the plugin depends on: packets that arrive are
// queued, and each frame first drains the queue (answering pings there, as the vanilla client does
// on its main thread), then runs every tick whose time has come on its own 50 ms grid (at most 10
// per frame, dropping the rest, as vanilla does). Each tick sends one move and, from 1.21.2, a
// tick-end. The bot climbs, glides down to the floor of a flat world along a circle, lands, jumps on
// the next tick, and records which tick first saw the server's glide-off. Moves are scripted, not
// physics, so the server needs allow-flight (the testkit plugin sets it) and no movement anticheat.
//
// Usage: node tools/bot.js CONFIG.json     (NODE_PATH must reach minecraft-protocol)
//
// CONFIG, every key optional:
//   host, port, version ("1.21.4"), name ("Bot"), count (1), stagger_ms (300), duration_s (300),
//   truth (path for JSON lines: one per landing, then one summary per bot),
//   net:    { up, down: one-way ms; share, mean: that share of packets gets an exponential extra
//             delay with that mean; stall_every_s, stall_ms: now and then one direction stops,
//             then delivers everything at once, like a TCP retransmit; step_every_s, step_ms: the
//             base delay moves up or down by step_ms, like a route change }
//   frames: { fps (144), jitter_ms (sd of frame time), hitch_every_s, hitch_ms, afk (true: 144 fps,
//             then 30 after 60 s and 10 after 10 min, like vanilla's inactivity limit) }
//   clock:  { drift_ppm: the tick grid runs this much slow (negative: fast) against the server }
//   perfect_share: share of landings whose move waits and leaves with the jump's, like a hitch
//   reconnect_every_s
//   mods:   behavior that some legitimate client mods have, outside the plugin's model:
//           { extra_look_share: share of ticks with an extra rotation packet (camera mods),
//             no_tick_end: never send tick-ends (an old client without ViaBackwards),
//             pong_on_arrival: answer pings when they arrive instead of at a frame (network mods) }
//   cheats: behavior of cheat clients; tools/matrix runs these only in the "cheats" group:
//           { timer: tick length multiplier (0.9 is 11% fast), blink_every_s, blink_ms: hold every
//             outbound packet, then send them at once, extra_tick_end_share, pong_delay_ms,
//             ground_spoof_share: share of airborne ticks that claim onGround }
'use strict';
const fs = require('fs');
const mc = require('minecraft-protocol');

const cfg = JSON.parse(fs.readFileSync(process.argv[2] || '/dev/stdin', 'utf8'));
const net = cfg.net || {};
const frames = cfg.frames || {};
const mods = cfg.mods || {};
const cheats = cfg.cheats || {};
const VERSION = cfg.version || '1.21.4';
const COUNT = cfg.count || 1;
const DURATION = (cfg.duration_s || 300) * 1000;
const TICK = 50 * (1 + ((cfg.clock || {}).drift_ppm || 0) * 1e-6) * (cheats.timer || 1);

const md = require('minecraft-data')(VERSION);
const has = (name) => !!md.protocol.play.toServer.types['packet_' + name];
const HAS_TICK_END = has('tick_end') && !mods.no_tick_end;
const HAS_LOADED = has('player_loaded');
const FLAGS = JSON.stringify(md.protocol.play.toServer.types.packet_position).includes('MovementFlags');

const now = () => Number(process.hrtime.bigint()) / 1e6;
const t0 = now();
const epoch = () => Date.now();
const expo = (mean) => -mean * Math.log(1 - Math.random());
const gauss = () => Math.sqrt(-2 * Math.log(1 - Math.random())) * Math.cos(2 * Math.PI * Math.random());

const truth = cfg.truth ? fs.createWriteStream(cfg.truth, { flags: 'a' }) : null;
const record = (o) => {
  if (truth) truth.write(JSON.stringify(o) + '\n');
};

// Network conditions shared by all bots in this process, as on one machine's connection.
let stepOffset = 0;
if (net.step_every_s) {
  const step = () => {
    stepOffset = stepOffset ? 0 : net.step_ms;
    setTimeout(step, expo(net.step_every_s * 1000));
  };
  setTimeout(step, expo(net.step_every_s * 1000));
}

class Leg {
  // One direction of a connection: FIFO, never reordered, like TCP.
  constructor(base, deliver) {
    this.base = base;
    this.deliver = deliver;
    this.queue = [];
    this.last = 0;
    this.stallUntil = 0;
  }
  push(item) {
    let at = now() + this.base + stepOffset + (net.share && Math.random() < net.share ? expo(net.mean || 0) : 0);
    at = Math.max(at, this.last, this.stallUntil);
    this.last = at;
    this.queue.push({ at, item });
  }
  stall(ms) {
    this.stallUntil = now() + ms;
    for (const q of this.queue) q.at = Math.max(q.at, this.stallUntil);
    this.last = Math.max(this.last, this.stallUntil);
  }
  pump() {
    const t = now();
    while (this.queue.length && this.queue[0].at <= t) this.deliver(this.queue.shift().item);
  }
}

// One 1 ms timer pumps every bot's delay queues. why? a timer per bot was 50k callbacks a
// second with 50 bots, enough to make the bots themselves late.
const pumping = new Set();
setInterval(() => {
  for (const b of pumping) {
    b.up.pump();
    b.down.pump();
  }
}, 1);

class Bot {
  constructor(name) {
    this.name = name;
    this.stats = { landings: 0, seen: {}, kept: 0, dropped: 0, disconnects: 0, kicks: [], errors: 0 };
    this.connect();
  }

  connect() {
    this.entityId = -1;
    this.pos = null;
    this.gliding = false;
    this.started = false;
    this.tick = 0;
    this.phase = 'climb';
    this.waitingFor = -1;
    this.waitingSince = 0;
    this.blinkUntil = 0;
    this.angle = Math.random() * 2 * Math.PI;
    this.client = mc.createClient({
      host: cfg.host || '127.0.0.1', port: cfg.port || 25599, username: this.name, version: VERSION, auth: 'offline',
    });
    this.up = new Leg(net.up || 0, ({ name, data }) => {
      try {
        this.client.write(name, data);
      } catch (e) {
        this.stats.errors++;
      }
    });
    this.inbox = [];
    this.down = new Leg(net.down || 0, (p) => this.arrive(p));
    this.client.on('packet', (data, meta) => {
      if (meta.state === 'play') this.down.push({ data, meta });
    });
    this.client.on('error', (e) => {
      this.stats.errors++;
      console.log(`${this.name} error ${e.message}`);
    });
    this.client.on('end', (reason) => {
      if (this.closing) return;
      this.stats.disconnects++;
      console.log(`${this.name} disconnected: ${reason}`);
      this.stop();
      setTimeout(() => !this.done && this.connect(), 3000);
    });
    this.timers = [];
    pumping.add(this);
    this.scheduleFrame();
    if (cfg.reconnect_every_s) {
      this.timers.push(setTimeout(() => this.reconnect(), cfg.reconnect_every_s * 1000 * (0.5 + Math.random())));
    }
    if (cheats.blink_every_s) this.scheduleBlink();
  }

  stop() {
    pumping.delete(this);
    for (const t of this.timers) {
      clearInterval(t);
      clearTimeout(t);
    }
    clearTimeout(this.frameTimer);
    if (this.waitingFor >= 0) this.stats.dropped++;
    this.waitingFor = -1;
  }

  reconnect() {
    console.log(`${this.name} reconnecting`);
    this.closing = true;
    this.stop();
    this.client.end('reconnect');
    setTimeout(() => {
      this.closing = false;
      if (!this.done) this.connect();
    }, 2000);
  }

  scheduleBlink() {
    this.timers.push(setTimeout(() => {
      this.blinkUntil = now() + cheats.blink_ms;
      this.up.stall(cheats.blink_ms);
      this.scheduleBlink();
    }, expo(cheats.blink_every_s * 1000)));
  }

  send(name, data) {
    this.up.push({ name, data });
  }

  // A packet reached the client's socket. The game handles it at the next frame.
  arrive(p) {
    if (p.meta.name === 'ping' && mods.pong_on_arrival) {
      this.send('pong', { id: p.data.id });
      return;
    }
    this.inbox.push(p);
  }

  fps() {
    if (!frames.afk) return frames.fps || 144;
    const idle = now() - t0;
    return idle > 600_000 ? 10 : idle > 60_000 ? 30 : 144;
  }

  scheduleFrame() {
    let ms = 1000 / this.fps() + (frames.jitter_ms ? frames.jitter_ms * gauss() : 0);
    if (frames.hitch_every_s && Math.random() < ms / (frames.hitch_every_s * 1000)) ms += frames.hitch_ms;
    this.frameTimer = setTimeout(() => {
      this.frame();
      this.scheduleFrame();
    }, Math.max(1, ms));
  }

  handle({ data, meta }) {
    switch (meta.name) {
      case 'login':
        this.entityId = data.entityId;
        break;
      case 'respawn':
        if (this.waitingFor >= 0) this.stats.dropped++;
        this.waitingFor = -1;
        this.phase = 'climb';
        break;
      case 'ping':
        if (cheats.pong_delay_ms) setTimeout(() => this.send('pong', { id: data.id }), cheats.pong_delay_ms);
        else this.send('pong', { id: data.id });
        break;
      case 'position': {
        this.pos = { x: data.x, y: data.y, z: data.z };
        this.send('teleport_confirm', { teleportId: data.teleportId });
        this.move(false, true);
        if (!this.started) {
          this.started = true;
          if (HAS_LOADED) this.send('player_loaded', {});
          this.grid0 = now() + 100;
          this.floor = this.pos.y;
          this.center = { x: this.pos.x - 40 * Math.cos(this.angle), z: this.pos.z - 40 * Math.sin(this.angle) };
        }
        break;
      }
      case 'entity_metadata': {
        if (data.entityId !== this.entityId) break;
        for (const m of data.metadata) {
          if (m.key !== 0) continue;
          const g = (m.value & 0x80) !== 0;
          if (this.gliding && !g && this.waitingFor >= 0) {
            // Drained before tick `tick`, so that tick is the first to see it.
            const delta = this.tick - this.waitingFor;
            this.stats.seen[delta] = (this.stats.seen[delta] || 0) + 1;
            record({ t: this.waitingSince, bot: this.name, landing: this.waitingFor, seen: this.tick, delta });
            this.waitingFor = -1;
          }
          this.gliding = g;
        }
        break;
      }
      case 'kick_disconnect':
      case 'disconnect':
        this.stats.kicks.push(JSON.stringify(data).slice(0, 200));
        break;
    }
  }

  move(onGround, extra) {
    const flags = FLAGS ? { flags: { onGround, hasHorizontalCollision: false } } : { onGround };
    this.send('position', { x: this.pos.x, y: this.pos.y, z: this.pos.z, ...flags });
    if (extra) return;
  }

  runTick() {
    const p = this.pos;
    let onGround = false;
    if (this.phase === 'climb') {
      p.y = Math.min(p.y + 0.5, this.floor + 5);
      // At the top, wait for the glide-off before redeploying: at high ping it comes after the
      // climb. why? a redeploy first would look like a perfect bounce. 40 ticks with none is one.
      const waiting = this.waitingFor >= 0 && this.tick - this.waitingFor < 40;
      if (p.y >= this.floor + 5 && !waiting) {
        this.phase = 'glide';
        if (this.waitingFor >= 0) {
          // The server never ended the glide (a perfect bounce). The redeploy would end it now: the
          // server treats START_FALL_FLYING while gliding as a toggle.
          this.stats.kept++;
          record({ t: this.waitingSince, bot: this.name, landing: this.waitingFor, kept: true });
          this.waitingFor = -1;
        }
        this.send('entity_action', { entityId: this.entityId, actionId: 'start_fall_flying', jumpBoost: 0 });
      }
    } else if (this.phase === 'glide') {
      this.angle += 1 / 40;
      p.x = this.center.x + 40 * Math.cos(this.angle);
      p.z = this.center.z + 40 * Math.sin(this.angle);
      p.y = Math.max(this.floor, p.y - 0.5);
      if (p.y <= this.floor) {
        onGround = true;
        if (this.gliding) {
          if (this.waitingFor >= 0) {
            this.stats.kept++;
            record({ t: this.waitingSince, bot: this.name, landing: this.waitingFor, kept: true });
          }
          this.stats.landings++;
          this.waitingFor = this.tick;
          this.waitingSince = epoch();
        }
        this.phase = 'jump';
      }
    } else {
      p.y += 0.42;
      this.phase = 'climb';
    }
    if (!onGround && cheats.ground_spoof_share && Math.random() < cheats.ground_spoof_share) onGround = true;
    this.move(onGround);
    if (mods.extra_look_share && Math.random() < mods.extra_look_share) {
      const look = FLAGS ? { flags: { onGround, hasHorizontalCollision: false } } : { onGround };
      this.send('look', { yaw: (this.angle * 180) / Math.PI, pitch: 0, ...look });
    }
    if (HAS_TICK_END) {
      this.send('tick_end', {});
      if (cheats.extra_tick_end_share && Math.random() < cheats.extra_tick_end_share) this.send('tick_end', {});
    }
    this.tick++;
  }

  frame() {
    const t = now();
    while (this.inbox.length) this.handle(this.inbox.shift());
    if (!this.started || this.pos === null) return;
    let ran = 0;
    while (this.grid0 + this.tick * TICK <= t && ran < 10) {
      this.runTick();
      ran++;
      if (this.phase === 'jump' && this.grid0 + this.tick * TICK > t && cfg.perfect_share
          && Math.random() < cfg.perfect_share) {
        // The landing tick's move waits for the next tick, so both leave in one frame.
        this.runTick();
        ran++;
      }
    }
    if (this.grid0 + this.tick * TICK <= t) {
      // Vanilla drops the ticks it couldn't run; the grid moves on.
      this.grid0 = t - this.tick * TICK;
    }
  }

  finish() {
    this.done = true;
    this.closing = true;
    this.stop();
    record({ summary: true, bot: this.name, version: VERSION, ...this.stats });
    console.log(`RESULT ${this.name} landings ${this.stats.landings} seen ${JSON.stringify(this.stats.seen)} `
      + `kept ${this.stats.kept} dropped ${this.stats.dropped} disconnects ${this.stats.disconnects}`);
    try {
      this.client.end('done');
    } catch (e) {
      // already closed
    }
  }
}

const bots = [];
for (let i = 0; i < COUNT; i++) {
  const name = COUNT === 1 ? cfg.name || 'Bot' : `${cfg.name || 'Bot'}${i}`;
  setTimeout(() => bots.push(new Bot(name)), i * (cfg.stagger_ms ?? 300));
}
setTimeout(() => {
  for (const b of bots) b.finish();
  if (truth) truth.end();
  setTimeout(() => process.exit(0), 500);
}, DURATION);
