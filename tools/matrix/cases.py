"""The test matrix: every case tools/matrix/run.py knows.

A case is a dict:

- name, group: what it's called and which group it belongs to (run.py --group).
- what: one line on what it checks.
- minutes: how long each mode runs (default DEFAULT_MINUTES), or a dict per mode.
- modes: which plugin modes to run, in order (default ["off", "hold"]): "off" gives vanilla's
  behavior on the same conditions, "hold" the plugin's.
- bots: a tools/bot.js config, without host, port, duration and truth, which run.py fills in.
- real: a dict for the real game client (tools/client): net (tools/netem.js config), fps,
  inactivity, mods (names from cache/mods).
- server: testkit settings (see testkit's Testkit.java), plugins (names from cache/plugins),
  velocity (true: clients connect through a Velocity proxy), compression (threshold, -1 off),
  ebounce (overrides for the plugin's config.yml).
- approve: True for cases that wait for the user's approval (cheats); run.py skips them unless
  --approved is given.

Unless a case says otherwise, a bot runs at 144 fps with 30 ms each way and 10% of packets about
3 ms late, like the README's tables, and the server does 10-20 ms of work per tick.
"""

DEFAULT_MINUTES = {"off": 2, "hold": 3}
NET = {"up": 30, "down": 30, "share": 0.1, "mean": 3}
WORK = {"work-min-ms": 10, "work-max-ms": 20}


def bot(**kw):
    b = {"net": dict(NET), "frames": {"fps": 144}}
    for k, v in kw.items():
        if k in ("net", "frames") and isinstance(v, dict):
            b[k] = {**b[k], **v}
        else:
            b[k] = v
    return b


def server(**kw):
    return {"testkit": {**WORK, **kw.pop("testkit", {})}, **kw}


