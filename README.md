# deterministic-ebounce

A Paper plugin that makes an elytra bounce end the glide a fixed number of client ticks after the
landing, every time.

## Why

An elytra bounce ("ebounce") lands, jumps on the next tick, and redeploys. Gliding is simulated on
the client, but only the server ends a glide: it sees the landing, clears the glide bit in the
player's flags, and sends the flags back. The redeploy only works once the client has seen that
packet. So the rhythm of a bounce, the number of ticks from landing to the first tick that can
redeploy, is set by when the glide-off arrives.

In vanilla that number is random. Ping sets which two counts are possible: at 30 ms each way
it's 3 or 4, at 75 ms it's 5 or 6. Which of the two a bounce gets depends on how the server's
ticks, the network and the client's frames happen to line up. Now and then the glide isn't ended at all (a "perfect" bounce). Players can't learn a
rhythm that keeps changing under them.

This plugin's goal is one thing: **the first client tick that sees the glide-off is exactly `D`
ticks after the landing tick**, where `D` is a per-player number. Everything else about the game is
left as vanilla has it.

## Vanilla timing

![At 30 ms each way, the same bounce seen 3 or 4 ticks after landing](docs/vanilla.svg)

Follow a landing that the client sends during tick `L`:

1. It takes the up delay to reach the server.
2. It waits for the next server tick to start. That tick checks the ground and ends the glide. This
   wait is anywhere from 0 to 50 ms, depending on the phase.
3. The flag goes out at the end of the *following* tick, after its work `W`. On Paper 1.21.4 the
   glide check runs after the entity tracker, so the tracker sends the flag one tick later.
4. It takes the down delay to reach the client, then waits for the next client tick, which drains it
   at the start of a frame.

That makes the glide-off take `1 + ⌈(RTT + W + wait)/50⌉` ticks from the landing, plus up to a
frame. The wait is anywhere from 0 to 50 ms, so the count takes one of two neighboring values and
averages `2 + (RTT + W)/50`. It can never be 0 or 1: the server can't react before the landing
arrives, and the flag leaves a tick after the check. Even on a LAN it is 2 or 3.

Which of the two values you get depends on two boundaries:

- **Server:** whether the landing arrives just before or just after a server tick starts.
- **Client:** whether the glide-off arrives just before or just after a client tick drains its
  packets.

Near either boundary, a millisecond of jitter or a slightly slower tick decides. The phase, meaning
where the client's tick grid sits against the server's, sets how close the boundaries are. Clock
drift moves the phase through all 50 ms over minutes to hours, and a hitch or a lag spike moves it
at once. So over a session a player gets both values.

### Base rates

These come from a timing model, [docs/vanilla_rates.py](docs/vanilla_rates.py). It assumes server
ticks with uniform(10, 20) ms of work, regular client frames at 144 fps unless a row says otherwise,
and a delay of the given base each way. A row's "+3 ms" or "+10 ms" is an exponential extra delay
with that mean, on the given share of packets. Server lag spikes are not modeled, though on real
servers they cause most perfect bounces.

The columns:

- **Over a session:** the share of each count when the phase is spread evenly, which is what a long
  session sees.
- **Phase, average or worst:** the phase held fixed, which is what a player sees over a few minutes.
- **Differs from usual:** how often a bounce's count isn't the most common one at that phase.
- **Perfect:** how often the glide survives the landing.

| connection | ticks from landing to glide-off, over a session | differs from usual, average phase | differs from usual, worst phase | perfect, average phase | perfect, worst phase |
|---|---|---|---|---|---|
| LAN, 1 ms each way, steady | 2: 68%, 3: 32% | 9% | 50% | 2% | 25% |
| 30 ms each way, steady | 3: 51%, 4: 49% | 8% | 46% | 2% | 23% |
| 30 ms, 10% of packets +3 ms | 3: 50%, 4: 50% | 9% | 50% | 3% | 24% |
| 30 ms, 30% of packets +10 ms | 3: 42%, 4: 58%, 5: 1% | 14% | 47% | 6% | 29% |
| 30 ms, 10% +3 ms, 60 fps | 3: 49%, 4: 51% | 18% | 50% | 1% | 3% |
| 30 ms, 10% +3 ms, 30 fps | 3: 58%, 4: 42% | 26% | 49% | 17% | 51% |
| 75 ms, 10% +3 ms | 5: 71%, 6: 29% | 9% | 50% | 3% | 23% |

Three things stand out:

- **A steady connection isn't enough.** Even with no jitter, the variation in the server's tick work
  makes about 1 bounce in 12 differ at an average phase. At the worst phase it's a coin flip.
