# Test matrix

Runs the plugin on local Paper 1.21.4 servers under many conditions. The clients are scripted ones
(`tools/bot.js`) and real game clients for every version from 1.21.4 through 26.3, which reach
1.21.4 through ViaVersion and carry the driver mod in `tools/client`. Every held glide-off is
checked against what the client itself saw. The cases are in [cases.py](cases.py), with one line
of "what" each.

## Running it

One-time setup, from the repo root:

```
./gradlew build                          # plugin and testkit jars
npm install --prefix tools               # minecraft-protocol for the bots
uv tool install portablemc               # launches the game clients
python3 tools/matrix/fetch.py            # see below; about 30 min the first time
```

`fetch.py` fetches Via, Grim and Velocity. For each game version, it then builds the driver mod,
installs Minecraft with Fabric into `cache/mc`, and downloads the client mods with the mods they
require. It also builds Wurst from source. The runner also needs `run/paper.jar` (Paper 1.21.4)
and `run/plugins/packetevents-spigot-*.jar`. Each slot copies `run/` into
`tools/matrix/server-<slot>/` the first time.

Then:

```
python3 tools/matrix/run.py --dry                          # list the cases and the total time
python3 tools/matrix/run.py                                # everything, on 3 slots
python3 tools/matrix/run.py --group mods --scale 0.3       # a quick look at one group
python3 tools/matrix/run.py --resume tools/matrix/runs/<dir>   # carry on after an interruption
```

- **Cases run side by side.** `--parallel` (default 3) sets how many slots there are. Each slot has
  its own server, ports (25500 + 10·slot and up) and game folder (`cache/games/slot<k>`).
  `--clients` (default 2) caps how many game clients run at once. why? each game client takes
  about 2 GB of heap and a few CPU cores. A slot that would run a third client takes a bot case
  instead.
- **Keep the machine awake** with `caffeinate -dims` or fish's `nosleep`, and watch the run.
  why? a sleeping machine stalls every server at once, and a broken case shows up only in
  `report.md`.
- **Leave the game windows alone.** The driver mod presses keys and turns the camera itself. A
  click or key press in a window mixes your input into the test.
- **No Microsoft account is needed.** portablemc runs each game offline as `Real<slot>`, against
  servers with `online-mode=false`. Your own launcher profile isn't used or touched.

## What's covered, and what isn't

Conditions are crossed only where they could interact with the timing. Server load, network
shapes and frame pacing run with bots on one version. Game versions, mods and cheats each run
once, on a real client, under the default conditions (30 ms each way, light jitter, light server
work), for the short duration (1 min off, 2 min hold). Mods and cheats use 26.2. A run takes about
3 h on 3 slots.

Left out on purpose: crossing load with versions or mods, asymmetric networks, an idle server,
300 fps, AFK frame rates, 100 players, rare extra looks, Velocity with Wi-Fi jitter, and bot
protocol versions that the real clients already cover.

## Reading the results

`runs/<start time>/report.md` is rewritten after every case. Look first at **Attention**. It
lists:
- early or late holds, by the client's own count;
- glide-offs the plugin and the client disagree on;
- holds released before vanilla would have sent them;
- perfect bounces with the plugin on;
- exceptions.

Each case's `off` row is vanilla under the same conditions.

Each `runs/<start time>/<case>/<mode>/` folder keeps the raw files:
- `plugin-events.jsonl`, the plugin's log;
- `truth.jsonl`, the client's records;
- `ticks.csv`, `metrics.jsonl` and `events.jsonl`, from the testkit;
- `server.log`, and `bot.log` or `client.log`.

## Client mods

Each mod case runs one set of mods, from Modrinth for 26.2 (see `MODS` in cases.py), plus two
local builds: undeploy and the elytra-tas logger. The ones that could plausibly matter:

