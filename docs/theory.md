# Theory

How a server can make the client see a packet on a tick of its choosing, using only what a vanilla
client already does.

## The problem

Gliding is simulated on the client. Only the server ends a glide: it sets the fall-flying bit
(`0x80`) of the player's shared flags (entity data index 0) and sends it. An elytra bounce
("ebounce") lands, jumps on the next tick, and redeploys once the client sees the glide-off.

Two things make bounces nondeterministic.

1. **Perfect bounces.** The server checks the ground once per tick. If the landing move and the
   jump move are handled in the same gap between server ticks, the check never sees the player on
   the ground and the glide survives. With no lag, both moves have to arrive within one gap, which
   is rare. During lag spikes they pile up and it's common.
2. **Glide-off timing.** The client sees the glide-off on whichever of its ticks first drains it
   from the network. The glide-off leaves at a server tick's flush, crosses the network and waits
   for a client frame, and each of those has its own phase. Ping sets two neighboring
   counts (3 or 4 ticks after landing at 30 ms each way), and those phases pick between them at
   random. Players can't learn a consistent redeploy timing.

Elytra racing tolerates a tick or two of extra latency far better than PvP does. That headroom is
what makes the fix below possible.

## Labeling client ticks

Since 1.21.2 the client sends `client_tick_end` at the end of every tick. TCP keeps order, so the
number of tick-ends the server has received before a packet is that packet's **label**:

- a move sent during tick `L` has label `L`;
- the client answers a `ping` (play phase) when it drains its packet queue at the start of a frame,
  before that frame's ticks. A pong with label `L` therefore answers a ping that tick `L` was the
  first to see.

So the server can learn exactly which client tick saw any packet it sends, by sending a ping right
behind it and reading the pong's label. Grim's "transactions" bracket velocity packets the same
way. This plugin goes the other direction: it chooses the tick in advance.

## The edge

Write `e + 50·L` (ms, server time) for the latest send time that tick `L` can see with the fastest
delivery the connection allows. Each tick has one such edge, 50 ms apart, because the client's
tick grid runs at exactly 50 ms on its own clock and drifts only by clock rate, a few ppm.

The plugin probes with pings at random times and gets back pairs `(s, L)`: the send time, and the
first tick that saw it. Delivery can be slower than fastest but never faster, so

- every probe gives `s − 50·L ≤ e`. The maximum over a window, **the edge estimate**, approaches
  `e` from below. A packet sent after `edge + 50·L` can't be seen by tick `L` unless delivery got
  faster than everything in the window.
- the probe missed tick `L−1`, so `s − 50·(L−1)` is a send time that missed. Without noise every
  missed value exceeds every made value. Slow deliveries and late frames make them overlap, and the
  size of the overlap is **the noise**. It is measured at a low quantile of the missed side, so that
  one spike doesn't condemn a connection.
- the lowest missed value above the edge estimate bounds `e` from above. The gap between the two is
  **the bracket**: the true edge lies somewhere inside it. Early in a session, or with few probes
  near the edge, it can be a client frame wide or more.

None of this needs the one-way latency. The probes measure, in server time, exactly the thing being
controlled: which tick sees a packet sent at a given moment.

Half the probes are aimed at the few milliseconds around the predicted edge, where the maximum
sharpens. The other half are spread at random, so the noise estimate covers every phase.

## Holding the glide-off

When the server sends the glide-off for a landing at tick `L`, the plugin picks a target tick
`T = L + D` and:

1. rewrites the outgoing flags so the glide bit stays set. Every other bit goes through untouched,
   so sprinting, sneaking and the rest aren't delayed. Any later flags packet keeps the bit set too,
   until the release. This is what stops a later packet from overtaking the held one;
2. at the release time, sends a flags packet with the bit cleared, then a ping to learn which tick
   saw it.