- **Frame rate drives perfect bounces.** A client tick runs at the first frame after its time, so
  the landing and the jump can leave less than 50 ms apart. At 144 fps that's up to 7 ms closer.
  At 30 fps the frames alternate between gaps of 33 and 67 ms, so the landing and the jump land in
  the same server tick far more often. In the model, 60 fps divides 50 ms evenly and so rarely
  makes perfect bounces. Real frame times aren't that regular.
- **Ping shifts the count, not the randomness.** 75 ms each way gives 5 or 6 instead of 3 or 4,
  just as unpredictably.

## What the plugin does

![How the plugin times the glide-off](docs/plugin.svg)

**Labeling client ticks.** Since 1.21.2 the client sends `client_tick_end` at the end of every tick,
so the server can number the client's ticks. TCP keeps order, so a packet's label is the number of
tick-ends that came before it.

**Probing.** About 5 times a second the plugin sends a ping. The client answers a ping when it
drains its packets at the start of a frame, so the label of the reply names the first tick that saw
the ping. From these pairs of send time and tick, the plugin finds the **edge** of each tick: the
latest send time that tick can still see. Edges are 50 ms apart.

**Holding.** When the server ends the glide, the plugin keeps the glide bit set in the outgoing
flags and lets the other bits through. At the target tick's previous edge it sends the flags with
the bit cleared. Released there, the glide-off has almost a full tick of room for a slow delivery
and still reaches the target tick.

**Catching perfect bounces.** When the server handles a landing move, the plugin ends the glide at
the end of that tick. That's where vanilla's own check would have ended it, had the jump not come
first.

[docs/theory.md](docs/theory.md) has the details: the estimators, the margins, and how the delay is
chosen.

## Expected behavior

This is the contract that the tests and the logs check.

1. **Landing.** A landing is a move with `onGround` going from false to true while the server has
   the player gliding. It belongs to the client tick `L` that sent it.
2. **Target.** When the plugin holds a glide-off, the first client tick that sees it is `L + D`. A
   hold is logged as `hit` when the following ping confirms that tick, and `early` or `late`
   otherwise.
3. **Choosing `D`.** `D` is the largest of three values:
   - **auto:** the smallest delay for which, at 98% of recent moves, the server is ready at least
     20 ms before the target tick's edge;
   - **the player's preference**, set with `/ebounce delay`;
   - **the server's floor**, set in `config.yml`.

   `D` is fixed when the player deploys and holds for the whole flight.
4. **How auto moves.** Auto rises at once and falls only after 30 s at the lower value. It measures
   the current phase, so it matches vanilla's count at that phase. At a phase where moves straddle
   a server tick start, vanilla gives two counts and auto takes the larger. why? the 98% has to
   cover the late moves too. Auto is one more again when vanilla's glide-off would reach the client
   within about 20 ms before a tick. As the phase drifts, auto can
   move by a tick between flights. A player who wants one number for good sets it.
5. **Nothing else waits.** Only the glide bit is held. Sprinting, sneaking and every other packet
   go out when vanilla sends them.
6. **Every landing ends the glide.** This holds in every mode except `off`. With
   `end-glide-on-landing: true`, a perfect bounce no longer happens: the glide ends at the end of
   the server tick that handled the landing.
7. **Otherwise, vanilla.** When the plugin can't promise the target tick, it sends the glide-off
   exactly when vanilla would, and logs why: an old client, a mod sending extra moves, warming up, a
   noisy connection, a client or server not ticking every 50 ms, or a server that was ready too
   late. `/ebounce` shows the current reason.
8. **Interruptions.** A teleport releases a held glide-off immediately after the teleport. A respawn
   or a return to the configuration phase drops the hold.
9. **Cost.** About 5 small pings a second per player. Each probe and each release flushes the
   connection.

Under the conditions of the base-rate table, the simulator expects these results:

| client | held | on target | automatic D | vanilla, same landings |
|---|---|---|---|---|
| 144 fps | 100% | 100% | 4 | 3: 16, 4: 220 |
| 60 fps | 100% | 100% | 4 | 3: 169, 4: 52 |
| 30 fps | 95% (rest "noisy") | 98.7% | 4 | 2: 5, 3: 57, 4: 173 |
| 144 fps, prefers D=5 | 100% | 99.6% | 5 | |
| 144 fps, 30% of packets delayed ~10 ms | 100% | 99.2% | 5 | 3: 205, 4: 30, 5: 1 |
| 144 fps, 30% of packets delayed ~30 ms | 30% (rest "noisy") | 97% | 6 | 3–6 |
| 144 fps, frame hitches 1/s | 0% (all "noisy") | | | 1–6 |

