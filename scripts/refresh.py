
"""Build a complete, validated website snapshot before replacing the previous one."""
import json
import re
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request, urlopen
from datetime import date, datetime, timezone, timedelta

ROOT = Path(__file__).resolve().parents[1]
HOST = "https://data.aramkit.cn/"
OUTPUT = ROOT / "rank-data.json"
CN = timezone(timedelta(hours=8))


def fetch(path):
    if not re.fullmatch(r"[\w./-]+", path) or ".." in path:
        raise ValueError("Invalid resource path")
    for attempt in range(3):
        try:
            with urlopen(Request(HOST + path, headers={"User-Agent": "HexRank/2.2.22"}), timeout=20) as response:
                return json.load(response)
        except (OSError, ValueError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def rate(x):
    if type(x) not in (int, float) or not 0 <= x <= 1:
        raise ValueError("Invalid rate")
    return x


def name(x):
    if not isinstance(x, str) or not x or any(c in x for c in '<>"'):
        raise ValueError("Invalid display name")
    return x


def main():
    index = fetch("data/versions.json")
    v = next(row for row in index["versions"] if row["version"] == index["latest"])
    day = date.fromisoformat(v["dataDate"])
    version = v["version"]
    if not re.fullmatch(r"\d+\.\d+", version) or int(v["allMatches"]) <= 0:
        raise ValueError("Incomplete metadata")
    revision = [v[k] for k in ("dataPath", "resourcePath", "allMatches")]
    if OUTPUT.exists():
        prev = json.loads(OUTPUT.read_bytes())
        if day < date.fromisoformat(prev["date"]):
            raise ValueError("Refusing stale snapshot")
        if prev["revision"] == revision and prev["date"] == day.isoformat() and prev["patch"] == version:
            print("Already current", version, day)
            return
    assets = v["resourcePath"] + "/zh-CN/resources/"
    roster = fetch(assets + "champions.json")
    raw = fetch(assets + "augments.json")
    augments = {k:dict(name=name(a["name"]), rarity=a.get("rarity")) for k,a in raw.items() if k.isdigit() and a.get("name")}
    if len(augments) < 100 or len(roster) < 150:
        raise ValueError("Incomplete roster")
    heroes = {}
    missing = []

    def detail(key):
        from urllib.error import HTTPError
        try:
            return key, fetch(v["dataPath"] + "/stats/all/champion-details/" + key + ".json")
        except HTTPError as error:
            if error.code == 404:
                return key, None
            raise

    with ThreadPoolExecutor(max_workers=5) as workers:
        for key, d in workers.map(detail, sorted(roster, key=int)):
            if not d:
                missing.append(key)
                continue
            champ = d["champion"]
            stats = champ["stats"]
            if str(champ["id"]) != key or int(stats["sampleCount"]) < 1:
                raise ValueError("Invalid champion " + key)
            rows = []
            for a in d["augments"]["all"]:
                aid = str(a["id"])
                if aid not in augments or a["sampleCount"] <= 0:
                    continue
                tier = a.get("tier")
                if tier not in ("S","A","B","C","D"):
                    continue
                rows.append(dict(id=aid, pick=rate(a["pickRate"]), rank=int(a["rank"]), tier=tier))
            if not rows:
                raise ValueError("Missing augments for " + key)
            heroes[key] = dict(name=name(roster[key]["title"]), rank=int(champ["rank"]),
                               games=int(stats["sampleCount"]), win_rate=rate(stats["winRate"]),
                               pick_rate=rate(stats["pickRate"]), augments=rows)
    if len(heroes) < len(roster)*.95 or len(heroes) < 160:
        raise ValueError("Incomplete hero stats")
    data = dict(patch=version, date=day.isoformat(), matches=int(v["allMatches"]), revision=revision,
                synced=datetime.now(CN).isoformat(timespec="seconds"), heroes=heroes, augments=augments)
    stage = OUTPUT.with_suffix(".tmp")
    stage.write_text(json.dumps(data, ensure_ascii=False, separators=(",",":"), allow_nan=False), encoding="utf-8")
    stage.replace(OUTPUT)
    print(version, day, len(heroes), len(augments), "unavailable", missing)


if __name__ == "__main__":
    main()
