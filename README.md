# deterministic-ebounce

A Paper plugin that makes elytra bounces end the glide on a client tick you can count on.

Without it, a bounce's glide-off reaches the client 3 or 4 ticks after landing at random, depending
on how the server's ticks, the network and the client's frames happen to line up. Sometimes the
glide isn't ended at all, a "perfect" bounce, when the landing and the jump are handled between the
same two server ticks. With it, the glide-off is seen exactly `D` ticks after the landing, where `D`
is the smallest delay the player's connection can promise, or more if the player asks for it.

It needs no client mod. It relies on two things every vanilla client since 1.21.2 does: it sends
`client_tick_end` at the end of every tick, and it answers pings at the start of a frame. Together
these tell the server which client tick sees each packet it sends. [docs/theory.md](docs/theory.md)
explains how that becomes a promise about a future tick, and how each failure falls back to vanilla
behavior.

## Install

- Paper 1.21.4 or newer.
- [PacketEvents](https://github.com/retrooper/packetevents) as a separate plugin; this one doesn't
  shade it, so updating PacketEvents is how it follows new Minecraft versions.
- Clients 1.21.2 or newer get deterministic bounces. Older clients through ViaBackwards get
  synthetic tick-ends, one per move, which works while gliding. Anything else falls back to vanilla
  behavior.

Drop the jar in `plugins/`. `config.yml` starts in `mode: hold`; `observe` measures and logs what
it would do without changing anything, which is a good first step on a live server.

## Commands

- `/ebounce` or `/ebounce status`: whether your bounces are deterministic right now, and if not why
  not; your delay; probe and noise figures; your results.
- `/ebounce delay [auto|ticks]`: your preferred delay, in ticks from landing to the first tick that
  sees the glide-off. `auto` is the smallest your connection allows. A larger number gives the
  redeploy timing of a slower connection, without its randomness; in the model, vanilla gives
  about `2 + RTT/50` ticks.
- Admins (`deterministicebounce.admin`): `/ebounce status <player>`, `/ebounce stats`,
  `/ebounce mode <off|observe|hold>`, `/ebounce reload`.

Each glide-off is logged as a JSON line in `plugins/DeterministicEbounce/events/<date>.jsonl`;
`tools/summarize.py` totals them.

## Results

As of version 0.1.0, 2026-12-01 21:15 EST.

**Simulator** (`src/test/.../Simulation.java`): a client tick grid, client frames, jittery latency
each way, and server ticks in Paper 1.21.4's order. 30 ms each way, 10% of packets delayed by
about 3 ms, 10 minutes per row:

| client | held | on target | automatic D | vanilla, same landings |
|---|---|---|---|---|
| 144 fps | 100% | 100% | 4 | 3: 16, 4: 220 |
| 60 fps | 100% | 100% | 4 | 3: 169, 4: 52 |
| 30 fps | 100% | 97.4% | 4 | 2: 6, 3: 57, 4: 172 |
| 144 fps, prefers D=5 | 100% | 99.6% | 5 | |
| 144 fps, 30% of packets delayed ~10 ms | 100% | 99.2% | 5 | 3: 205, 4: 30, 5: 1 |
| 144 fps, 30% of packets delayed ~30 ms | 62% (rest "noisy") | 92% | 6 | 3–7 |
| 144 fps, frame hitches 1/s | 0% (all "noisy") | | | 1–6 |

**A real server**: Paper 1.21.4 build 232 and PacketEvents 2.14.0. The client was `tools/bot.js`,
which runs the vanilla client loop (frame start drains packets, then that frame's ticks). It adds
30 ms each way, with up to 8 ms more on 30% of packets:

| run | glide-off seen, ticks after landing |
|---|---|
| plugin off | 3: 58, 4: 1, one perfect bounce |
| plugin on | 4: 54 of 54 held; 5 passed while warming up |
| plugin off, landing and jump sent together | 18 of 40 kept the glide; 19 more only ended it at the next landing |
| plugin on, landing and jump sent together | 4: 36 of 36 held, none kept; 4 warming up |
| plugin on, 30 fps | 4: 46 of 46 held; 4 warming up |
| plugin on, up to 60 ms on 30% of packets | 41 of 50 passed as "noisy", 5 of 6 held on target |

Not yet tested: a real game client (only the bot), many players at once, a proxy in front of the
server, and teleports or respawns during a hold.

## Limitations

- **Server lag.** A glide-off made late can't be made earlier. A hold that misses its window goes
  out at once, as vanilla would send it, and is logged as `late`.
- **Connection noise.** Delivery jitter or frame-time variation above about 30 ms makes the plugin
  stand down for that player. A proxy that batches packets shows up the same way.
- **Low frame rates.** The client drains packets once per frame, which blurs the edge by a frame.
  30 fps still works in the model, at a lower hit rate.
- **Only the glide-off.** Boosters, damage and other server reactions have the same timing problem
  and could use the same mechanism. That isn't built yet.
- **Folia** isn't supported.

## Building and testing

```
./gradlew build                                   # plugin jar in build/libs, runs the simulator
./gradlew test --tests '*SweepTest' -Dsweep=1     # margin and slack sweep across scenarios
```

To run the bot against a local server, see the header of [tools/bot.js](tools/bot.js). It needs
`minecraft-protocol` from npm, and a server with `online-mode=false`, `allow-flight=true` and a flat
world.

## Prior work

- [Grim](https://github.com/GrimAnticheat/Grim) brackets server packets between pings to learn which
  client tick applied them ("transactions"). Its `TickTimer` check is the at-most-one-move-per-tick
  rule used here, and its wiki lists mods that break it.
- ViaBackwards 5.12 sends synthetic tick-ends for clients older than 1.21.2.
