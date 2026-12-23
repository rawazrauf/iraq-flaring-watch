#!/usr/bin/env python3
"""Monthly backup of Iraq's gas flares from OpenStreetMap (man_made=flare).

One Overpass query (OSM XML with full metadata) produces:
  data/osm/iraq_flares.osm      - OSM XML: ids, versions, editors, tags, way nodes.
                                  Opens in JOSM; the reference for restoring vandalised data.
  data/osm/iraq_flares.geojson  - GeoJSON for QGIS and other GIS tools.
  data/osm/archive/YYYY-MM/     - a dated copy of both files, one per month.

Files are only rewritten when the flare data itself changed, so an unchanged
month produces no commit. The map's own preloaded snapshot (data/query) is not
touched: that one is updated by hand, as a vetted baseline.

Run by .github/workflows/flares-backup.yml, or locally:
    python3 tools/flares_backup.py
Only the Python standard library is used.
"""
import datetime
import json
import os
import shutil
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

QUERY = """[out:xml][timeout:180];
area["ISO3166-1"="IQ"][admin_level=2]->.iq;
nwr["man_made"="flare"](area.iq)->.flares;
(.flares; .flares >;);
out meta;
"""

ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "..", "data", "osm")
OSM_FILE = os.path.join(OUT_DIR, "iraq_flares.osm")
GEOJSON_FILE = os.path.join(OUT_DIR, "iraq_flares.geojson")
# Editor names/ids stay in the .osm backup (needed to trace vandalism) but are left out of
# the GeoJSON that people download into GIS tools.
META_ATTRS = ("version", "timestamp", "changeset")


def fetch():
    body = urllib.parse.urlencode({"data": QUERY}).encode()
    last_error = None
    for attempt in range(2):
        for url in ENDPOINTS:
            try:
                req = urllib.request.Request(
                    url, data=body,
                    headers={"User-Agent": "iraq-flaring-watch flare backup (github.com/rawazrauf/iraq-flaring-watch)"})
                with urllib.request.urlopen(req, timeout=240) as r:
                    raw = r.read()
                root = ET.fromstring(raw)
                if root.tag != "osm":
                    raise ValueError("unexpected response: %r" % raw[:200])
                print("Fetched %d bytes from %s" % (len(raw), url))
                return raw, root
            except Exception as e:  # try the next endpoint
                last_error = e
                print("  %s failed: %s" % (url, e))
        time.sleep(30)
    raise SystemExit("All Overpass endpoints failed: %s" % last_error)


def tags_of(el):
    return {t.get("k"): t.get("v") for t in el.findall("tag")}


def to_geojson(root):
    nodes = {n.get("id"): (float(n.get("lon")), float(n.get("lat"))) for n in root.findall("node")}
    features = []
    for el in list(root.findall("node")) + list(root.findall("way")):
        tags = tags_of(el)
        if tags.get("man_made") != "flare":
            continue  # way member nodes, not flares themselves
        if el.tag == "node":
            geom = {"type": "Point", "coordinates": list(nodes[el.get("id")])}
        else:
            coords = [list(nodes[nd.get("ref")]) for nd in el.findall("nd") if nd.get("ref") in nodes]
            if len(coords) >= 4 and coords[0] == coords[-1]:
                geom = {"type": "Polygon", "coordinates": [coords]}
            elif len(coords) >= 2:
                geom = {"type": "LineString", "coordinates": coords}
            else:
                continue
        props = {"osm_type": el.tag, "osm_id": int(el.get("id")),
                 "osm_url": "https://www.openstreetmap.org/%s/%s" % (el.tag, el.get("id"))}
        for a in META_ATTRS:
            if el.get(a) is not None:
                props["osm_" + a] = el.get(a)
        props.update(tags)
        features.append({"type": "Feature", "id": "%s/%s" % (el.tag, el.get("id")),
                         "geometry": geom, "properties": props})
    features.sort(key=lambda f: f["id"])
    return features


def canonical_osm(root):
    """The flare data without Overpass's run timestamp, for change detection."""
    parts = []
    for el in root:
        if el.tag in ("node", "way", "relation"):
            parts.append(ET.tostring(el, encoding="unicode"))
    return "\n".join(sorted(parts))


def main():
    raw, root = fetch()
    features = to_geojson(root)
    osm_base = (root.find("meta").get("osm_base") if root.find("meta") is not None else None)

    if os.path.exists(OSM_FILE):
        try:
            if canonical_osm(ET.parse(OSM_FILE).getroot()) == canonical_osm(root):
                print("No change: %d flares" % len(features))
                return
        except ET.ParseError:
            pass

    os.makedirs(OUT_DIR, exist_ok=True)
    with open(OSM_FILE, "wb") as f:
        f.write(raw)
    collection = {
        "type": "FeatureCollection",
        "name": "iraq_flares",
        "metadata": {
            "source": "OpenStreetMap contributors, via Overpass API",
            "license": "Open Database License (ODbL) 1.0 - https://www.openstreetmap.org/copyright",
            "tag": "man_made=flare",
            "area": "Iraq",
            "osm_base": osm_base,
            "flares": len(features),
        },
        "features": features,
    }
    with open(GEOJSON_FILE, "w", encoding="utf-8") as f:
        json.dump(collection, f, ensure_ascii=False, indent=1)

    month = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m")
    archive = os.path.join(OUT_DIR, "archive", month)
    os.makedirs(archive, exist_ok=True)
    shutil.copy2(OSM_FILE, os.path.join(archive, "iraq_flares.osm"))
    shutil.copy2(GEOJSON_FILE, os.path.join(archive, "iraq_flares.geojson"))
    print("Wrote %d flares (OSM data as of %s); archived in %s" % (len(features), osm_base, archive))


if __name__ == "__main__":
    main()
