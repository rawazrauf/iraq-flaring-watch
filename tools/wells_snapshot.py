#!/usr/bin/env python3
"""Snapshot of Iraq's oil wells and well sites from OpenStreetMap.

Queries the Overpass API for every man_made=petroleum_well and every
industrial=wellsite area inside Iraq, and writes a compact JSON file that the
map draws as background context (data/iraq_wells.json).

Run by the GitHub Action .github/workflows/wells-snapshot.yml, or locally:
    python3 tools/wells_snapshot.py            # writes data/iraq_wells.json
    python3 tools/wells_snapshot.py out.json   # writes somewhere else

Only the Python standard library is used.
"""
import datetime
import json
import os
import sys
import time
import urllib.parse
import urllib.request

QUERY = """[out:json][timeout:300];
area["ISO3166-1"="IQ"][admin_level=2]->.iq;
nwr["man_made"="petroleum_well"](area.iq)->.wells;
(
  way["industrial"="wellsite"](area.iq);
  relation["industrial"="wellsite"](area.iq);
)->.sites;
.wells out center;
.sites out geom;
"""

ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUT = os.path.join(HERE, "..", "data", "iraq_wells.json")
DECIMALS = 5  # ~1 m, plenty for a background drawing


def fetch():
    body = urllib.parse.urlencode({"data": QUERY}).encode()
    last_error = None
    for attempt in range(2):
        for url in ENDPOINTS:
            try:
                req = urllib.request.Request(
                    url, data=body,
                    headers={"User-Agent": "iraq-flaring-watch wells snapshot (github.com/rawazrauf/iraq-flaring-watch)"})
                with urllib.request.urlopen(req, timeout=360) as r:
                    data = json.load(r)
                if "elements" not in data:
                    raise ValueError("no elements in response: %s" % str(data)[:200])
                print("Fetched %d elements from %s" % (len(data["elements"]), url))
                return data
            except Exception as e:  # try the next endpoint
                last_error = e
                print("  %s failed: %s" % (url, e))
        time.sleep(30)
    raise SystemExit("All Overpass endpoints failed: %s" % last_error)


def pt(lat, lon):
    return [round(lat, DECIMALS), round(lon, DECIMALS)]


def ring_from_geometry(geom):
    ring = [pt(g["lat"], g["lon"]) for g in geom if g]
    return ring if len(ring) >= 3 else None


def convert(data):
    wells, sites = [], []
    for el in data["elements"]:
        tags = el.get("tags", {})
        if tags.get("man_made") == "petroleum_well":
            if el["type"] == "node":
                wells.append(pt(el["lat"], el["lon"]))
            elif "center" in el:
                wells.append(pt(el["center"]["lat"], el["center"]["lon"]))
        if tags.get("industrial") == "wellsite":
            if el["type"] == "way" and el.get("geometry"):
                ring = ring_from_geometry(el["geometry"])
                if ring:
                    sites.append(ring)
            elif el["type"] == "relation":
                for m in el.get("members", []):
                    if m.get("role") in ("outer", "") and m.get("geometry"):
                        ring = ring_from_geometry(m["geometry"])
                        if ring:
                            sites.append(ring)
    # Stable order so unchanged data produces an identical file (no empty commits).
    wells.sort()
    sites.sort()
    return wells, sites


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_OUT
    data = fetch()
    wells, sites = convert(data)
    result = {
        "_meta": {
            "osm_base": data.get("osm3s", {}).get("timestamp_osm_base"),
            "generated": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d"),
            "source": "OpenStreetMap contributors (ODbL), via Overpass API",
            "tags": ["man_made=petroleum_well", "industrial=wellsite"],
            "wells": len(wells),
            "wellsites": len(sites),
            "format": "wells: [lat, lon]; sites: rings of [lat, lon] (outer rings only)",
        },
        "wells": wells,
        "sites": sites,
    }
    # Leave the file alone if the wells and sites haven't changed, so the
    # GitHub Action doesn't make a commit just for a new timestamp.
    try:
        with open(out, encoding="utf-8") as f:
            old = json.load(f)
        if old.get("wells") == wells and old.get("sites") == sites:
            print("No change: %d wells, %d well sites" % (len(wells), len(sites)))
            return
    except (OSError, ValueError):
        pass
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f, separators=(",", ":"))
    print("Wrote %s: %d wells, %d well sites (%.0f KB)"
          % (out, len(wells), len(sites), os.path.getsize(out) / 1024))


if __name__ == "__main__":
    main()