CASES = [
    # ---- baseline ----
    dict(name="clean", group="baseline", what="the README's conditions", bots=bot(), server=server()),
    dict(name="observe", group="baseline", modes=["observe"], minutes={"observe": 3},
         what="observe mode: the plugin's measurement of every glide-off against the client's", bots=bot(),
         server=server()),
    dict(name="lan", group="baseline", what="1 ms each way, steady",
         bots=bot(net={"up": 1, "down": 1, "share": 0}), server=server()),
    dict(name="ping-75", group="baseline", what="75 ms each way", bots=bot(net={"up": 75, "down": 75}), server=server()),
    dict(name="ping-150", group="baseline", what="150 ms each way", bots=bot(net={"up": 150, "down": 150}), server=server()),
    dict(name="asymmetric", group="baseline", what="10 ms up, 80 ms down",
         bots=bot(net={"up": 10, "down": 80}), server=server()),
    dict(name="idle-server", group="baseline", what="a server with almost no tick work",
         bots=bot(), server=server(testkit={"work-min-ms": 0, "work-max-ms": 1})),

    # ---- network ----
    dict(name="wifi", group="network", what="30% of packets about 10 ms late",
         bots=bot(net={"share": 0.3, "mean": 10}), server=server()),
    dict(name="bad-wifi", group="network", what="30% of packets about 30 ms late (expect noisy)",
         bots=bot(net={"share": 0.3, "mean": 30}), server=server()),
    dict(name="stalls", group="network", what="a 300 ms stall in one direction every 30 s, like a TCP retransmit",
         bots=bot(net={"stall_every_s": 30, "stall_ms": 300}), server=server()),
    dict(name="route-step", group="network", what="the base delay steps by 25 ms every 60 s",
         bots=bot(net={"step_every_s": 60, "step_ms": 25}), server=server()),
    dict(name="phase-sweep", group="network", what="client clock 200 ppm slow: every phase in about 4 min",
         minutes={"off": 4, "hold": 5}, bots=bot(clock={"drift_ppm": 200}), server=server()),
    dict(name="compression-off", group="network", what="no compression", bots=bot(),
         server=server(compression=-1)),

    # ---- client frames ----
    dict(name="fps-300", group="frames", what="300 fps", bots=bot(frames={"fps": 300}), server=server()),
    dict(name="fps-60", group="frames", what="60 fps, steady like vsync", bots=bot(frames={"fps": 60, "jitter_ms": 0.2}),
         server=server()),
    dict(name="fps-30", group="frames", what="30 fps", bots=bot(frames={"fps": 30}), server=server()),
    dict(name="fps-20", group="frames", what="20 fps", bots=bot(frames={"fps": 20}), server=server()),
    dict(name="frame-jitter", group="frames", what="144 fps with 4 ms of frame-time noise",
         bots=bot(frames={"jitter_ms": 4}), server=server()),
    dict(name="hitches", group="frames", what="a 150 ms hitch every 10 s", bots=bot(frames={"hitch_every_s": 10, "hitch_ms": 150}),
         server=server()),
    dict(name="big-hitches", group="frames", what="a 700 ms hitch (more than 10 ticks) every 30 s",
         bots=bot(frames={"hitch_every_s": 30, "hitch_ms": 700}), server=server()),
    dict(name="perfect-hitches", group="frames", what="30% of landings leave with their jump, as in a hitch",
         bots=bot(perfect_share=0.3), server=server()),
    dict(name="afk-fps", group="frames", what="vanilla's AFK frame limit: 30 fps after 1 min, 10 after 10 min",
         minutes={"off": 3, "hold": 13}, bots=bot(frames={"afk": True}), server=server()),

    # ---- server ----
    dict(name="busy-server", group="server", what="30-45 ms of work per tick", bots=bot(),
         server=server(testkit={"work-min-ms": 30, "work-max-ms": 45})),
    dict(name="overloaded", group="server", what="55-65 ms per tick: below 20 TPS", bots=bot(),
         server=server(testkit={"work-min-ms": 55, "work-max-ms": 65})),
    dict(name="spikes", group="server", what="a 300 ms tick every 20 s", bots=bot(),
         server=server(testkit={"spike-every-s": 20, "spike-ms": 300})),
    dict(name="big-spikes", group="server", what="a 2 s tick every 90 s", bots=bot(),
         server=server(testkit={"spike-every-s": 90, "spike-ms": 2000})),
    dict(name="tick-command", group="server", what="/tick rate 10, freeze, sprint, and back",
         minutes={"off": 4, "hold": 4}, bots=bot(),
         server=server(testkit={"schedule": ["40 tick rate 10", "80 tick rate 20", "110 tick freeze",
                                             "120 tick unfreeze", "150 tick sprint 400", "200 tick rate 20"]})),

    # ---- gameplay ----
    dict(name="chaos", group="gameplay",
         what="every 5 s per player: teleport, death, glowing, levitation, boost, elytra break, gamemode, reload, freeze",
         minutes={"off": 3, "hold": 5}, bots=bot(count=4),
         server=server(testkit={"chaos-every-s": 5, "chaos-kinds": [
             "teleport", "kill", "glow", "levitate", "boost", "elytra-break", "gamemode", "reload", "freeze",
             "stop-gliding"]})),
    dict(name="teleports", group="gameplay", what="a teleport every 2 s per player (many land during a hold)",
         bots=bot(count=4), server=server(testkit={"chaos-every-s": 2, "chaos-kinds": ["teleport"]})),
    dict(name="glow", group="gameplay", what="another plugin flips the glowing flag every 2 s (same flags byte)",
         bots=bot(count=4), server=server(testkit={"chaos-every-s": 2, "chaos-kinds": ["glow"]})),
    dict(name="reconnects", group="gameplay", what="each bot reconnects about every minute",
         minutes={"off": 3, "hold": 4}, bots=bot(count=4, reconnect_every_s=60), server=server()),

    # ---- versions ----
    dict(name="v1.20.4", group="versions", what="a 1.20.4 client through ViaBackwards (synthetic tick-ends)",
         bots=bot(version="1.20.4"), server=server(plugins=["viaversion", "viabackwards"])),
    dict(name="v1.21.1", group="versions", what="a 1.21.1 client through ViaBackwards",
         bots=bot(version="1.21.1"), server=server(plugins=["viaversion", "viabackwards"])),
    dict(name="v1.21.4-via", group="versions", what="the server's own version with Via installed",
         bots=bot(), server=server(plugins=["viaversion", "viabackwards"])),
    dict(name="v1.21.5", group="versions", what="a 1.21.5 client through ViaVersion",
         bots=bot(version="1.21.5"), server=server(plugins=["viaversion", "viabackwards"])),
    dict(name="v1.21.11", group="versions", what="a 1.21.11 client through ViaVersion",
         bots=bot(version="1.21.11"), server=server(plugins=["viaversion", "viabackwards"])),
    dict(name="v26.1", group="versions", what="a 26.1 client through ViaVersion",
         bots=bot(version="26.1"), server=server(plugins=["viaversion", "viabackwards"])),

    # ---- proxy and scale ----
    dict(name="velocity", group="proxy", what="through a Velocity proxy", bots=bot(), server=server(velocity=True)),
    dict(name="velocity-wifi", group="proxy", what="through Velocity, 30% of packets about 10 ms late",
         bots=bot(net={"share": 0.3, "mean": 10}), server=server(velocity=True)),
    dict(name="players-50", group="scale", what="50 bots at once", bots=bot(count=50, stagger_ms=200), server=server()),
    dict(name="players-100", group="scale", what="100 bots at once", bots=bot(count=100, stagger_ms=150), server=server()),

    # ---- mods, emulated: legitimate behavior outside the model ----
    dict(name="extra-looks", group="mods", what="an extra rotation packet on 30% of ticks, like camera mods",
         bots=bot(mods={"extra_look_share": 0.3}), server=server()),
    dict(name="rare-extra-looks", group="mods", what="an extra rotation packet on 1% of ticks",
         bots=bot(mods={"extra_look_share": 0.01}), server=server()),
    dict(name="no-tick-end", group="mods", what="a 1.21.4 client that sends no tick-ends",
         bots=bot(mods={"no_tick_end": True}), server=server()),
    dict(name="pong-on-arrival", group="mods", what="pings answered as they arrive, not at a frame",
         bots=bot(mods={"pong_on_arrival": True}), server=server()),

    # ---- cheats, emulated: run only with --approved ----
    dict(name="timer-fast", group="cheats", approve=True, what="ticks 10% fast (timer)",
         bots=bot(cheats={"timer": 0.9}), server=server()),
    dict(name="timer-slight", group="cheats", approve=True, what="ticks 1% fast, under the tick-rate check",
         bots=bot(cheats={"timer": 0.99}), server=server()),
    dict(name="timer-slow", group="cheats", approve=True, what="ticks 10% slow", bots=bot(cheats={"timer": 1.1}),
         server=server()),
    dict(name="blink", group="cheats", approve=True, what="holds all outbound packets 500 ms, every 10 s",
         bots=bot(cheats={"blink_every_s": 10, "blink_ms": 500}), server=server()),
    dict(name="extra-tick-ends", group="cheats", approve=True, what="an extra tick-end on 5% of ticks",
         bots=bot(cheats={"extra_tick_end_share": 0.05}), server=server()),
    dict(name="pong-delay", group="cheats", approve=True, what="answers every ping 100 ms late (ping spoofing)",
         bots=bot(cheats={"pong_delay_ms": 100}), server=server()),
    dict(name="ground-spoof", group="cheats", approve=True, what="claims onGround on 5% of airborne ticks",
         bots=bot(cheats={"ground_spoof_share": 0.05}), server=server()),

    # ---- the real game client (26.2, through ViaVersion) ----
    dict(name="real", group="real", what="the game client, 30 ms each way", real={"net": dict(NET), "fps": 144},
         server=server(plugins=["viaversion", "viabackwards"])),
    dict(name="real-30fps", group="real", what="the game client at 30 fps", real={"net": dict(NET), "fps": 30},
         server=server(plugins=["viaversion", "viabackwards"])),
    dict(name="real-wifi", group="real", what="the game client, 30% of packets about 10 ms late",
         real={"net": {**NET, "share": 0.3, "mean": 10}, "fps": 144},
         server=server(plugins=["viaversion", "viabackwards"])),
    dict(name="real-afk", group="real", what="the game client with the AFK frame limit",
         minutes={"off": 3, "hold": 13}, real={"net": dict(NET), "fps": 144, "inactivity": "afk"},
         server=server(plugins=["viaversion", "viabackwards"])),
    dict(name="real-perf-mods", group="real", what="Sodium, Lithium, ImmediatelyFast",
         real={"net": dict(NET), "fps": 144, "mods": ["sodium", "lithium", "immediatelyfast"]},
         server=server(plugins=["viaversion", "viabackwards"])),
    dict(name="real-krypton", group="real", what="Krypton, which changes the client's network pipeline",
         real={"net": dict(NET), "fps": 144, "mods": ["krypton"]}, server=server(plugins=["viaversion", "viabackwards"])),
    dict(name="real-shoulder-surfing", group="real", what="Shoulder Surfing Reloaded (trips Grim's TickTimer)",
         real={"net": dict(NET), "fps": 144, "mods": ["shoulder-surfing"]},
         server=server(plugins=["viaversion", "viabackwards"])),
    dict(name="real-flashback", group="real", what="Flashback, a replay recorder",
         real={"net": dict(NET), "fps": 144, "mods": ["flashback"]}, server=server(plugins=["viaversion", "viabackwards"])),
    dict(name="real-freecam", group="real", what="Freecam installed (not active)",
         real={"net": dict(NET), "fps": 144, "mods": ["freecam"]}, server=server(plugins=["viaversion", "viabackwards"])),
    dict(name="real-undeploy", group="real", what="undeploy, which ends the glide client-side at landing + N",
         real={"net": dict(NET), "fps": 144, "mods": ["undeploy"]}, server=server(plugins=["viaversion", "viabackwards"])),
    dict(name="real-elytra-tas", group="real", what="the elytra-tas logger",
         real={"net": dict(NET), "fps": 144, "mods": ["elytra-tas", "yacl", "modmenu"]},
         server=server(plugins=["viaversion", "viabackwards"])),
    dict(name="real-grim", group="real", what="Grim on the server",
         real={"net": dict(NET), "fps": 144}, server=server(plugins=["viaversion", "viabackwards", "grim"])),
    dict(name="real-velocity", group="real", what="the game client through Velocity",
         real={"net": dict(NET), "fps": 144}, server=server(plugins=["viaversion", "viabackwards"], velocity=True)),

    # ---- soak: last, long ----
    dict(name="soak", group="soak", what="one hour, 10 bots, light chaos: memory and state over time",
         modes=["hold"], minutes={"hold": 60}, bots=bot(count=10, net={"share": 0.2, "mean": 5}),
         server=server(testkit={"chaos-every-s": 60, "chaos-kinds": ["teleport", "kill", "reload", "glow"]})),
]


def minutes(case, mode):
    m = case.get("minutes", DEFAULT_MINUTES)
    return m[mode] if isinstance(m, dict) else m
