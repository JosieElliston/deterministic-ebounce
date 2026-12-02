#!/usr/bin/env python3
"""Runs the test matrix in tools/matrix/cases.py against a local Paper 1.21.4 server.

    python3 tools/matrix/run.py [--group G ...] [--only NAME ...] [--approved] [--no-real]
                                [--scale X] [--resume RUN_DIR] [--dry]

Each case runs once per mode ("off", then "hold"): a fresh server start with the case's plugins
and conditions, the case's clients for the given minutes, then a stop. Everything a mode produced
goes in runs/<start time>/<case>/<mode>/: the plugin's event log (plugin-events.jsonl), the clients' ground truth, the
testkit's tick times and metrics, and the server and client logs. report.py reads those; run.py
calls it after every case, so runs/<start time>/report.md is current while the run goes on.

--approved also runs the cases marked approve=True (the cheats). --scale multiplies every
duration (0.2 for a quick pass over everything). --resume continues an interrupted run, skipping
modes that finished. Run it under `caffeinate -dims` so the laptop doesn't sleep.

Setup, once: ./gradlew build (plugin and testkit), tools/client: ./gradlew build, python3
tools/matrix/fetch.py, npm install --prefix tools (minecraft-protocol), and a Paper 1.21.4 jar at
run/paper.jar (the README's "Building and testing").
"""
import argparse
import datetime
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
from cases import CASES, minutes  # noqa: E402

CACHE = HERE / "cache"
SERVER = HERE / "server"
VELOCITY = HERE / "velocity"
CLIENT = ROOT / "tools" / "client"
NODE_PATH = ROOT / "tools" / "node_modules"
ENTRY_PORT = 25599      # what clients connect to: the server, or Velocity in front of it
BACKEND_PORT = 25598    # the server's port when Velocity is in front
NETEM_PORT = 25600      # the real client connects here; tools/netem.js forwards to ENTRY_PORT
SECRET = "deterministic-ebounce-matrix"