| mod | why it's here |
|---|---|
| Sodium, Iris, Lithium, ImmediatelyFast | change frame and tick timing |
| Krypton | rewrites the client's network pipeline (flushing, compression) |
| Shoulder Surfing Reloaded | camera mod; Grim's wiki lists it as tripping the one-move-per-tick check |
| Do a Barrel Roll | changes elytra flight controls |
| Flashback, ReplayMod | replay recorders that tap the packet stream |
| ViaFabricPlus | client-side protocol translation, installed |
| undeploy | ends the glide client-side at landing + N; interacts directly with the held flag |
| elytra-tas logger | timing logger; sends its own pings only on allowlisted servers |

The rest (minimap, voice chat, No Chat Reports, and so on) are common mods, run once each.
`mod-pack` runs a typical pack all together.

## Cheats

Cheats are out-of-model clients, not attacks: they are an easy-to-find kind of mod that does odd
things. The pass condition is the same for every one: the plugin falls back to vanilla timing,
logs why, and never sends a glide-off earlier than vanilla would. Detecting and reporting them is
a bonus.

Wurst 7.57 for 26.2 runs in a real client, built from its source tag. A case presets its hacks in
`wurst/enabled-hacks.json` and `wurst/settings.json`. why? Wurst handles its own `.` commands in
the chat screen, before the driver mod could send them.

| case | behavior |
|---|---|
| wurst-installed | Wurst with no hacks on |
| wurst-timer-1.1, -2, -0.9 | the client ticks 1.1×, 2× or 0.9× as fast |
| wurst-nofall | spoofs onGround while falling |
| wurst-extraelytra | instant fly, speed and height control |
| wurst-blink | holds movement packets, 20 at a time |
| wurst-antiknockback | ignores knockback |

The bot emulates the cases Wurst doesn't cover, or covers only coarsely:

| case | behavior | expected |
|---|---|---|
| timer-fast | ticks 10% fast | `tick-rate` after 20 s, `noisy` before |
| timer-slight | ticks 1% fast, under the tick-rate check | `noisy`: edges drift 0.5 ms a tick |
| blink | holds all its packets for 500 ms every 10 s | the gap resets the estimates, then `warming-up` |
| extra-tick-ends | an extra tick-end on 5% of ticks | labels shift; `noisy` |
| pong-delay | answers every ping 100 ms late | edges look 2 ticks early and readiness 2 ticks late, so the plugin aims 2 ticks later and logs every hold as early. The client sees the glide-off about a tick later than vanilla, never earlier (2026-12-02 run: 4–5 ticks against vanilla's 3–4) |
| ground-spoof | claims onGround on 5% of airborne ticks | each fake landing ends the glide, as vanilla does |

## Results, 2026-12-02

Run `runs/2026-12-02_0418` (not committed), plugin at commit c7d0817: 89 cases, every version
from 1.21.4 to 26.3, 20 mods and 8 Wurst cheats on 26.2. Counts are by the client's own record,
for holds released as planned:

| clients | holds | on target | early | late |
|---|---|---|---|---|
| real game clients | 3,627 | 99.67% | 9 | 3 |
| bots, honest | 38,985 | 99.90% | 21 | 18 |
| bots: ping delay, fake ground, extra tick-ends, 50 players | 8,199 | 98.24% | 134 | 10 |

- No hold was released before vanilla would have sent the glide-off.
- Every cheat ended in a fallback or in timing no earlier than vanilla's. Wurst Timer at 0.9×,
  1.1× and 2× gives `tick-rate`, and ExtraElytra never lands, so `not-landing`.
- Clients older than 1.21.2 fall back (`old-client`). Before that fallback, 64 of 79 holds for a
  1.21.1 client came a tick late.
- Misses rise with edge noise: 0.1% under 5 ms, 0.6–0.7% from 10 to 20 ms. At 20 ms and above,
  the plugin doesn't hold.

Known gaps in what the matrix measures:
- With undeploy installed, the client ends the glide itself, so its record can't see the server's
  glide-off.
- The bot's network model delays packets one at a time. A ping and a glide-off flushed together
  can reach it in different frames, so the plugin's count and the bot's disagree on bad Wi-Fi.
  Real TCP delivers them together.
