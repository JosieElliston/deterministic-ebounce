#!/usr/bin/env python3
"""Gets everything tools/matrix needs into tools/matrix/cache/: python3 tools/matrix/fetch.py

- server plugins (Paper) and Velocity;
- for every Minecraft version a case's game client uses: Fabric API, the driver mod built for that
  version (tools/client, or tools/client/legacy for 1.21.x), and the game itself, installed with
  portablemc into cache/mc;
- every client mod a case names, for that case's version, with the mods it requires;
- local builds: undeploy, the elytra-tas logger, and Wurst (built from its source tag).

The newest release of each at the time of running; cache/versions.json records which. Safe to
rerun: what's there is kept.
"""
import json
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
CACHE = HERE / "cache"
CLIENT = ROOT / "tools" / "client"
UA = {"User-Agent": "deterministic-ebounce-tests/0.1"}
sys.path.insert(0, str(HERE))
from cases import CASES, MODS, LOCAL_MODS  # noqa: E402

SERVER_PLUGINS = {"viaversion": "viaversion", "viabackwards": "viabackwards", "grim": "grimac"}


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
        return r.read()


def modrinth_version(project, loader, game=None):
    q = {"loaders": json.dumps([loader])}
    if game:
        q["game_versions"] = json.dumps([game])
    versions = json.loads(get(f"https://api.modrinth.com/v2/project/{project}/version?{urllib.parse.urlencode(q)}"))
    if not versions:
        return None
    # Prefer the newest release; fall back to the newest of anything.
    return next((v for v in versions if v["version_type"] == "release"), versions[0])


def primary(v):
    return next((f for f in v["files"] if f["primary"]), v["files"][0])


def download(url, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        tmp = dest.with_suffix(".part")
        tmp.write_bytes(get(url))
        tmp.replace(dest)
    return dest


def fetch_mod(slug, game, record, seen):
    """A Fabric mod for one game version, and the mods it requires, into cache/mods/<game>/."""
    if (slug, game) in seen:
        return True
    seen.add((slug, game))
    v = modrinth_version(slug, "fabric", game)
    if v is None:
        print(f"  no {slug} for {game}")
        record[f"{slug}@{game}"] = None
        return False
    f = primary(v)
    download(f["url"], CACHE / "mods" / game / slug / f["filename"])
    record[f"{slug}@{game}"] = v["version_number"]
    for dep in v.get("dependencies", []):
        if dep["dependency_type"] != "required" or not dep.get("project_id"):
            continue
        proj = json.loads(get(f"https://api.modrinth.com/v2/project/{dep['project_id']}"))
        if proj["slug"] == "fabric-api":
            continue  # every game gets Fabric API anyway
        fetch_mod(proj["slug"], game, record, seen)
        if record.get(f"{proj['slug']}@{game}") is None:
            continue  # e.g. a Forge library a multi-loader mod lists as required on Fabric too
        deps = CACHE / "mods" / game / slug / "requires.txt"
        names = set(deps.read_text().split()) if deps.exists() else set()
        names.add(proj["slug"])
        deps.write_text("\n".join(sorted(names)) + "\n")
    return True


def build_driver(game, fabric_api):
    out = CACHE / "driver" / game / "ebounce-driver.jar"
    if out.exists():
        return
    legacy = game.startswith("1.")
    project = CLIENT / "legacy" if legacy else CLIENT
    print(f"  building the driver for {game}")
    subprocess.run(["./gradlew", "-q", "build", f"-Pmc={game}", f"-PfabricApi={fabric_api}"], cwd=project, check=True)
    jar = next(p for p in (project / "build" / game / "libs").glob("*.jar") if "sources" not in p.name)
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(jar, out)


def install_game(game):
    """Installs Fabric for this version with portablemc, without starting it."""
    marker = CACHE / "mc" / f".installed-{game}"
    if marker.exists():
        return
    print(f"  installing Minecraft {game} with Fabric")
    subprocess.run(["portablemc", "--main-dir", str(CACHE / "mc"), "start", "--dry", f"fabric:{game}:0.19.5"],
                   check=True, stdout=subprocess.DEVNULL)
    marker.write_text("")


def main():
    record = {}
    for name, project in SERVER_PLUGINS.items():
        v = modrinth_version(project, "paper")
        f = primary(v)
        download(f["url"], CACHE / "plugins" / name / f["filename"])
        record[name] = v["version_number"]
    builds = json.loads(get("https://fill.papermc.io/v3/projects/velocity/versions"))
    vname = builds["versions"][0]["version"]["id"]
    build = json.loads(get(f"https://fill.papermc.io/v3/projects/velocity/versions/{vname}/builds"))[0]
    download(build["downloads"]["server:default"]["url"], CACHE / "velocity" / "velocity.jar")
    record["velocity"] = f"{vname} build {build['id']}"

    games = sorted({c["real"]["version"] for c in CASES if "real" in c})
    seen = set()
    for game in games:
        print(f"Minecraft {game}")
        v = modrinth_version("fabric-api", "fabric", game)
        f = primary(v)
        download(f["url"], CACHE / "mods" / game / "fabric-api" / f["filename"])
        record[f"fabric-api@{game}"] = v["version_number"]
        build_driver(game, v["version_number"])
        install_game(game)
        for c in CASES:
            if "real" in c and c["real"]["version"] == game:
                for m in c["real"].get("mods", []):
                    if m in LOCAL_MODS:
                        continue
                    fetch_mod(MODS.get(m, m), game, record, seen)

    for name, (game, path) in LOCAL_MODS.items():
        src = Path(path).expanduser()
        if name == "wurst" and not src.exists():
            tag = "v7.57-MC" + game
            repo = CACHE / "src" / f"wurst-{game}"
            if not repo.exists():
                subprocess.run(["git", "clone", "-q", "--depth", "1", "--branch", tag,
                                "https://github.com/Wurst-Imperium/Wurst7.git", str(repo)], check=True)
            subprocess.run(["./gradlew", "-q", "build", "-x", "test"], cwd=repo, check=True)
        if src.exists():
            dest = CACHE / "mods" / game / name
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copy(src, dest / src.name)
            record[f"{name}@{game}"] = src.name
        else:
            print(f"  missing local mod {name}: {src}")
    (CACHE / "versions.json").write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
    print(f"{len(record)} items; cache/versions.json")


if __name__ == "__main__":
    main()