def log(*a):
    print(datetime.datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def wait_for(path, pattern, timeout, proc=None):
    """Waits until a line matching pattern appears in the file at path."""
    deadline = time.time() + timeout
    rx = re.compile(pattern)
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            return False
        if path.exists() and rx.search(path.read_text(errors="replace")):
            return True
        time.sleep(0.5)
    return False


def set_prop(text, key, value):
    line = f"{key}={value}"
    if re.search(rf"^{re.escape(key)}=", text, re.M):
        return re.sub(rf"^{re.escape(key)}=.*$", line, text, flags=re.M)
    return text + line + "\n"


def set_yaml(text, dotted, value):
    """Sets section.key in a simple two-level YAML file, or a top-level key."""
    parts = dotted.split(".")
    if len(parts) == 1:
        return re.sub(rf"^{re.escape(parts[0])}:.*$", f"{parts[0]}: {value}", text, flags=re.M)
    section, key = parts
    m = re.search(rf"^{re.escape(section)}:\n((?:[ \t]+.*\n|\s*#.*\n|\n)*)", text, re.M)
    if not m:
        return text + f"{section}:\n  {key}: {value}\n"
    block = m.group(1)
    new_block, n = re.subn(rf"^([ \t]+){re.escape(key)}:.*$", rf"\g<1>{key}: {value}", block, flags=re.M)
    if n == 0:
        new_block = f"  {key}: {value}\n" + block
    return text[:m.start(1)] + new_block + text[m.end(1):]


# ---- server ----

def prepare_server():
    if SERVER.exists():
        return
    src = ROOT / "run"
    SERVER.mkdir(parents=True)
    for name in ("paper.jar", "eula.txt", "server.properties", "bukkit.yml", "spigot.yml"):
        shutil.copy(src / name, SERVER / name)
    for name in ("config", "libraries", "versions", "cache"):
        if (src / name).exists():
            shutil.copytree(src / name, SERVER / name)
    props = (SERVER / "server.properties").read_text()
    for k, v in {"max-players": 200, "view-distance": 4, "simulation-distance": 4, "online-mode": "false",
                 "spawn-protection": 0, "allow-flight": "true", "level-type": "minecraft\\:flat",
                 "server-ip": "127.0.0.1",
                 "generator-settings": '{"layers":[{"block":"minecraft:bedrock","height":1},'
                                       '{"block":"minecraft:dirt","height":2},{"block":"minecraft:grass_block","height":1}],'
                                       '"biome":"minecraft:plains"}'}.items():
        props = set_prop(props, k, v)
    (SERVER / "server.properties").write_text(props)


def configure_server(case, mode, out):
    srv = case.get("server", {})
    velocity = srv.get("velocity", False)
    props = (SERVER / "server.properties").read_text()
    props = set_prop(props, "server-port", BACKEND_PORT if velocity else ENTRY_PORT)
    props = set_prop(props, "network-compression-threshold", srv.get("compression", 256))
    (SERVER / "server.properties").write_text(props)

    pg = SERVER / "config" / "paper-global.yml"
    if pg.exists():
        t = pg.read_text()
        t = re.sub(r"(  velocity:\n    enabled: )\w+", rf"\g<1>{'true' if velocity else 'false'}", t)
        t = re.sub(r"(  velocity:\n    enabled: \w+\n    online-mode: \w+\n    secret: ).*", rf"\g<1>'{SECRET}'", t)
        pg.write_text(t)

    plugins = SERVER / "plugins"
    plugins.mkdir(exist_ok=True)
    for jar in plugins.glob("*.jar"):
        jar.unlink()
    shutil.copy(next((ROOT / "run" / "plugins").glob("packetevents-spigot-*.jar")), plugins)
    shutil.copy(ROOT / "build" / "libs" / "deterministic-ebounce-0.1.0.jar", plugins)
    shutil.copy(ROOT / "testkit" / "build" / "libs" / "testkit-0.1.0.jar", plugins)
    for name in srv.get("plugins", []):
        for jar in (CACHE / "plugins" / name).glob("*.jar"):
            shutil.copy(jar, plugins)

    de = plugins / "DeterministicEbounce"
    de.mkdir(exist_ok=True)
    cfg = (ROOT / "src" / "main" / "resources" / "config.yml").read_text()
    cfg = set_yaml(cfg, "mode", f"'{mode}'")
    for k, v in srv.get("ebounce", {}).items():
        cfg = set_yaml(cfg, k, v)
    (de / "config.yml").write_text(cfg)
    shutil.rmtree(de / "events", ignore_errors=True)
    shutil.rmtree(plugins / "GrimAC" / "logs", ignore_errors=True)

    tk = plugins / "EbounceTestkit"
    tk.mkdir(exist_ok=True)
    lines = [f"out: '{out}'", "setup: true"]
    for k, v in srv.get("testkit", {}).items():
        if isinstance(v, list):
            lines.append(f"{k}:")
            lines += [f"  - '{x}'" for x in v]
        else:
            lines.append(f"{k}: {v}")
    (tk / "config.yml").write_text("\n".join(lines) + "\n")


class Proc:
    def __init__(self, args, cwd, logfile, env=None, stdin=False):
        self.logfile = logfile
        self.fh = open(logfile, "w")
        self.p = subprocess.Popen(args, cwd=cwd, stdout=self.fh, stderr=subprocess.STDOUT,
                                  stdin=subprocess.PIPE if stdin else subprocess.DEVNULL,
                                  env={**os.environ, **(env or {})}, start_new_session=True)

    def send(self, line):
        try:
            self.p.stdin.write((line + "\n").encode())
            self.p.stdin.flush()
        except (BrokenPipeError, OSError):
            pass

    def alive(self):
        return self.p.poll() is None

    def stop(self, command=None, timeout=60):
        if self.alive() and command:
            self.send(command)
            try:
                self.p.wait(timeout)
            except subprocess.TimeoutExpired:
                pass
        if self.alive():
            os.killpg(self.p.pid, signal.SIGTERM)
            try:
                self.p.wait(10)
            except subprocess.TimeoutExpired:
                os.killpg(self.p.pid, signal.SIGKILL)
        self.fh.close()


def start_server(out):
    p = Proc(["java", "-Xms3G", "-Xmx3G", "-jar", "paper.jar", "--nogui"], SERVER, out / "server.log", stdin=True)
    if not wait_for(out / "server.log", r"Done \(", 240, p.p):
        p.stop()
        raise RuntimeError("server didn't start; see " + str(out / "server.log"))
    return p


def prepare_velocity():
    if (VELOCITY / "velocity.toml").exists():
        return
    VELOCITY.mkdir(parents=True, exist_ok=True)
    shutil.copy(CACHE / "velocity" / "velocity.jar", VELOCITY / "velocity.jar")
    p = Proc(["java", "-Xmx512M", "-jar", "velocity.jar"], VELOCITY, VELOCITY / "first-run.log", stdin=True)
    wait_for(VELOCITY / "first-run.log", r"Done \(", 120, p.p)
    p.stop("end", 20)
    t = (VELOCITY / "velocity.toml").read_text()
    t = re.sub(r'^bind = .*$', f'bind = "127.0.0.1:{ENTRY_PORT}"', t, flags=re.M)
    t = re.sub(r'^online-mode = .*$', 'online-mode = false', t, flags=re.M)
    t = re.sub(r'^player-info-forwarding-mode = .*$', 'player-info-forwarding-mode = "modern"', t, flags=re.M)
    t = re.sub(r'(\[servers\]\n)(?:(?!\[).*\n)*', rf'\g<1>lobby = "127.0.0.1:{BACKEND_PORT}"\ntry = ["lobby"]\n\n', t)
    t = re.sub(r'(\[forced-hosts\]\n)(?:(?!\[).*\n)*', r'\g<1>\n', t)
    (VELOCITY / "velocity.toml").write_text(t)
    (VELOCITY / "forwarding.secret").write_text(SECRET)


def start_velocity(out):
    p = Proc(["java", "-Xmx512M", "-jar", "velocity.jar"], VELOCITY, out / "velocity.log", stdin=True)
    if not wait_for(out / "velocity.log", r"Done \(", 120, p.p):
        p.stop()
        raise RuntimeError("velocity didn't start")
    return p


# ---- the real client ----

class RealClient:
    def __init__(self):
        self.proc = None
        self.mods = None
        self.netem = None

    def ensure(self, mods, out):
        mods = sorted(mods)
        if self.proc and self.proc.alive() and mods == self.mods:
            return
        self.stop()
        run = CLIENT / "run"
        (run / "mods").mkdir(parents=True, exist_ok=True)
        for jar in (run / "mods").glob("*.jar"):
            jar.unlink()
        for name in mods:
            for jar in (CACHE / "mods" / name).glob("*.jar"):
                shutil.copy(jar, run / "mods")
        options = run / "options.txt"
        if not options.exists():
            options.write_text("onboardAccessibility:false\nskipMultiplayerWarning:true\npauseOnLostFocus:false\n"
                               "renderDistance:4\nsimulationDistance:5\nsoundCategory_master:0.0\ntutorialStep:none\n"
                               "joinedFirstServer:true\nnarrator:0\nfullscreen:false\nenableVsync:false\n")
        (run / "config").mkdir(exist_ok=True)
        (run / "config" / "undeploy.json").write_text(json.dumps({"enabled": True, "ticks": 4, "servers": ["127.0.0.1"]}))
        log(f"starting the game client with mods {mods or 'none'}")
        self.proc = Proc([str(CLIENT / "gradlew"), "runClient", "--console=plain"], CLIENT, out / "client-launch.log")
        self.mods = mods

    def control(self, **kw):
        (CLIENT / "run").mkdir(parents=True, exist_ok=True)
        tmp = CLIENT / "run" / "driver.json.tmp"
        tmp.write_text(json.dumps(kw))
        tmp.replace(CLIENT / "run" / "driver.json")

    def netem_config(self, cfg):
        path = HERE / "netem.json"
        path.write_text(json.dumps(cfg))
        if self.netem is None or not self.netem.alive():
            self.netem = Proc(["node", str(ROOT / "tools" / "netem.js"), str(NETEM_PORT), f"127.0.0.1:{ENTRY_PORT}",
                               str(path)], ROOT, HERE / "netem.log")

    def stop(self):
        if self.proc:
            self.control(server=None)
            self.proc.stop(timeout=5)
            self.proc = None

    def close(self):
        self.stop()
        if self.netem:
            self.netem.stop()


# ---- a case ----

def run_mode(case, mode, out, scale, real):
    out.mkdir(parents=True, exist_ok=True)
    dur = max(30, int(minutes(case, mode) * 60 * scale))
    srv = case.get("server", {})
    configure_server(case, mode, out)
    if srv.get("velocity"):
        prepare_velocity()
    log(f"{case['name']} / {mode}: {dur} s")
    if "real" in case:
        # Start (or keep) the game before the server: a launch takes a minute or more.
        real.ensure(case["real"].get("mods", []), out)
    server = start_server(out)
    velocity = start_velocity(out) if srv.get("velocity") else None
    bots = None
    try:
        truth = out / "truth.jsonl"
        if "bots" in case:
            cfg = {**case["bots"], "host": "127.0.0.1", "port": ENTRY_PORT, "duration_s": dur, "truth": str(truth)}
            (out / "bot.json").write_text(json.dumps(cfg, indent=1))
            bots = Proc(["node", str(ROOT / "tools" / "bot.js"), str(out / "bot.json")], ROOT, out / "bot.log",
                        env={"NODE_PATH": str(NODE_PATH)})
        if "real" in case:
            r = case["real"]
            real.netem_config(r.get("net", {}))
            real.control(server=f"127.0.0.1:{NETEM_PORT}", truth=str(truth), bounce=True, fps=r.get("fps", 144),
                         inactivity=r.get("inactivity", "minimized"), pitch=r.get("pitch", 10))
            if not wait_for(out / "server.log", r"Real joined the game", 300, server.p):
                raise RuntimeError("the game client didn't join")
        deadline = time.time() + dur + 5
        while time.time() < deadline:
            time.sleep(2)
            if not server.alive():
                log("server exited early")
                break
        if bots:
            bots.p.wait(60) if bots.alive() else None
        if "real" in case:
            real.control(server=None, truth=str(truth), bounce=False)
    finally:
        if bots:
            bots.stop()
        if velocity:
            velocity.stop("end", 20)
        server.send("ebounce stats")
        time.sleep(1)
        server.stop("stop", 90)
    ev = SERVER / "plugins" / "DeterministicEbounce" / "events"
    with open(out / "plugin-events.jsonl", "w") as f:
        for p in sorted(ev.glob("*.jsonl")) if ev.exists() else []:
            f.write(p.read_text())
    (out / "done").write_text(datetime.datetime.now().isoformat())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", nargs="*")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--approved", action="store_true", help="also run cases that need approval (cheats)")
    ap.add_argument("--no-real", action="store_true")
    ap.add_argument("--scale", type=float, default=1.0)
    ap.add_argument("--resume")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    cases = [c for c in CASES
             if (not a.group or c["group"] in a.group) and (not a.only or c["name"] in a.only)
             and (a.approved or not c.get("approve")) and not (a.no_real and "real" in c)]
    total = sum(max(30, minutes(c, m) * 60 * a.scale) + 40 for c in cases for m in c.get("modes", ["off", "hold"]))
    log(f"{len(cases)} cases, about {total / 3600:.1f} h")
    if a.dry:
        for c in cases:
            print(f"  {c['group']:10} {c['name']:22} {c['what']}")
        return

    run_dir = Path(a.resume) if a.resume else HERE / "runs" / datetime.datetime.now().strftime("%Y-%m-%d_%H%M")
    run_dir.mkdir(parents=True, exist_ok=True)
    meta = {"started": datetime.datetime.now().isoformat(), "args": vars(a),
            "commit": subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip(),
            "dirty": bool(subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout.strip()),
            "versions": json.loads((CACHE / "versions.json").read_text())}
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=1))
    prepare_server()
    real = RealClient()
    try:
        for c in cases:
            for mode in c.get("modes", ["off", "hold"]):
                out = run_dir / c["name"] / mode
                if (out / "done").exists():
                    continue
                (run_dir / c["name"]).mkdir(exist_ok=True)
                (run_dir / c["name"] / "case.json").write_text(json.dumps(c, indent=1))
                try:
                    run_mode(c, mode, out, a.scale, real)
                except Exception as e:  # one broken case shouldn't end the night
                    log(f"{c['name']} / {mode} failed: {e}")
                    (out / "error").write_text(repr(e))
            subprocess.run([sys.executable, str(HERE / "report.py"), str(run_dir)], stdout=subprocess.DEVNULL)
    finally:
        real.close()
    log("done; report at", run_dir / "report.md")


if __name__ == "__main__":
    main()
