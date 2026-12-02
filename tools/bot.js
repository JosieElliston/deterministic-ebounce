// A scripted 1.21.4 client that bounces, for testing the plugin end to end without a game client.
//
// It copies the vanilla client loop that the plugin depends on: packets that arrive are queued, and
// each frame first drains the queue (answering pings there, as the vanilla client does on its main
// thread), then runs every tick whose time has come on a fixed 50 ms grid. Each tick sends one move
// and a tick-end. It glides, lands on the floor of a flat world, jumps on the next tick, and records
// which tick first saw the server's glide-off.
//
// Setup (online-mode=false, allow-flight=true, a flat world; the bot takes its spawn height as the
// floor), from the server console:
//   item replace entity Bot armor.chest with elytra
//   effect give Bot resistance infinite 255 true
//
// Run: NODE_PATH=<dir with minecraft-protocol>/node_modules node tools/bot.js
// Env: HOST, PORT, NAME, BOUNCES (default 40), FRAME_MS (7), UP_MS and DOWN_MS (one-way delay, 0),
//      JITTER_MS (extra delay on a share of packets, 0), JITTER_SHARE (0.3),
//      PERFECT=1 to send each landing and its jump in the same frame, like a frame hitch does.
'use strict';
const mc = require('minecraft-protocol');

const env = (k, d) => (process.env[k] === undefined ? d : process.env[k]);
const HOST = env('HOST', '127.0.0.1');
const PORT = +env('PORT', 25599);
const NAME = env('NAME', 'Bot');
const BOUNCES = +env('BOUNCES', 40);
const FRAME_MS = +env('FRAME_MS', 7);
const UP_MS = +env('UP_MS', 0);
const DOWN_MS = +env('DOWN_MS', 0);
const JITTER_MS = +env('JITTER_MS', 0);
const JITTER_SHARE = +env('JITTER_SHARE', 0.3);
const PERFECT = env('PERFECT', '0') === '1';

const now = () => Number(process.hrtime.bigint()) / 1e6;
const delay = (base) => base + (JITTER_MS > 0 && Math.random() < JITTER_SHARE ? Math.random() * JITTER_MS : 0);

const client = mc.createClient({ host: HOST, port: PORT, username: NAME, version: '1.21.4', auth: 'offline' });

// One-way delays that keep order, like TCP: one FIFO each way, drained by a 1 ms pump. (Separate
// setTimeout calls can fire out of order within a millisecond, which reorders moves and tick-ends.)
const outbox = [];
let lastUp = 0;
function send(name, data) {
  const at = Math.max(now() + delay(UP_MS), lastUp);
  lastUp = at;
  outbox.push({ at, name, data });
  pump();
}
function pump() {
  const t = now();
  while (outbox.length && outbox[0].at <= t) {
    const { name, data } = outbox.shift();
    client.write(name, data);
  }
}
setInterval(pump, 1);
let lastDown = 0;
const inbox = [];
client.on('packet', (data, meta) => {
  if (meta.state !== 'play') return;
  const at = Math.max(now() + delay(DOWN_MS), lastDown);
  lastDown = at;
  inbox.push({ at, data, meta });
});

let entityId = -1;
let pos = null;
let gliding = false; // as the server last said
let grid0 = 0;
let tick = 0; // label of the next tick to run
let started = false;

let FLOOR = 0; // the spawn height, taken as the ground
// Phases: 'climb' (rise to FLOOR+5), 'glide' (fall at 0.5/tick to the floor), 'jump'.
let phase = 'climb';
let landingTick = -1;
let waitingFor = -1; // landing tick whose glide-off we haven't seen yet
const results = [];
let kept = 0;

function handle({ data, meta }) {
  switch (meta.name) {
    case 'login':
      entityId = data.entityId;
      break;
    case 'ping':
      send('pong', { id: data.id });
      break;
    case 'position': {
      pos = { x: data.x, y: data.y, z: data.z };
      send('teleport_confirm', { teleportId: data.teleportId });
      send('position_look', { x: pos.x, y: pos.y, z: pos.z, yaw: 0, pitch: 0, flags: { onGround: false } });
      if (!started) {
        started = true;
        send('player_loaded', {});
        grid0 = now() + 100;
        FLOOR = pos.y;
        console.log(`spawned at ${pos.x.toFixed(1)} ${pos.y.toFixed(1)} ${pos.z.toFixed(1)}, entity ${entityId}`);
      }
      break;
    }
    case 'entity_metadata': {
      if (data.entityId !== entityId) break;
      for (const m of data.metadata) {
        if (m.key !== 0) continue;
        const g = (m.value & 0x80) !== 0;
        if (gliding && !g && waitingFor >= 0) {
          // Drained before tick `tick`, so that tick is the first to see it.
          results.push(tick - waitingFor);
          console.log(`landing at tick ${waitingFor}: glide-off seen by tick ${tick} (+${tick - waitingFor})`);
          waitingFor = -1;
        }
        gliding = g;
      }
      break;
    }
    case 'kick_disconnect':
    case 'disconnect':
      console.log('disconnected', JSON.stringify(data));
      break;
  }
}

function move(onGround) {
  send('position', { x: pos.x, y: pos.y, z: pos.z, flags: { onGround } });
}

function runTick() {
  if (phase === 'climb') {
    pos.y += 0.5;
    if (pos.y >= FLOOR + 5) {
      phase = 'glide';
      send('entity_action', { entityId, actionId: 'start_fall_flying', jumpBoost: 0 });
    }
    move(false);
  } else if (phase === 'glide') {
    pos.x += 1;
    pos.y = Math.max(FLOOR, pos.y - 0.5);
    if (pos.y === FLOOR) {
      if (waitingFor >= 0) {
        kept++;
        console.log(`landing at tick ${waitingFor}: glide kept (perfect bounce)`);
      }
      landingTick = tick;
      waitingFor = tick;
      phase = 'jump';
      move(true);
    } else {
      move(false);
    }
  } else {
    pos.y += 0.42;
    phase = 'climb';
    move(false);
  }
  send('tick_end', {});
  tick++;
}

function frame() {
  const t = now();
  while (inbox.length && inbox[0].at <= t) handle(inbox.shift());
  if (!started || pos === null) return;
  let ran = 0;
  while (grid0 + tick * 50 <= t && ran < 10) {
    // PERFECT: a landing tick's move waits for the next tick, so both leave in one frame.
    runTick();
    ran++;
    if (PERFECT && phase === 'jump' && grid0 + tick * 50 > t) {
      // Pretend the frame hitched until the next tick was due.
      runTick();
      ran++;
    }
  }
  if (results.length + kept >= BOUNCES && waitingFor < 0) finish();
}

function finish() {
  const hist = {};
  for (const d of results) hist[d] = (hist[d] || 0) + 1;
  console.log(`RESULT bounces ${results.length + kept} delays ${JSON.stringify(hist)} kept ${kept}`);
  client.end();
  process.exit(0);
}

client.on('error', (e) => console.log('error', e.message));
client.on('end', () => {
  console.log('connection ended');
  process.exit(results.length ? 0 : 1);
});
setInterval(frame, FRAME_MS);
setTimeout(() => {
  console.log('timeout');
  finish();
}, 300_000);
