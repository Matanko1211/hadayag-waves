#!/usr/bin/env python3
"""Build site/waves.json: significant wave height (swh) from ECMWF open data.

Source: ECMWF open data, IFS wave model, CC BY 4.0
(https://creativecommons.org/licenses/by/4.0/). Changes made: values are taken
at the nearest sea grid point offshore of each spot and rounded to 0.1 m.

Python standard library plus the eccodes command line tools only. No secrets.
Every input is validated; on any doubt the script exits non-zero and the
previous published file stays online.
"""
import datetime as dt
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

BASE = "https://data.ecmwf.int/forecasts"
STEPS = list(range(0, 73, 3))           # 0..72 h, every 3 h
LAT_MIN, LAT_MAX, LON_MIN, LON_MAX = 30.5, 34.0, 33.5, 35.5
MAX_KM = 45.0                           # a sea point farther than this is refused
MAX_GRIB = 5_000_000                    # one swh field is ~0.4 MB
MAX_INDEX = 200_000
UA = {"User-Agent": "hadayag-waves/1.0 (+https://github.com/Matanko1211/hadayag-waves)"}
ID_RE = re.compile(r"^[a-z0-9-]{1,40}$")
HERE = os.path.dirname(os.path.abspath(__file__))


def fetch(url, rng=None, limit=MAX_GRIB):
    if not url.startswith(BASE + "/"):
        raise ValueError("unexpected url")
    headers = dict(UA)
    if rng:
        headers["Range"] = "bytes=%d-%d" % rng
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("response too large")
    return data


def load_spots():
    with open(os.path.join(HERE, "spots.json"), encoding="utf-8") as f:
        spots = json.load(f)
    out = []
    for s in spots:
        sid, lat, lon = s["id"], float(s["lat"]), float(s["lon"])
        if not ID_RE.match(sid) or not (LAT_MIN < lat < LAT_MAX and LON_MIN < lon < LON_MAX):
            raise ValueError("bad spot " + repr(s))
        out.append({"id": sid, "lat": lat, "lon": lon})
    return out


def run_url(run, step, ext):
    d, h = run.strftime("%Y%m%d"), run.strftime("%H")
    return "%s/%s/%sz/ifs/0p25/wave/%s%s0000-%dh-wave-fc.%s" % (BASE, d, h, d, h, step, ext)


def swh_entry(index_text):
    for line in index_text.splitlines():
        line = line.strip()
        if not line:
            continue
        e = json.loads(line)
        if e.get("param") == "swh":
            off, ln = int(e["_offset"]), int(e["_length"])
            if off < 0 or not (1000 < ln <= MAX_GRIB):
                raise ValueError("bad index entry")
            return off, ln
    raise ValueError("swh not in index")


def latest_run():
    now = dt.datetime.now(dt.timezone.utc)
    base = now.replace(hour=12 if now.hour >= 12 else 0, minute=0, second=0, microsecond=0)
    for k in range(6):
        run = base - dt.timedelta(hours=12 * k)
        try:
            swh_entry(fetch(run_url(run, STEPS[-1], "index"), limit=MAX_INDEX).decode("utf-8"))
            return run
        except (urllib.error.HTTPError, urllib.error.URLError, ValueError):
            continue
    raise SystemExit("no complete ECMWF wave run found")


def field(run, step, tmpdir):
    off, ln = swh_entry(fetch(run_url(run, step, "index"), limit=MAX_INDEX).decode("utf-8"))
    data = fetch(run_url(run, step, "grib2"), rng=(off, off + ln - 1))
    if len(data) != ln or not data.startswith(b"GRIB") or not data.endswith(b"7777"):
        raise ValueError("bad GRIB message at step %d" % step)
    path = os.path.join(tmpdir, "swh_%03d.grib2" % step)
    with open(path, "wb") as f:
        f.write(data)
    name = subprocess.run(["grib_get", "-p", "shortName", path],
                          capture_output=True, text=True, check=True, timeout=60).stdout.split()
    if name != ["swh"]:
        raise ValueError("unexpected field %r" % name)
    res = subprocess.run(["grib_get_data", path], capture_output=True, text=True, check=True, timeout=120)
    pts = {}
    for line in res.stdout.splitlines():
        p = line.split()
        if len(p) != 3:
            continue
        try:
            la, lo, v = float(p[0]), float(p[1]), float(p[2])
        except ValueError:
            continue
        if lo > 180:
            lo -= 360
        if LAT_MIN <= la <= LAT_MAX and LON_MIN <= lo <= LON_MAX and 0 <= v <= 20:
            pts[(round(la, 2), round(lo, 2))] = v
    return pts


def km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def main():
    spots = load_spots()
    run = latest_run()
    with tempfile.TemporaryDirectory() as tmp:
        fields = [field(run, s, tmp) for s in STEPS]
    sea = set(fields[0])
    for f in fields[1:]:
        sea &= set(f)
    out = {}
    for s in spots:
        here = (s["lat"], s["lon"])
        cand = sorted((km(here, p), p) for p in sea if p[1] < s["lon"])
        if not cand or cand[0][0] > MAX_KM:
            raise SystemExit("no sea point near " + s["id"])
        dist, p = cand[0]
        out[s["id"]] = {"lat": p[0], "lon": p[1], "km": round(dist),
                        "h": [round(f[p], 1) for f in fields]}
    doc = {
        "v": 1,
        "source": "ECMWF open data, IFS wave model, significant wave height (swh)",
        "license": "CC BY 4.0, https://creativecommons.org/licenses/by/4.0/",
        "changes": "Nearest sea grid point offshore of each spot, rounded to 0.1 m",
        "run": run.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "step_h": 3,
        "generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "spots": out,
    }
    os.makedirs(os.path.join(HERE, "site"), exist_ok=True)
    with open(os.path.join(HERE, "site", "waves.json"), "w", encoding="utf-8") as f:
        json.dump(doc, f, separators=(",", ":"))
    for sid, v in out.items():
        print(sid, v["lat"], v["lon"], "%d km" % v["km"], "now %.1f m" % v["h"][0])
    print("run", doc["run"])


if __name__ == "__main__":
    main()
