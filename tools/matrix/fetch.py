#!/usr/bin/env python3
"""Downloads what tools/matrix needs into tools/matrix/cache/: python3 tools/matrix/fetch.py

Server plugins (Paper), Velocity, and client mods (Fabric, Minecraft 26.2), from Modrinth and
PaperMC's fill API. The latest version of each at the time of running; cache/versions.json
records which.
"""
import json
import shutil
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE = HERE / "cache"
UA = {"User-Agent": "deterministic-ebounce-tests/0.1"}

SERVER_PLUGINS = {  # name: (modrinth project, loader)
    "viaversion": ("viaversion", "paper"),
    "viabackwards": ("viabackwards", "paper"),
    "grim": ("grimac", "paper"),
}
CLIENT_MODS = {
    "sodium": "sodium",
    "lithium": "lithium",
    "immediatelyfast": "immediatelyfast",
    "krypton": "krypton",
    "shoulder-surfing": "shoulder-surfing-reloaded",
    "flashback": "flashback",
    "freecam": "freecam",
    "yacl": "yacl",
    "modmenu": "modmenu",
}
GAME = "26.2"


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return r.read()


def modrinth(project, loader, game=None):
    q = {"loaders": json.dumps([loader])}
    if game:
        q["game_versions"] = json.dumps([game])
    versions = json.loads(get(f"https://api.modrinth.com/v2/project/{project}/version?{urllib.parse.urlencode(q)}"))
    if not versions:
        raise SystemExit(f"no {loader} version of {project}" + (f" for {game}" if game else ""))
    # Prefer the newest release; fall back to the newest of anything.
    v = next((v for v in versions if v["version_type"] == "release"), versions[0])
    f = next((f for f in v["files"] if f["primary"]), v["files"][0])
    return v["version_number"], f["url"], f["filename"]


def download(url, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        dest.write_bytes(get(url))
    return dest


def main():
    record = {}
    for name, (project, loader) in SERVER_PLUGINS.items():
        ver, url, filename = modrinth(project, loader)
        download(url, CACHE / "plugins" / name / filename)
        record[name] = ver
    for name, project in CLIENT_MODS.items():
        ver, url, filename = modrinth(project, "fabric", GAME)
        download(url, CACHE / "mods" / name / filename)
        record[name] = ver
    builds = json.loads(get("https://fill.papermc.io/v3/projects/velocity/versions"))
    latest = builds["versions"][0]
    vname = latest["version"]["id"]
    blist = json.loads(get(f"https://fill.papermc.io/v3/projects/velocity/versions/{vname}/builds"))
    build = blist[0]
    url = build["downloads"]["server:default"]["url"]
    download(url, CACHE / "velocity" / "velocity.jar")
    record["velocity"] = f"{vname} build {build['id']}"
    # Local builds: undeploy (the user's client mod) and the elytra-tas logger, if present.
    for name, path in {"undeploy": "~/programming_local/undeploy/build/libs/undeploy-0.1.0.jar",
                       "elytra-tas": "~/programming_local/elytra-tas/mod/build/libs/elytra-tas-0.5.4.jar"}.items():
        src = Path(path).expanduser()
        if src.exists():
            (CACHE / "mods" / name).mkdir(parents=True, exist_ok=True)
            shutil.copy(src, CACHE / "mods" / name / src.name)
            record[name] = src.name
    (CACHE / "versions.json").write_text(json.dumps(record, indent=1) + "\n")
    print(json.dumps(record, indent=1))


if __name__ == "__main__":
    main()
