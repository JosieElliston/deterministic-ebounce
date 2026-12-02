"""The test matrix: every case tools/matrix/run.py knows.

A case is a dict:

- name, group: what it's called and which group it belongs to (run.py --group).
- what: one line on what it checks.
- minutes: how long each mode runs (default DEFAULT_MINUTES), or a dict per mode.
- modes: which plugin modes to run, in order (default ["off", "hold"]): "off" gives vanilla's
  behavior on the same conditions, "hold" the plugin's.
- bots: a tools/bot.js config, without host, port, duration and truth, which run.py fills in.
- real: the real game client, a production Fabric client started with portablemc and driven by
  the tools/client mod: version, net (a tools/netem.js config), fps, inactivity, mods (names in
  MODS or LOCAL_MODS), files (path in the game folder -> JSON, e.g. a mod's config), chat (lines
  the driver sends after joining).
- server: testkit settings (see testkit's Testkit.java), plugins (names from cache/plugins),
  velocity (true: clients connect through a Velocity proxy), compression (threshold, -1 off),
  ebounce (overrides for the plugin's config.yml).
- approve: True for cases that wait for the user's approval; run.py skips them unless --approved.

Unless a case says otherwise, a bot runs at 144 fps with 30 ms each way and 10% of packets about
3 ms late, like the README's tables, and the server does 10-20 ms of work per tick. Server load
and network conditions are varied only with the scripted client on the server's own version;
versions, mods and cheats are each tried once, under the default conditions.
"""
from pathlib import Path

DEFAULT_MINUTES = {"off": 2, "hold": 3}
SHORT = {"off": 1, "hold": 2}  # cells that only ask "does it still work": versions, mods, cheats
NET = {"up": 30, "down": 30, "share": 0.1, "mean": 3}
WORK = {"work-min-ms": 10, "work-max-ms": 20}
VIA = ["viaversion", "viabackwards"]

# Every release from the server's own version to the newest, as of 2026-12-02.
VERSIONS = ["1.21.4", "1.21.5", "1.21.6", "1.21.7", "1.21.8", "1.21.9", "1.21.10", "1.21.11",
            "26.1", "26.1.1", "26.1.2", "26.2", "26.3"]
MOD_VERSION = "26.2"  # mods and cheats are tried on this one

# Client mods by short name -> Modrinth slug, fetched for the case's version with the mods they
# require.
MODS = {
    "sodium": "sodium", "lithium": "lithium", "immediatelyfast": "immediatelyfast", "krypton": "krypton",
    "shoulder-surfing": "shoulder-surfing-reloaded", "flashback": "flashback", "freecam": "freecam",
    "iris": "iris", "entityculling": "entityculling", "ferritecore": "ferrite-core", "modernfix": "modernfix",
    "do-a-barrel-roll": "do-a-barrel-roll", "replaymod": "replaymod", "xaeros-minimap": "xaeros-minimap",
    "voice-chat": "simple-voice-chat", "no-chat-reports": "no-chat-reports", "viafabricplus": "viafabricplus",
    "appleskin": "appleskin", "zoomify": "zoomify", "yacl": "yacl", "modmenu": "modmenu",
}
# Built locally: name -> (game version, jar). fetch.py builds Wurst from its source tag.
LOCAL_MODS = {
    "undeploy": ("26.2", "~/programming_local/undeploy/build/libs/undeploy-0.1.0.jar"),
    "elytra-tas": ("26.2", "~/programming_local/elytra-tas/mod/build/libs/elytra-tas-0.5.4.jar"),
    "wurst": ("26.2", str(Path(__file__).resolve().parent / "cache/src/wurst-26.2/build/libs/Wurst-Client-v7.57-MC26.2.jar")),
}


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


def real(version=MOD_VERSION, **kw):
    return {"version": version, "net": dict(NET), "fps": 144, **kw}


def mod_case(name, mods, what, **kw):
    return dict(name=f"mod-{name}", group="mods", what=what, minutes=SHORT, real=real(mods=mods, **kw),
                server=server(plugins=VIA))


def wurst_case(name, hacks, settings, what):
    files = {"wurst/enabled-hacks.json": hacks, "wurst/settings.json": settings}
    return dict(name=f"wurst-{name}", group="cheats", what=what, minutes=SHORT,
                real=real(mods=["wurst"], files=files), server=server(plugins=VIA))