The simulator setup was 30 ms each way with 10% of packets delayed by about 3 ms, 10 minutes per
row. Source: [Simulation.java](src/test/java/deterministicebounce/core/Simulation.java), as of version
0.1.0, 2026-12-02 07:35 EST (20 ms noise limit). Each row is a single phase, which is why the vanilla column leans to one
value.

## Install

- Paper 1.21.4 or newer.
- [PacketEvents](https://github.com/retrooper/packetevents) as a separate plugin. This one doesn't
  shade it, so updating PacketEvents is how it follows new Minecraft versions.
- **Clients:**
  - 1.21.2 or newer: deterministic bounces.
  - Older, through ViaBackwards: vanilla behavior (`old-client`). ViaBackwards makes up the
    tick-ends these clients don't send, but a packet off the real tick boundary, so the tick
    counts would be off by one.
  - Anything else: vanilla behavior.

Drop the jar in `plugins/`. `config.yml` starts in `mode: hold`. On a live server, start with
`observe`, which measures and logs what the plugin would do without changing anything.

## Commands

- `/ebounce` or `/ebounce status`: whether your bounces are deterministic right now, and if not, why
  not. It also shows your delay, the probe and noise figures, and your results.
- `/ebounce delay [auto|ticks]`: your `D`, in ticks from the landing to the first tick that sees the
  glide-off. `auto` is the smallest your connection allows. A larger number gives the rhythm of a
  slower connection without its randomness. For example, vanilla at 75 ms each way gives 5 or 6, so
  `/ebounce delay 6` is that rhythm, every time.
- **Admins** (`deterministicebounce.admin`): `/ebounce status <player>`, `/ebounce stats`,
  `/ebounce mode <off|observe|hold>`, `/ebounce reload`.

Each glide-off is logged as a JSON line in `plugins/DeterministicEbounce/events/<date>.jsonl`.
`tools/summarize.py` totals them.

## Results on a real server

As of version 0.1.0, 2026-12-01 21:15 EST. The server ran Paper 1.21.4 build 232 with PacketEvents
2.14.0. The client was `tools/bot.js`, which runs the vanilla client loop: each frame drains its
packets first, then runs that frame's ticks. The bot added 30 ms each way, plus up to 8 ms more on
30% of packets.

| run | glide-off seen, ticks after landing |
|---|---|
| plugin off | 3: 58, 4: 1, plus one perfect bounce |
| plugin on | 4: 54 of 54 held; 5 passed while warming up |
| plugin off, landing and jump sent together | 18 of 40 kept the glide; 19 more only ended it at the next landing |
| plugin on, landing and jump sent together | 4: 36 of 36 held, none kept the glide; 4 warming up |
| plugin on, 30 fps | 4: 46 of 46 held; 4 warming up |
| plugin on, up to 60 ms on 30% of packets | 41 of 50 passed as "noisy"; 5 of 6 held on target |

Not yet tested:

- a real game client (only the bot so far);
- many players at once;
- a proxy in front of the server;
- teleports or respawns during a hold.

## Limitations

- **Server lag.** A glide-off that's ready late can't be made earlier. A hold that misses its window
  goes out at once, as vanilla would send it, and is logged as `late`.
- **Connection noise.** Delivery jitter or frame-time variation above about 30 ms makes the plugin
  stand down for that player. A proxy that batches packets looks the same.
- **Low frame rates.** The client drains packets once per frame, which blurs the edge by up to a
  frame. In the model, 30 fps still works, at a lower hit rate.
- **Only the glide-off.** Boosters, damage and other server reactions have the same timing problem
  and could use the same mechanism, but that isn't built.
- **Folia** isn't supported.

## Building and testing

```
./gradlew build                                   # plugin jar in build/libs, runs the simulator
./gradlew test --tests '*SweepTest' -Dsweep=1     # margin and slack sweep across scenarios
python3 docs/vanilla_rates.py                     # the vanilla base-rate table
python3 docs/figures.py                           # redraws docs/*.svg
```

[tools/matrix](tools/matrix/README.md) runs the plugin against a local server under many
conditions, with scripted clients and the real game client: network, frame rates, server load,
`/tick`, teleports and deaths, client versions through Via, Velocity, Grim, client mods. It checks
every held glide-off against the client's own count.

## Prior work

- [Grim](https://github.com/GrimAnticheat/Grim) brackets server packets between pings to learn which
  client tick applied them ("transactions"). Its `TickTimer` check is the at-most-one-move-per-tick
  rule used here, and its wiki lists mods that break it.
- ViaBackwards 5.12 sends synthetic tick-ends for clients older than 1.21.2.
- [elytra-tas](https://github.com/JosieElliston/elytra-tas) documents vanilla glide and tick timing, including the
  perfect-bounce cases; the figures here follow its style.