The release is at `max(ready, edge + bracket + 50·(T−1) + margin)`: the earliest moment tick `T−1`
surely can't see it, or when the server is ready if that's later. Releasing at the earliest moment
leaves the most room for slow delivery, almost the whole 50 ms minus the bracket and the noise. The
top of the bracket is a send time that missed tick `T−1`; the margin, 2 ms plus half the noise,
covers a missed value that was really a slow delivery. If the server is ready only within
`late-slack` (20 ms) of tick `T`'s own edge, the hold counts as late and the packet goes now.

Until 2026-12-02 the release was at `edge + margin`, from the bottom of the bracket. In the simulator
the bracket stayed under a millisecond and that never mattered, but with a real game client one hold
in 47 came a tick early, 2 seconds after warming up (2026-12-02 01:43 EST).

A teleport releases the held glide-off right after itself. A respawn drops it, since the new entity
starts with fresh flags.

## Choosing D

For each move with label `L`, the plugin records when the server would send a glide-off for it.
On Paper 1.21.4 that is the end of the second server tick after the move arrives. The vanilla glide
check runs in the connection tick at the end of a tick, after the entity tracker, so the tracker
sends the flag one tick later. Lateness is that time minus `edge + 50·L`.

The automatic delay is the smallest `D` for which the readiness quantile (98%) plus `late-slack`
fits before tick `L + D`'s edge. It rises at once and falls only after 30 s at the lower value, so a
player's timing doesn't flicker. `D` is fixed for each flight when the player deploys.

Players can ask for more: `/ebounce delay <ticks>` sets a floor on their own `D`. A server can set a
floor for everyone. A low-ping player who prefers how redeploys feel at a higher ping can have that.
Vanilla gives `1 + ⌈(RTT + W + wait)/50⌉`, where `W` is the server's tick work and `wait` (0–50 ms)
is how long the landing waits for a server tick. That's two neighboring values averaging
`2 + (RTT + W)/50`, never fewer than 2. So `/ebounce delay 6` is the rhythm of 75 ms each way, made
fixed.

## Perfect bounces

The plugin notes, on the network thread, the position of each move whose onGround flips to true.
When the server handles a move at that position (`PlayerMoveEvent`), it marks a landing. At the end
of that tick it ends the glide if the player is still gliding. That is where vanilla's own check
would have ended it had it seen the landing, so a caught perfect bounce gets the same timing as a
normal one.

## Failing gracefully

Every path that can't promise a tick sends the glide-off when the server would have, which is
vanilla behavior:

| reason | when |
|---|---|
| `not-landing` | the glide ended for another reason (levitation, elytra broke, ...) |
| `no-tick-end`, `tick-end-stale` | the client sends no tick-ends: before 1.21.2 without ViaBackwards, or a stall |
| `old-client` | the client is older than 1.21.2: its tick-ends, if any, come from ViaBackwards and sit next to its moves rather than at the end of its ticks, so labels are off by up to a tick |
| `tick-rate`, `server-tick-rate` | the client's ticks over the last 20 s average more than 2% off 50 ms (a timer mod), or the server's tick rate isn't 20 or it's frozen or sprinting (`/tick`) |
| `irregular-stream` | for 10 s after a tick with two moves, which vanilla never sends but some mods do |
| `warming-up` | fewer than 24 probes in the window (about 5 s after joining) |
| `noisy` | noise above 20 ms: a jittery connection, a low or uneven frame rate, frame hitches |
| `uncertain` | the bracket is wider than 15 ms: not enough probes near the edge yet |
| `no-delay`, `too-slow` | no readiness data yet, or the delay would exceed 12 ticks |
| `late` | the server was ready too close to the target (server lag, a slow path) |

A gap of more than 400 ms between tick-ends restarts every estimate. A vanilla client that falls
more than 10 ticks behind drops the rest, which shifts its labels against its tick grid.

## What it costs

- 5 small pings a second per player.
- A probe or a release flushes the connection. Any part of the current tick's packets already
  written leaves with it, early. Vanilla clients handle that fine: it is how every packet went out
  before flushes were batched per tick.
- The glide-off reaches the client `D` ticks after landing, chosen per player. With automatic
  delay that is usually the worst case vanilla would have given at random.
