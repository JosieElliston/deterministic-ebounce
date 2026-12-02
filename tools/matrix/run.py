#!/usr/bin/env python3
"""Runs the test matrix in tools/matrix/cases.py against local Paper 1.21.4 servers.

    python3 tools/matrix/run.py [--group G ...] [--only NAME ...] [--approved] [--no-real | --real-only]
                                [--parallel N] [--clients N] [--scale X] [--resume RUN_DIR] [--dry]

Each case runs once per mode ("off", then "hold"): a fresh server start with the case's plugins
and conditions, the case's clients for the given minutes, then a stop. Cases run side by side in
--parallel slots (default 3), each with its own server, ports and game folder; at most --clients
of them (default 2) run a game client at a time. Longest cases start first.

Everything a mode produced goes in runs/<start time>/<case>/<mode>/:
- plugin-events.jsonl, the plugin's log;
- truth.jsonl, the client's records;
- ticks.csv, metrics.jsonl and events.jsonl, from the testkit;
- server.log, and bot.log or client.log.

report.py reads those; run.py calls it after every case, so runs/<start time>/report.md is
current while the run goes on.

--scale multiplies every duration (0.2 for a quick pass over everything). --resume continues an
interrupted run, skipping modes that finished.

Setup, once: ./gradlew build (plugin and testkit), python3 tools/matrix/fetch.py (plugins,
Velocity, every game version with its driver mod, client mods), npm install --prefix tools, and
run/paper.jar (Paper 1.21.4) with run/plugins/packetevents-spigot-*.jar.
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
import threading
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
from cases import CASES, LOCAL_MODS, MODS, minutes  # noqa: E402

CACHE = HERE / "cache"
NODE_PATH = ROOT / "tools" / "node_modules"
SECRET = "deterministic-ebounce-matrix"
LOADER = "0.19.5"
_print = threading.Lock()
_children = set()  # every Proc still running, so a stopped run.py can take them down with it


def log(*a):
    with _print:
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
        return re.sub(rf"^{re.escape(key)}=.*$", lambda m: line, text, flags=re.M)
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


class Proc:
    def __init__(self, args, cwd, logfile, env=None, stdin=False):
        self.fh = open(logfile, "a")
        self.p = subprocess.Popen(args, cwd=cwd, stdout=self.fh, stderr=subprocess.STDOUT,
                                  stdin=subprocess.PIPE if stdin else subprocess.DEVNULL,
                                  env={**os.environ, **(env or {})}, start_new_session=True)
        _children.add(self)

    def send(self, line):
        try:
            self.p.stdin.write((line + "\n").encode())
            self.p.stdin.flush()
        except (BrokenPipeError, OSError):
            pass

    def alive(self):
        return self.p.poll() is None

    def stop(self, command=None, timeout=60):
        _children.discard(self)
        if self.alive() and command:
            self.send(command)
            try:
                self.p.wait(timeout)
            except subprocess.TimeoutExpired:
                pass
        if self.alive():
            try:
                os.killpg(self.p.pid, signal.SIGTERM)
                self.p.wait(10)
            except (subprocess.TimeoutExpired, ProcessLookupError):
                try:
                    os.killpg(self.p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        self.fh.close()


class Slot:
    """One lane of the matrix: its own server, Velocity, ports, delay proxy and game folder."""

    def __init__(self, k):
        self.k = k
        base = 25500 + 10 * k
        self.backend, self.entry, self.netem_port = base + 1, base + 2, base + 3
        self.server = HERE / f"server-{k}"
        self.velocity = HERE / f"velocity-{k}"
        self.game = CACHE / "games" / f"slot{k}"
        self.player = f"Real{k}"
        self.netem = None
        self.client = None

    # ---- server ----

    def prepare_server(self):
        if self.server.exists():
            return
        src = ROOT / "run"
        self.server.mkdir(parents=True)
        for name in ("paper.jar", "eula.txt", "server.properties", "bukkit.yml", "spigot.yml"):
            shutil.copy(src / name, self.server / name)
        for name in ("config", "libraries", "versions", "cache"):
            if (src / name).exists():
                shutil.copytree(src / name, self.server / name)
        props = (self.server / "server.properties").read_text()
        flat = ('{"layers":[{"block":"minecraft:bedrock","height":1},{"block":"minecraft:dirt","height":2},'
                '{"block":"minecraft:grass_block","height":1}],"biome":"minecraft:plains"}')
        for k, v in {"max-players": 200, "view-distance": 4, "simulation-distance": 4, "online-mode": "false",
                     "spawn-protection": 0, "allow-flight": "true", "level-type": "minecraft\\:flat",
                     "server-ip": "127.0.0.1", "generator-settings": flat, "enable-query": "false",
                     "enable-rcon": "false"}.items():
            props = set_prop(props, k, v)
        (self.server / "server.properties").write_text(props)

    def configure_server(self, case, mode, out):
        srv = case.get("server", {})
        velocity = srv.get("velocity", False)
        props = (self.server / "server.properties").read_text()
        props = set_prop(props, "server-port", self.backend if velocity else self.entry)
        props = set_prop(props, "network-compression-threshold", srv.get("compression", 256))
        (self.server / "server.properties").write_text(props)

        pg = self.server / "config" / "paper-global.yml"
        if pg.exists():
            t = pg.read_text()
            t = re.sub(r"(  velocity:\n    enabled: )\w+", rf"\g<1>{'true' if velocity else 'false'}", t)
            t = re.sub(r"(  velocity:\n    enabled: \w+\n    online-mode: \w+\n    secret: ).*", rf"\g<1>'{SECRET}'", t)
            pg.write_text(t)

        plugins = self.server / "plugins"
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

    def start_server(self, out):
        p = Proc(["java", "-Xms1G", "-Xmx1G", "-jar", "paper.jar", "--nogui"], self.server, out / "server.log", stdin=True)
        if not wait_for(out / "server.log", r"Done \(", 240, p.p):
            p.stop()
            raise RuntimeError("server didn't start")
        return p

    def prepare_velocity(self):
        if (self.velocity / "velocity.toml").exists():
            return
        self.velocity.mkdir(parents=True, exist_ok=True)
        shutil.copy(CACHE / "velocity" / "velocity.jar", self.velocity / "velocity.jar")
        p = Proc(["java", "-Xmx512M", "-jar", "velocity.jar"], self.velocity, self.velocity / "first-run.log", stdin=True)
        wait_for(self.velocity / "first-run.log", r"Done \(", 120, p.p)
        p.stop("end", 20)
        t = (self.velocity / "velocity.toml").read_text()
        t = re.sub(r'^bind = .*$', f'bind = "127.0.0.1:{self.entry}"', t, flags=re.M)
        t = re.sub(r'^online-mode = .*$', 'online-mode = false', t, flags=re.M)
        t = re.sub(r'^player-info-forwarding-mode = .*$', 'player-info-forwarding-mode = "modern"', t, flags=re.M)
        t = re.sub(r'(\[servers\]\n)(?:(?!\[).*\n)*', rf'\g<1>lobby = "127.0.0.1:{self.backend}"\ntry = ["lobby"]\n\n', t)
        t = re.sub(r'(\[forced-hosts\]\n)(?:(?!\[).*\n)*', r'\g<1>\n', t)
        (self.velocity / "velocity.toml").write_text(t)
        (self.velocity / "forwarding.secret").write_text(SECRET)

    def start_velocity(self, out):
        p = Proc(["java", "-Xmx512M", "-jar", "velocity.jar"], self.velocity, out / "velocity.log", stdin=True)
        if not wait_for(out / "velocity.log", r"Done \(", 120, p.p):
            p.stop()
            raise RuntimeError("velocity didn't start")
        return p

    # ---- the game client ----

    def control(self, **kw):
        self.game.mkdir(parents=True, exist_ok=True)
        tmp = self.game / "driver.json.tmp"
        tmp.write_text(json.dumps({k: v for k, v in kw.items() if v is not None}))  # the driver reads null as an error
        tmp.replace(self.game / "driver.json")

    def start_client(self, r, out):
        """A fresh game folder with the case's mods and files, then the game."""
        version = r["version"]
        for sub in ("mods", "config", "wurst", "flashback", "replay_recordings", "logs", "crash-reports"):
            shutil.rmtree(self.game / sub, ignore_errors=True)
        mods = self.game / "mods"
        mods.mkdir(parents=True)
        shutil.copy(CACHE / "driver" / version / "ebounce-driver.jar", mods)
        for jar in (CACHE / "mods" / version / "fabric-api").glob("*.jar"):
            shutil.copy(jar, mods)
        todo, done = [m if m in LOCAL_MODS else MODS.get(m, m) for m in r.get("mods", [])], set()
        while todo:
            name = todo.pop()
            if name in done:
                continue
            done.add(name)
            d = CACHE / "mods" / version / name
            jars = list(d.glob("*.jar"))
            if not jars:
                raise RuntimeError(f"mod {name} for {version} isn't in the cache; run fetch.py")
            for jar in jars:
                shutil.copy(jar, mods)
            if (d / "requires.txt").exists():
                todo += (d / "requires.txt").read_text().split()
        (self.game / "options.txt").write_text(
            "onboardAccessibility:false\nskipMultiplayerWarning:true\npauseOnLostFocus:false\nrenderDistance:4\n"
            "simulationDistance:5\nsoundCategory_master:0.0\ntutorialStep:none\njoinedFirstServer:true\nnarrator:0\n"
            "fullscreen:false\nenableVsync:false\n")
        for path, content in r.get("files", {}).items():
            f = self.game / path
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(content if isinstance(content, str) else json.dumps(content))
        log(f"slot {self.k}: starting the {version} game client with {sorted(done) or 'no mods'}")
        self.client = Proc(["portablemc", "--main-dir", str(CACHE / "mc"), "start", "--mc-dir", str(self.game),
                            "--resolution", "854x480", "--jvm-arg=-Xmx2G", "-u", self.player,
                            f"fabric:{version}:{LOADER}"],
                           ROOT, out / "client.log")

    def stop_client(self):
        if self.client:
            self.control(server=None)
            self.client.stop(timeout=5)
            self.client = None

    def netem_config(self, cfg):
        self.game.mkdir(parents=True, exist_ok=True)
        path = self.game / "netem.json"
        path.write_text(json.dumps(cfg))
        if self.netem is None or not self.netem.alive():
            self.netem = Proc(["node", str(ROOT / "tools" / "netem.js"), str(self.netem_port),
                               f"127.0.0.1:{self.entry}", str(path)], ROOT, self.game / "netem.log")

    def close(self):
        self.stop_client()
        if self.netem:
            self.netem.stop()

    # ---- a case ----

    def run_case(self, case, run_dir, scale):
        (run_dir / case["name"]).mkdir(exist_ok=True)
        (run_dir / case["name"] / "case.json").write_text(json.dumps(case, indent=1))
        self.prepare_server()
        try:
            for mode in case.get("modes", ["off", "hold"]):
                out = run_dir / case["name"] / mode
                if (out / "done").exists():
                    continue
                try:
                    self.run_mode(case, mode, out, scale)
                except Exception as e:  # one broken case shouldn't end the night
                    log(f"slot {self.k}: {case['name']} / {mode} failed: {e}")
                    out.mkdir(parents=True, exist_ok=True)
                    (out / "error").write_text(traceback.format_exc())
                    if "real" in case:
                        break  # the client is broken; the next mode would fail the same way
        finally:
            self.stop_client()

    def run_mode(self, case, mode, out, scale):
        out.mkdir(parents=True, exist_ok=True)
        dur = max(30, int(minutes(case, mode) * 60 * scale))
        srv = case.get("server", {})
        self.configure_server(case, mode, out)
        if srv.get("velocity"):
            self.prepare_velocity()
        log(f"slot {self.k}: {case['name']} / {mode}: {dur} s")
        truth = out / "truth.jsonl"
        if "real" in case:
            r = case["real"]
            self.netem_config(r.get("net", {}))
            self.control(server=f"127.0.0.1:{self.netem_port}", truth=str(truth), bounce=True, fps=r.get("fps", 144),
                         inactivity=r.get("inactivity", "minimized"), pitch=r.get("pitch", 10), chat=r.get("chat", []))
            if self.client is None or not self.client.alive():
                self.start_client(r, out)
        server = self.start_server(out)
        velocity = self.start_velocity(out) if srv.get("velocity") else None
        bots = None
        try:
            if "bots" in case:
                cfg = {**case["bots"], "host": "127.0.0.1", "port": self.entry, "duration_s": dur, "truth": str(truth)}
                (out / "bot.json").write_text(json.dumps(cfg, indent=1))
                bots = Proc(["node", str(ROOT / "tools" / "bot.js"), str(out / "bot.json")], ROOT, out / "bot.log",
                            env={"NODE_PATH": str(NODE_PATH)})
            if "real" in case:
                if not wait_for(out / "server.log", rf"{self.player} joined the game", 300, self.client.p):
                    raise RuntimeError("the game client didn't join (see client.log in this case's first mode)")
            deadline = time.time() + dur + 5
            while time.time() < deadline:
                time.sleep(2)
                if not server.alive():
                    log(f"slot {self.k}: server exited early")
                    break
                if self.client is not None and not self.client.alive():
                    raise RuntimeError("the game client exited")
            if bots and bots.alive():
                bots.p.wait(60)
        finally:
            if bots:
                bots.stop()
            if "real" in case:
                self.control(server=None, truth=str(truth), bounce=False)
            if velocity:
                velocity.stop("end", 20)
            server.send("ebounce stats")
            time.sleep(1)
            server.stop("stop", 90)
            ev = self.server / "plugins" / "DeterministicEbounce" / "events"
            with open(out / "plugin-events.jsonl", "w") as f:
                for p in sorted(ev.glob("*.jsonl")) if ev.exists() else []:
                    f.write(p.read_text())
        (out / "done").write_text(datetime.datetime.now().isoformat())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", nargs="*")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--approved", action="store_true")
    ap.add_argument("--no-real", action="store_true")
    ap.add_argument("--real-only", action="store_true")
    ap.add_argument("--parallel", type=int, default=3)
    ap.add_argument("--clients", type=int, default=2)
    ap.add_argument("--first-slot", type=int, default=0, help="for a second run.py at once: slots don't share ports")
    ap.add_argument("--scale", type=float, default=1.0)
    ap.add_argument("--resume")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    cases = [c for c in CASES
             if (not a.group or c["group"] in a.group) and (not a.only or c["name"] in a.only)
             and (a.approved or not c.get("approve")) and not (a.no_real and "real" in c) and not (a.real_only and "real" not in c)]
    cost = lambda c: sum(max(30, minutes(c, m) * 60 * a.scale) + (60 if "real" in c else 25)
                         for m in c.get("modes", ["off", "hold"]))
    cases.sort(key=cost, reverse=True)
    total = sum(cost(c) for c in cases)
    log(f"{len(cases)} cases, {total / 3600:.1f} h of work, about {total / 3600 / a.parallel:.1f} h on {a.parallel} slots")
    if a.dry:
        for c in sorted(cases, key=lambda c: c["group"]):
            print(f"  {c['group']:10} {c['name']:24} {c['what']}")
        return

    run_dir = Path(a.resume).resolve() if a.resume else HERE / "runs" / datetime.datetime.now().strftime("%Y-%m-%d_%H%M")
    run_dir.mkdir(parents=True, exist_ok=True)
    meta = {"started": datetime.datetime.now().isoformat(), "args": vars(a),
            "commit": subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip(),
            "dirty": bool(subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout.strip()),
            "versions": json.loads((CACHE / "versions.json").read_text()) if (CACHE / "versions.json").exists() else None}
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=1))

    lock = threading.Lock()
    clients = threading.Semaphore(a.clients)
    pending = list(cases)

    def next_case():
        """The longest case left that this slot can take; a game client only if one is free."""
        with lock:
            for c in pending:
                if "real" in c and not clients.acquire(blocking=False):
                    continue
                pending.remove(c)
                return c
            return None if not pending else "wait"

    def worker(slot):
        try:
            while True:
                c = next_case()
                if c is None:
                    return
                if c == "wait":
                    time.sleep(5)
                    continue
                try:
                    slot.run_case(c, run_dir, a.scale)
                finally:
                    if "real" in c:
                        clients.release()
                with lock:
                    subprocess.run([sys.executable, str(HERE / "report.py"), str(run_dir)], stdout=subprocess.DEVNULL)
                    log(f"slot {slot.k}: {c['name']} done; {len(pending)} cases left")
        finally:
            slot.close()

    def kill_all(signum, frame):
        log("stopping: killing servers and clients")
        for p in list(_children):
            try:
                os.killpg(p.p.pid, signal.SIGKILL)
            except OSError:  # gone already (EPERM for a group whose leader was reaped)
                pass
        os._exit(1)

    signal.signal(signal.SIGTERM, kill_all)
    signal.signal(signal.SIGINT, kill_all)
    threads = [threading.Thread(target=worker, args=(Slot(a.first_slot + k),), daemon=True)
               for k in range(a.parallel)]
    for t in threads:
        t.start()
        time.sleep(3)  # stagger the first server starts
    while any(t.is_alive() for t in threads):
        time.sleep(1)  # not join(): the main thread has to stay free to take signals
    subprocess.run([sys.executable, str(HERE / "report.py"), str(run_dir)], stdout=subprocess.DEVNULL)
    log("done; report at", run_dir / "report.md")


if __name__ == "__main__":
    main()
