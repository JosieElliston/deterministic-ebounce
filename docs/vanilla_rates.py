"""Base rates for vanilla ebounces in a simple timing model: python3 docs/vanilla_rates.py

Prints the README's vanilla table. The model, all times in ms:

- The client runs ticks every 50 ms on its own clock. A tick runs at the first frame at or after its
  time; a frame first drains the packets that have arrived, then runs its ticks. The landing move
  leaves during tick L's frame, the jump move during tick L+1's.
- Each packet takes the base one-way delay, plus with probability `p` an exponential extra with
  mean `m`. Order is kept: a packet never overtakes the one sent before it on the same leg.
- The server starts a tick every 50 ms; each tick's work takes uniform(W_LO, W_HI). A move that
  arrives is handled before the next tick starts; that tick's player update checks the ground and
  ends the glide, and the next tick's entity tracker sends the flag, flushed when that tick's work
  ends. A bounce is perfect when the landing and the jump arrive before the same tick start.
- The phase is where the client's tick grid sits against the server's. Clock drift sweeps it
  through all 50 ms over minutes to hours, and a hitch or a lag spike moves it at once.

Server lag spikes, which cause most perfect bounces on real servers, are not modeled.
"""
import collections
import math
import random

W_LO, W_HI = 10, 20
PHASES = 100
PER_PHASE = 400


def frame_at(t, frame, frame_offset):
    """First frame start at or after t."""
    return frame_offset + math.ceil((t - frame_offset) / frame - 1e-9) * frame


def one_bounce(rnd, phase, one_way, p, m, fps):
    frame = 1000 / fps
    frame_offset = rnd.uniform(0, frame)
    extra = lambda: rnd.expovariate(1 / m) if m and rnd.random() < p else 0.0
    L = rnd.randrange(1000)
    c = lambda n: phase + 50 * n          # client tick n's time, in server time
    land_sent = frame_at(c(L), frame, frame_offset)
    jump_sent = frame_at(c(L + 1), frame, frame_offset)
    land_at = land_sent + one_way + extra()
    jump_at = max(land_at, jump_sent + one_way + extra())
    n = math.ceil(land_at / 50)          # first server tick starting at or after the landing
    perfect = math.ceil(jump_at / 50) == n
    flush = 50 * (n + 1) + rnd.uniform(W_LO, W_HI)
    seen_at = flush + one_way + extra()
    k = 1
    while frame_at(c(L + k), frame, frame_offset) < seen_at:
        k += 1
    return k, perfect


def scenario(one_way, p, m, fps, seed=1):
    rnd = random.Random(seed)
    session = collections.Counter()
    surprise, perfect_by_phase = [], []
    for i in range(PHASES):
        phase = 50 * i / PHASES
        ks = collections.Counter()
        perfect = 0
        for _ in range(PER_PHASE):
            k, pf = one_bounce(rnd, phase, one_way, p, m, fps)
            if pf:
                perfect += 1
            else:
                ks[k] += 1
        session.update(ks)
        n = sum(ks.values())
        surprise.append(1 - max(ks.values()) / n)
        perfect_by_phase.append(perfect / PER_PHASE)
    total = sum(session.values())
    dist = ", ".join(f"{k}: {100 * v / total:.0f}%" for k, v in sorted(session.items()) if v / total >= 0.005)
    return {
        "dist": dist,
        "avg_surprise": sum(surprise) / PHASES,
        "worst_surprise": max(surprise),
        "avg_perfect": sum(perfect_by_phase) / PHASES,
        "worst_perfect": max(perfect_by_phase),
    }


ROWS = [
    ("LAN, 1 ms each way, steady", 1, 0, 0, 144),
    ("30 ms each way, steady", 30, 0, 0, 144),
    ("30 ms, 10% of packets +3 ms", 30, 0.1, 3, 144),
    ("30 ms, 30% of packets +10 ms", 30, 0.3, 10, 144),
    ("30 ms, 10% +3 ms, 60 fps", 30, 0.1, 3, 60),
    ("30 ms, 10% +3 ms, 30 fps", 30, 0.1, 3, 30),
    ("75 ms, 10% +3 ms", 75, 0.1, 3, 144),
]


def pct(x):
    return f"{100 * x:.0f}%" if x >= 0.005 or x == 0 else "<1%"


if __name__ == "__main__":
    print("| connection | ticks from landing to glide-off, over a session | next bounce differs, average phase "
          "| next bounce differs, worst phase | perfect, average phase | perfect, worst phase |")
    print("|---|---|---|---|---|---|")
    for label, one_way, p, m, fps in ROWS:
        r = scenario(one_way, p, m, fps)
        print(f"| {label} | {r['dist']} | {pct(r['avg_surprise'])} | {pct(r['worst_surprise'])} "
              f"| {pct(r['avg_perfect'])} | {pct(r['worst_perfect'])} |")
