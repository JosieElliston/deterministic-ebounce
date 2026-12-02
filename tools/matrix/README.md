# Test matrix

Runs the plugin on a local Paper 1.21.4 server under many conditions, with scripted clients
(`tools/bot.js`) and the real game client (`tools/client`, Minecraft 26.2 through ViaVersion), and
checks every held glide-off against what the client itself saw. The cases are in
[cases.py](cases.py), one line of "what" each.

## Running it

One-time setup, from the repo root:

```
./gradlew build                          # plugin and testkit jars
(cd tools/client && ./gradlew build)     # the driver mod; the first build downloads Minecraft
python3 tools/matrix/fetch.py            # Via, Grim, Velocity, client mods into cache/
npm install --prefix tools               # minecraft-protocol for the bots
```

It also needs `run/paper.jar` (Paper 1.21.4) and `run/plugins/packetevents-spigot-*.jar`. The
first run copies `run/` into `tools/matrix/server/`.

Then:

```
caffeinate -dims python3 tools/matrix/run.py              # everything but the cheats, about 7.6 h
python3 tools/matrix/run.py --dry                          # list the cases and the total time
python3 tools/matrix/run.py --only clean real --scale 0.3  # a quick look at a few
python3 tools/matrix/run.py --resume tools/matrix/runs/<dir>   # carry on after an interruption
```

- **Keep the laptop plugged in with the lid open.** why? `caffeinate` stops idle sleep, but closing
  the lid still sleeps a laptop without an external display.
- **Leave the game window alone.** The driver mod presses keys and turns the camera itself. A
  click or key press in the window mixes your input into the test.
- **No Microsoft account is needed.** The game runs from Fabric Loom's development launcher in
  offline mode as "Real", against a server with `online-mode=false`. Your own launcher profile
  isn't used or touched.

## Reading the results

`runs/<start time>/report.md` is rewritten after every case. Look first at **Attention**: early or
late holds by the client's own count, plugin and client disagreeing, holds released before
vanilla would have sent them, perfect bounces with the plugin on, and exceptions. Each case's
`off` row is vanilla under the same conditions.

Each `runs/<start time>/<case>/<mode>/` folder keeps the raw files:
- `plugin-events.jsonl`, the plugin's log;
- `truth.jsonl`, the client's records;
- `ticks.csv`, `metrics.jsonl` and `events.jsonl` from the testkit;
- `server.log` and `bot.log`.

## Client mods

These run in the real game client, one set per case. All are public releases from Modrinth for
26.2, except two local builds: undeploy and the elytra-tas logger.

| mod | why it's here |
|---|---|
| Sodium, Lithium, ImmediatelyFast | rendering and game-logic optimizations: change frame timing |
| Krypton | rewrites the client's network pipeline (flushing, compression) |
| Shoulder Surfing Reloaded | camera mod; Grim's wiki lists it as tripping the one-move-per-tick check |
| Flashback | replay recorder that taps the packet stream |
| Freecam | installed, not active |
| undeploy | ends the glide client-side at landing + N; interacts directly with the held flag |
| elytra-tas logger | timing logger; sends its own pings only on allowlisted servers |

ViaFabricPlus isn't included. It lets a 26.2 client speak 1.21.4 natively, but choosing the
protocol needs its GUI or config.

## Cheats: waiting for approval

These are emulated in `tools/bot.js`; no cheat client is downloaded or run. They run only with
`--approved`. Each one is a way a client can be outside the plugin's model. The pass condition is
the same for all: the plugin falls back to vanilla timing, logs why, and never sends a glide-off
earlier than vanilla would.

| case | behavior | expected |
|---|---|---|
| timer-fast, timer-slow | ticks 10% fast or slow | `tick-rate` after 20 s, `noisy` before |
| timer-slight | ticks 1% fast, under the tick-rate check | `noisy`: edges drift 0.5 ms a tick |
| blink | holds all its packets for 500 ms every 10 s | the gap resets the estimates, then `warming-up` |
| extra-tick-ends | an extra tick-end on 5% of ticks | labels shift; `noisy` |
| pong-delay | answers every ping 100 ms late | edges look 2 ticks early, so the plugin thinks it hits when the client sees vanilla's timing. No gain over vanilla, but a wrong "hit" in the log |
| ground-spoof | claims onGround on 5% of airborne ticks | each fake landing ends the glide, as vanilla does |