CASES = [
    # ---- baseline (bots on 1.21.4) ----
    dict(name="clean", group="baseline", what="the README's conditions", bots=bot(), server=server()),
    dict(name="observe", group="baseline", modes=["observe"], minutes={"observe": 3},
         what="observe mode: the plugin's measurement of every glide-off against the client's", bots=bot(),
         server=server()),
    dict(name="lan", group="baseline", what="1 ms each way, steady",
         bots=bot(net={"up": 1, "down": 1, "share": 0}), server=server()),
    dict(name="ping-75", group="baseline", what="75 ms each way", bots=bot(net={"up": 75, "down": 75}), server=server()),
    dict(name="ping-150", group="baseline", what="150 ms each way", bots=bot(net={"up": 150, "down": 150}), server=server()),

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
    dict(name="compression-off", group="network", what="no compression", bots=bot(), server=server(compression=-1)),

    # ---- client frames ----
    dict(name="fps-60", group="frames", what="60 fps, steady like vsync", bots=bot(frames={"fps": 60, "jitter_ms": 0.2}),
         server=server()),
    dict(name="fps-30", group="frames", what="30 fps", bots=bot(frames={"fps": 30}), server=server()),
    dict(name="fps-20", group="frames", what="20 fps", bots=bot(frames={"fps": 20}), server=server()),
    dict(name="frame-jitter", group="frames", what="144 fps with 4 ms of frame-time noise",
         bots=bot(frames={"jitter_ms": 4}), server=server()),
    dict(name="hitches", group="frames", what="a 150 ms hitch every 10 s",
         bots=bot(frames={"hitch_every_s": 10, "hitch_ms": 150}), server=server()),
    dict(name="big-hitches", group="frames", what="a 700 ms hitch (more than 10 ticks) every 30 s",
         bots=bot(frames={"hitch_every_s": 30, "hitch_ms": 700}), server=server()),
    dict(name="perfect-hitches", group="frames", what="30% of landings leave with their jump, as in a hitch",
         bots=bot(perfect_share=0.3), server=server()),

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
    dict(name="real-chaos", group="gameplay", what="the game client with teleports, deaths, glowing and elytra breaks",
         minutes={"off": 2, "hold": 4}, real=real(),
         server=server(plugins=VIA, testkit={"chaos-every-s": 8, "chaos-kinds": [
             "teleport", "kill", "glow", "levitate", "boost", "elytra-break", "reload"]})),

    # ---- proxy, scale, older clients (bots) ----
    dict(name="velocity", group="proxy", what="through a Velocity proxy", bots=bot(), server=server(velocity=True)),
    dict(name="real-velocity", group="proxy", what="the game client through Velocity", minutes=SHORT, real=real(),
         server=server(plugins=VIA, velocity=True)),
    dict(name="players-50", group="scale", what="50 bots at once", bots=bot(count=50, stagger_ms=200), server=server()),
    dict(name="v1.20.4", group="versions", what="a 1.20.4 client through ViaBackwards (synthetic tick-ends)",
         minutes=SHORT, bots=bot(version="1.20.4"), server=server(plugins=VIA)),
    dict(name="v1.21.1", group="versions", what="a 1.21.1 client through ViaBackwards", minutes=SHORT,
         bots=bot(version="1.21.1"), server=server(plugins=VIA)),

    # ---- the real game client on every version from 1.21.4 ----
    *[dict(name=f"real-{v}", group="versions", what=f"the {v} game client" + (" through ViaVersion" if v != "1.21.4" else ""),
           minutes=SHORT, real=real(version=v), server=server(plugins=VIA)) for v in VERSIONS],
    dict(name="real-30fps", group="frames", what="the game client at 30 fps", minutes=SHORT, real=real(fps=30),
         server=server(plugins=VIA)),
    dict(name="real-wifi", group="network", what="the game client, 30% of packets about 10 ms late",
         minutes=SHORT, real=real(net={**NET, "share": 0.3, "mean": 10}), server=server(plugins=VIA)),
    dict(name="real-afk", group="frames", what="the game client with the AFK frame limit (30 fps after 1 min, 10 after 10)",
         minutes={"off": 2, "hold": 13}, real=real(inactivity="afk"), server=server(plugins=VIA)),
    dict(name="real-grim", group="proxy", what="Grim on the server", minutes=SHORT, real=real(),
         server=server(plugins=VIA + ["grim"])),

    # ---- client mods, one at a time, then together ----
    mod_case("sodium", ["sodium"], "Sodium (rendering)"),
    mod_case("iris", ["iris", "sodium"], "Iris shaders loader, with Sodium"),
    mod_case("lithium", ["lithium"], "Lithium (game logic)"),
    mod_case("immediatelyfast", ["immediatelyfast"], "ImmediatelyFast (rendering)"),
    mod_case("entityculling", ["entityculling"], "Entity Culling"),
    mod_case("ferritecore", ["ferritecore"], "FerriteCore (memory)"),
    # ModernFix: no release for 26.2 as of 2026-12-02 02:45 EST.
    mod_case("krypton", ["krypton"], "Krypton: rewrites the client's network pipeline"),
    mod_case("shoulder-surfing", ["shoulder-surfing"], "Shoulder Surfing Reloaded (trips Grim's TickTimer)"),
    mod_case("do-a-barrel-roll", ["do-a-barrel-roll", "yacl"],  # Modrinth omits its YACL dependency
             "Do a Barrel Roll: changes elytra flight controls"),
    mod_case("freecam", ["freecam"], "Freecam, installed, not active"),
    mod_case("zoomify", ["zoomify"], "Zoomify"),
    mod_case("flashback", ["flashback"], "Flashback, a replay recorder"),
    mod_case("replaymod", ["replaymod"], "ReplayMod, a replay recorder"),
    mod_case("xaeros-minimap", ["xaeros-minimap"], "Xaero's Minimap"),
    mod_case("voice-chat", ["voice-chat"], "Simple Voice Chat (client only)"),
    mod_case("no-chat-reports", ["no-chat-reports"], "No Chat Reports: changes chat packets"),
    mod_case("appleskin", ["appleskin"], "AppleSkin"),
    mod_case("viafabricplus", ["viafabricplus"], "ViaFabricPlus installed (client-side protocol translation)"),
    mod_case("undeploy", ["undeploy"], "undeploy: ends the glide client-side at landing + 4",
             files={"config/undeploy.json": {"enabled": True, "ticks": 4, "servers": ["127.0.0.1"]}}),
    mod_case("elytra-tas", ["elytra-tas", "yacl", "modmenu"], "the elytra-tas logger"),
    mod_case("pack", ["sodium", "iris", "lithium", "immediatelyfast", "entityculling", "ferritecore",
                      "krypton", "xaeros-minimap", "appleskin", "zoomify", "no-chat-reports", "modmenu"],
             "a typical performance pack, all together"),

    # ---- client mod behaviors the bot emulates ----
    dict(name="extra-looks", group="mods", what="bot: an extra rotation packet on 30% of ticks, like camera mods",
         minutes=SHORT, bots=bot(mods={"extra_look_share": 0.3}), server=server()),
    dict(name="no-tick-end", group="mods", what="bot: a 1.21.4 client that sends no tick-ends",
         minutes=SHORT, bots=bot(mods={"no_tick_end": True}), server=server()),
    dict(name="pong-on-arrival", group="mods", what="bot: pings answered as they arrive, not at a frame",
         minutes=SHORT, bots=bot(mods={"pong_on_arrival": True}), server=server()),

    # ---- cheats: Wurst 7.57 for 26.2, built from source, with hacks preset in its config ----
    wurst_case("installed", [], {}, "Wurst installed, no hacks on"),
    wurst_case("timer-1.1", ["Timer"], {"Timer": {"Speed": 1.1}}, "Wurst Timer at 1.1x"),
    wurst_case("timer-2", ["Timer"], {"Timer": {"Speed": 2.0}}, "Wurst Timer at 2x (its default)"),
    wurst_case("timer-0.9", ["Timer"], {"Timer": {"Speed": 0.9}}, "Wurst Timer at 0.9x"),
    wurst_case("nofall", ["NoFall"], {}, "Wurst NoFall: spoofs onGround while falling"),
    wurst_case("extraelytra", ["ExtraElytra"], {}, "Wurst ExtraElytra: instant fly, speed and height control"),
    wurst_case("blink", ["Blink"], {"Blink": {"Limit": 20}}, "Wurst Blink: holds movement packets, 20 at a time"),
    wurst_case("antiknockback", ["AntiKnockback"], {}, "Wurst AntiKnockback"),
    # ---- cheats the bot emulates ----
    dict(name="timer-fast", group="cheats", what="bot: ticks 10% fast", minutes=SHORT, bots=bot(cheats={"timer": 0.9}),
         server=server()),
    dict(name="timer-slight", group="cheats", what="bot: ticks 1% fast, under the tick-rate check", minutes=SHORT,
         bots=bot(cheats={"timer": 0.99}), server=server()),
    dict(name="blink", group="cheats", what="bot: holds all outbound packets 500 ms, every 10 s", minutes=SHORT,
         bots=bot(cheats={"blink_every_s": 10, "blink_ms": 500}), server=server()),
    dict(name="extra-tick-ends", group="cheats", what="bot: an extra tick-end on 5% of ticks", minutes=SHORT,
         bots=bot(cheats={"extra_tick_end_share": 0.05}), server=server()),
    dict(name="pong-delay", group="cheats", what="bot: answers every ping 100 ms late (ping spoofing)", minutes=SHORT,
         bots=bot(cheats={"pong_delay_ms": 100}), server=server()),
    dict(name="ground-spoof", group="cheats", what="bot: claims onGround on 5% of airborne ticks", minutes=SHORT,
         bots=bot(cheats={"ground_spoof_share": 0.05}), server=server()),

    # ---- soak: long ----
    dict(name="soak", group="soak", what="one hour, 10 bots, light chaos: memory and state over time",
         modes=["hold"], minutes={"hold": 60}, bots=bot(count=10, net={"share": 0.2, "mean": 5}),
         server=server(testkit={"chaos-every-s": 60, "chaos-kinds": ["teleport", "kill", "reload", "glow"]})),
]


def minutes(case, mode):
    m = case.get("minutes", DEFAULT_MINUTES)
    return m[mode] if isinstance(m, dict) else m
