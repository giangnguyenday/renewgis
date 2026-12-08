#!/usr/bin/env python3
"""Acquire and validate the two initial RENEW research inputs.

No catalogue entry becomes ready until its actual analytical files validate.
Run with .venv/bin/python scripts/acquire.py. --prepare-only never uses network.
"""
from __future__ import annotations

import argparse
import binascii
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
import shutil
import struct
import time
from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET
import zipfile
import zlib
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/raw"
PROCESSED = ROOT / "data/processed"
DERIVED = ROOT / "data/derived"
META = RAW / "metadata"
ZENODO = "https://zenodo.org/api/records/10629987"
WORLDCOVER = "https://esa-worldcover.s3.eu-central-1.amazonaws.com/"
ALLOWLIST = {"zenodo.org", "esa-worldcover.s3.eu-central-1.amazonaws.com", "esa-worldcover.org", "raw.githubusercontent.com", "api.github.com", "doi.org", "datashare.ed.ac.uk"}
CRATER_CLASSES = [
    {"value": 1, "label": "Pattern", "color": "#a3a3a3"},
    {"value": 2, "label": "Rim", "color": "#d4d4d4"},
    {"value": 3, "label": "Group", "color": "#facc15"},
    {"value": 4, "label": "Crescent", "color": "#fb923c"},
    {"value": 5, "label": "Bowl", "color": "#60a5fa"},
]
LAND_CLASSES = [
    {"value": 10, "label": "Tree cover", "color": "#006400"},
    {"value": 20, "label": "Shrubland", "color": "#ffbb22"},
    {"value": 30, "label": "Grassland", "color": "#ffff4c"},
    {"value": 40, "label": "Cropland", "color": "#f096ff"},
    {"value": 50, "label": "Built-up", "color": "#fa0000"},
    {"value": 60, "label": "Bare / sparse vegetation", "color": "#b4b4b4"},
    {"value": 70, "label": "Snow and ice", "color": "#f0f0f0"},
    {"value": 80, "label": "Permanent water bodies", "color": "#0064c8"},
    {"value": 90, "label": "Herbaceous wetland", "color": "#0096a0"},
    {"value": 95, "label": "Mangroves", "color": "#00cf75"},
    {"value": 100, "label": "Moss and lichen", "color": "#fae6a0"},
]


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""): h.update(block)
    return h.hexdigest()


def retrieval_info(path):
    """Never turn local reprocessing time into a purported HTTP retrieval time."""
    sidecar = path.with_name(path.name + ".download.json")
    if sidecar.exists():
        recorded = json.loads(sidecar.read_text())
        if recorded.get("bytes") == path.stat().st_size and recorded.get("sha256") == sha(path):
            timestamp = recorded["retrievedAt"]
            return {"retrieved_at": timestamp, "retrieval_date": timestamp[:10], "retrieval_timestamp_basis": "Recorded HTTP download completion time"}
    return {"retrieved_at": None, "retrieval_date": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).date().isoformat(), "retrieval_timestamp_basis": "Original HTTP retrieval timestamp was not recorded. Date is inferred from the local original-file modification time, not a fresh network check."}


def fetch(url, path, max_bytes=100_000_000, headers=None):
    """Allowlisted downloads, bounded retries and size; reject HTML data responses."""
    if urlparse(url).hostname not in ALLOWLIST: raise ValueError("Source host is not allowlisted")
    path.parent.mkdir(parents=True, exist_ok=True)
    last = None
    for attempt in range(3):
        temp = path.with_suffix(path.suffix + ".part")
        try:
            with urlopen(Request(url, headers={"User-Agent": "RENEW-local-research/1.0", **(headers or {})}), timeout=90) as response:
                if urlparse(response.url).hostname not in ALLOWLIST: raise ValueError("Redirect host is not allowlisted")
                length = response.headers.get("Content-Length")
                if length and int(length) > max_bytes: raise ValueError("Response exceeds permitted size")
                total = 0
                with temp.open("wb") as out:
                    while True:
                        block = response.read(1024 * 1024)
                        if not block: break
                        total += len(block)
                        if total > max_bytes: raise ValueError("Response exceeds permitted size")
                        out.write(block)
                with temp.open("rb") as check: prefix = check.read(256)
                if path.suffix.lower() in {".zip", ".tif", ".geojson"} and prefix.lstrip().lower().startswith((b"<!doctype html", b"<html")):
                    raise ValueError("HTML response is not a dataset")
                temp.replace(path)
                metadata = {"url": url, "retrievedAt": datetime.now(timezone.utc).isoformat(), "bytes": total, "sha256": sha(path), "httpStatus": response.status}
                dump(path.with_name(path.name + ".download.json"), metadata)
                return metadata
        except Exception as exc:
            last = exc
            temp.unlink(missing_ok=True)
            if isinstance(exc, HTTPError) and exc.code in (401, 403, 404, 429): break
            if attempt < 2: time.sleep(2 ** attempt)
    raise RuntimeError(f"{url}: {type(last).__name__}: {last}")


def verify_zenodo_file(path, record, key):
    metadata = next(f for f in record["files"] if f["key"] == key)
    if path.stat().st_size != metadata["size"]: raise ValueError(f"{key}: size mismatch")
    expected = metadata["checksum"]
    actual = "md5:" + hashlib.md5(path.read_bytes()).hexdigest()
    if actual != expected: raise ValueError(f"{key}: provider checksum mismatch")
    return metadata


def acquire_craters():
    fetch(ZENODO, META / "zenodo-record-10629987.json", 1_000_000)
    record = json.loads((META / "zenodo-record-10629987.json").read_text())
    for key in ["README.txt", "predictions.zip"]:
        metadata = next(f for f in record["files"] if f["key"] == key)
        path = RAW / "zenodo" / key
        if not path.exists(): fetch(metadata["links"]["self"], path, max_bytes=metadata["size"])
        verify_zenodo_file(path, record, key)
    for filename, url in {
        "research-code-README.md": "https://raw.githubusercontent.com/pbarthelme/detecting-vietnam-war-bomb-craters/main/README.md",
        "research-config.yaml": "https://raw.githubusercontent.com/pbarthelme/detecting-vietnam-war-bomb-craters/main/config.yaml",
        "research-commit.json": "https://api.github.com/repos/pbarthelme/detecting-vietnam-war-bomb-craters/commits/main",
        "edinburgh-imagery.html": "https://doi.org/10.7488/ds/7682",
    }.items():
        try:
            fetch(url, META / filename, 2_000_000)
        except Exception as exc:
            # Optional reference discovery must not invalidate a verified ZIP.
            print(f"Reference metadata not refreshed ({filename}): {exc}")


def range_bytes(url, start, end):
    if urlparse(url).hostname not in ALLOWLIST: raise ValueError("Host not allowlisted")
    with urlopen(Request(url, headers={"Range": f"bytes={start}-{end}", "User-Agent": "RENEW-local-research/1.0"}), timeout=90) as response:
        if response.status != 206: raise ValueError("Provider does not support required range request")
        expected = f"bytes {start}-{end}/"
        if not response.headers.get("Content-Range", "").startswith(expected): raise ValueError("Unexpected Content-Range")
        data = response.read(end - start + 2)
        if len(data) != end - start + 1: raise ValueError("Incomplete range")
        return data


def acquire_footprint():
    record = json.loads((META / "zenodo-record-10629987.json").read_text())
    asset = next(f for f in record["files"] if f["key"] == "data.zip")
    url, size = asset["links"]["self"], asset["size"]
    tail = range_bytes(url, size - 65536, size - 1)
    pos = tail.rfind(b"PK\x05\x06")
    if pos < 0: raise ValueError("ZIP central directory not found")
    eocd = struct.unpack_from("<4s4H2LH", tail, pos)
    cd_size, cd_offset = eocd[5], eocd[6]
    if cd_size > 5_000_000: raise ValueError("ZIP directory exceeds limit")
    directory = range_bytes(url, cd_offset, size - 1)
    (META / "data-zip-central-directory.bin").write_bytes(directory)
    pos = 0
    selected = None
    while directory[pos:pos + 4] == b"PK\x01\x02":
        fields = struct.unpack_from("<4s6H3L5H2L", directory, pos)
        fn, extra, comment = fields[10:13]
        name = directory[pos + 46:pos + 46 + fn].decode("utf-8")
        if ".." in PurePosixPath(name).parts or name.startswith("/"): raise ValueError("Unsafe ZIP member path")
        if name == "data/0_data_processing/quang_tri/footprint.geojson":
            selected = {"name": name, "compressed_size": fields[8], "size": fields[9], "offset": fields[-1], "method": fields[4], "crc": fields[7]}
        pos += 46 + fn + extra + comment
    if not selected: raise ValueError("Published Quảng Trị footprint member absent")
    entry = selected
    if entry["size"] > 20_000_000 or entry["compressed_size"] > 5_000_000 or entry["method"] != 8: raise ValueError("Footprint member fails limits")
    header = range_bytes(url, entry["offset"], entry["offset"] + 1023)
    fields = struct.unpack_from("<4s5H3L2H", header)
    if fields[0] != b"PK\x03\x04": raise ValueError("Invalid local ZIP header")
    start = entry["offset"] + 30 + fields[-2] + fields[-1]
    compressed = range_bytes(url, start, start + entry["compressed_size"] - 1)
    data = zlib.decompress(compressed, -15)
    if len(data) != entry["size"] or binascii.crc32(data) != entry["crc"]: raise ValueError("Footprint member CRC/size mismatch")
    dest = RAW / "zenodo/quang_tri_footprint.geojson"
    dest.write_bytes(data)
    completed = datetime.now(timezone.utc).isoformat()
    dump(META / "footprint-range-provenance.json", {**entry, "archive_url": url, "byte_range": [start, start + len(compressed) - 1], "archive_size": size, "archive_provider_md5": asset["checksum"], "sha256": sha(dest), "retrievedAt": completed, "verification": "ZIP member CRC32 matched; archive MD5 not verified because only ranges were retrieved."})
    dump(dest.with_name(dest.name + ".download.json"), {"url": url, "retrievedAt": completed, "bytes": len(data), "sha256": sha(dest), "httpStatus": 206, "rangeExtraction": True})


def acquire_worldcover():
    fetch("https://esa-worldcover.org/en/data-access", META / "worldcover-access.html", 1_000_000)
    fetch(WORLDCOVER + "?list-type=2&prefix=v200/2021/map/&max-keys=3000", META / "worldcover-s3-map-list.xml", 1_000_000)
    tree = ET.parse(META / "worldcover-s3-map-list.xml")
    ns = {"s": "http://s3.amazonaws.com/doc/2006-03-01/"}
    bounds = json.loads((PROCESSED / "crater-metadata.json").read_text())["bounds"]
    selected = []
    for node in tree.findall("s:Contents", ns):
        key = node.find("s:Key", ns).text
        match = re.search(r"_([NS])(\d{2})([EW])(\d{3})_Map\.tif$", key)
        if not match: continue
        y = int(match[2]) * (1 if match[1] == "N" else -1)
        x = int(match[4]) * (1 if match[3] == "E" else -1)
        if x < bounds[2] and x + 3 > bounds[0] and y < bounds[3] and y + 3 > bounds[1]:
            selected.append({"key": key, "size": int(node.find("s:Size", ns).text), "etag": node.find("s:ETag", ns).text, "bounds": [x, y, x + 3, y + 3]})
    if not selected: raise ValueError("No provider-indexed WorldCover tile intersects verified crater bounds")
    if len(selected) != 1: raise ValueError("Initial pipeline supports a single regional WorldCover tile; mosaic required")
    tile_bounds = selected[0]["bounds"]
    if not (tile_bounds[0] <= bounds[0] < bounds[2] <= tile_bounds[2] and tile_bounds[1] <= bounds[1] < bounds[3] <= tile_bounds[3]):
        raise ValueError("Provider-indexed tile does not fully cover acquired crater extent; complete index/mosaic required")
    dump(META / "worldcover-selected-tiles.json", selected)
    for tile in selected:
        dest = RAW / Path(tile["key"]).name
        if not dest.exists(): fetch(WORLDCOVER + tile["key"], dest, tile["size"])
        if dest.stat().st_size != tile["size"]: raise ValueError("WorldCover byte count mismatch")


def prepare_craters():
    import numpy as np
    from pyproj import Transformer
    record = json.loads((META / "zenodo-record-10629987.json").read_text())
    archive = RAW / "zenodo/predictions.zip"
    asset = verify_zenodo_file(archive, record, "predictions.zip")
    with zipfile.ZipFile(archive) as z:
        for member in z.infolist():
            p = PurePosixPath(member.filename)
            if p.is_absolute() or ".." in p.parts or member.file_size > 600_000_000: raise ValueError("Unsafe ZIP entry")
        name = "predictions/quang_tri/crater_centroids.geojson"
        raw = z.read(name)
        source = RAW / "zenodo/quang_tri_crater_centroids.geojson"
        source.write_bytes(raw)
    data = json.loads(raw)
    if data.get("crs", {}).get("properties", {}).get("name") != "urn:ogc:def:crs:EPSG::32648": raise ValueError("Unrecognized crater CRS")
    features = data["features"]
    if not features: raise ValueError("No crater records")
    xy = np.array([f["geometry"]["coordinates"] for f in features], dtype="float64")
    labels = np.array([f["properties"]["value"] for f in features])
    if xy.shape != (len(features), 2) or not np.isfinite(xy).all(): raise ValueError("Invalid point coordinates")
    if not set(np.unique(labels)).issubset({1, 2, 3, 4, 5}): raise ValueError("Unexpected crater class")
    if any(f["geometry"]["type"] != "Point" for f in features): raise ValueError("Non-point centroid geometry")
    longitude, latitude = Transformer.from_crs(32648, 4326, always_xy=True).transform(xy[:, 0], xy[:, 1])
    ids = np.arange(len(features), dtype="int64")
    index_temp = PROCESSED / "craters.tmp.npz"
    np.savez_compressed(index_temp, id=ids, x=xy[:, 0], y=xy[:, 1], longitude=longitude, latitude=latitude, value=labels.astype("uint8"))
    index_temp.replace(PROCESSED / "craters.npz")
    # Input has no provider ID. Stable ID is the exact zero-based original row index.
    out = PROCESSED / "craters.geojson"
    temporary = out.with_name(out.name + ".tmp")
    with temporary.open("w") as f:
        f.write('{"type":"FeatureCollection","features":[')
        for i in range(len(features)):
            feature = {"type": "Feature", "id": i, "properties": {"source_index": i, "value": int(labels[i])}, "geometry": {"type": "Point", "coordinates": [round(float(longitude[i]), 7), round(float(latitude[i]), 7)]}}
            if i: f.write(",")
            f.write(json.dumps(feature, separators=(",", ":")))
        f.write("]}")
    temporary.replace(out)
    # A compact 1 km occupied-cell overview is derived from every original point.
    # It carries counts, never a safety/density surface. The API serves original
    # centroids in a bounded viewport at detailed zoom levels.
    cells = np.floor(xy / 1000).astype("int64")
    unique_cells, inverse, counts = np.unique(cells, axis=0, return_inverse=True, return_counts=True)
    grid = []
    project = Transformer.from_crs(32648, 4326, always_xy=True)
    for k, ((gx, gy), count) in enumerate(zip(unique_cells, counts)):
        x0, y0 = int(gx) * 1000, int(gy) * 1000
        corners = [(x0, y0), (x0 + 1000, y0), (x0 + 1000, y0 + 1000), (x0, y0 + 1000), (x0, y0)]
        ring = [[round(v, 7) for v in project.transform(x, y)] for x, y in corners]
        grid.append({"type": "Feature", "id": f"utm48n-{gx}-{gy}", "properties": {"count": int(count), "grid_size_m": 1000, "method": "Count of original centroid records in EPSG:32648 aligned 1 km cells"}, "geometry": {"type": "Polygon", "coordinates": [ring]}})
    grid_temp = DERIVED / "crater-grid.geojson.tmp"
    grid_temp.write_text(json.dumps({"type": "FeatureCollection", "features": grid}, separators=(",", ":")))
    grid_temp.replace(DERIVED / "crater-grid.geojson")
    bounds = [float(longitude.min()), float(latitude.min()), float(longitude.max()), float(latitude.max())]
    metadata = {"count": len(features), "bounds": bounds, "originalCRS": "EPSG:32648", "outputCRS": "EPSG:4326", "classField": "value", "sourceHasIds": False, "stableIdMethod": "Zero-based record index in predictions/quang_tri/crater_centroids.geojson", "duplicatesByExactCoordinate": int(len(features) - len(np.unique(xy, axis=0))), "providerChecksum": asset["checksum"], "archiveSHA256": sha(archive), "canonicalSHA256": sha(out), "classes": CRATER_CLASSES, "overviewGridCells": len(grid), "overviewGridCountSum": int(counts.sum())}
    dump(PROCESSED / "crater-metadata.json", metadata)
    return metadata


def prepare_coverage():
    from shapely.geometry import shape, mapping
    from shapely.ops import transform
    from pyproj import Transformer
    source = RAW / "zenodo/quang_tri_footprint.geojson"
    data = json.loads(source.read_text())
    if data.get("crs", {}).get("properties", {}).get("name") != "urn:ogc:def:crs:EPSG::32648": raise ValueError("Unrecognized coverage CRS")
    geometry = shape(data["features"][0]["geometry"])
    if not geometry.is_valid or geometry.is_empty: raise ValueError("Invalid published footprint")
    project = Transformer.from_crs(32648, 4326, always_xy=True).transform
    canonical = transform(project, geometry)
    def collection(g): return {"type": "FeatureCollection", "features": [{"type": "Feature", "id": "kh9-quang-tri-1973-valid-imagery", "properties": {"name": "Verified KH-9 valid imagery footprint", "observation_date": "1973-03-20", "isProvinceBoundary": False}, "geometry": mapping(g)}]}
    dump(PROCESSED / "coverage.geojson", collection(canonical))
    dump(DERIVED / "coverage.geojson", collection(transform(project, geometry.simplify(30, preserve_topology=True))))
    return {"verified": True, "path": "data/processed/coverage.geojson", "geojsonUrl": "/api/data/coverage.geojson", "areaSquareMeters": geometry.area, "method": "Published imagery footprint; EPSG:32648 area; display-only simplification 30 m with topology preserved", "source": "data/0_data_processing/quang_tri/footprint.geojson in Zenodo data.zip", "sha256": sha(source), "bounds": list(canonical.bounds)}


def prepare_worldcover():
    import numpy as np
    import rasterio
    from rasterio.windows import from_bounds
    from rasterio.enums import Resampling
    from PIL import Image
    bounds = json.loads((PROCESSED / "crater-metadata.json").read_text())["bounds"]
    inputs = list(RAW.glob("ESA_WorldCover_10m_2021_v200_*_Map.tif"))
    if len(inputs) != 1: raise ValueError("One verified WorldCover tile is required")
    source = inputs[0]
    index = ET.parse(META / "worldcover-s3-map-list.xml")
    ns = {"s": "http://s3.amazonaws.com/doc/2006-03-01/"}
    tile = next((n for n in index.findall("s:Contents", ns) if n.find("s:Key", ns).text.endswith("/" + source.name)), None)
    if tile is None or source.stat().st_size != int(tile.find("s:Size", ns).text): raise ValueError("WorldCover file absent from saved provider index or has incorrect size")
    dump(META / "worldcover-selected-tiles.json", [{"key": tile.find("s:Key", ns).text, "size": int(tile.find("s:Size", ns).text), "etag": tile.find("s:ETag", ns).text, "verification": "Byte count matched provider index; local SHA256 recorded; multipart ETag is not a verified MD5"}])
    with rasterio.open(source) as ds:
        if ds.crs.to_epsg() != 4326 or ds.count != 1 or ds.dtypes != ("uint8",): raise ValueError("Unexpected WorldCover CRS/band/dtype")
        if ds.nodata not in (0, None): raise ValueError("Unexpected WorldCover nodata")
        if not (ds.bounds.left <= bounds[0] < bounds[2] <= ds.bounds.right and ds.bounds.bottom <= bounds[1] < bounds[3] <= ds.bounds.top): raise ValueError("WorldCover lacks full coverage of acquired crater extent")
        if any(abs(pixel - 1 / 12000) > 1e-10 for pixel in ds.res): raise ValueError("Unexpected WorldCover pixel size")
        # Cropped bounding box is display/acquisition extent, never the study footprint.
        padding = 0.01
        window = from_bounds(bounds[0] - padding, bounds[1] - padding, bounds[2] + padding, bounds[3] + padding, ds.transform).round_offsets().round_lengths()
        window = window.intersection(rasterio.windows.Window(0, 0, ds.width, ds.height))
        values = ds.read(1, window=window)
        if not set(np.unique(values)).issubset({0, *[c["value"] for c in LAND_CLASSES]}): raise ValueError("Unexpected WorldCover labels")
        profile = ds.profile.copy()
        profile.update(width=values.shape[1], height=values.shape[0], transform=ds.window_transform(window), nodata=0, compress="deflate", tiled=True)
        target = PROCESSED / "worldcover.tif"
        target_temp = PROCESSED / "worldcover.tmp.tif"
        with rasterio.open(target_temp, "w", **profile) as output:
            output.write(values, 1)
            output.write_colormap(1, ds.colormap(1))
        target_temp.replace(target)
    with rasterio.open(target) as ds:
        height = min(1600, ds.height)
        width = round(ds.width * height / ds.height)
        display = ds.read(1, out_shape=(height, width), resampling=Resampling.nearest)
        rgba = np.zeros((height, width, 4), dtype="uint8")
        for c in LAND_CLASSES:
            rgba[display == c["value"]] = [int(c["color"][i:i+2], 16) for i in (1, 3, 5)] + [255]
        image_temp = DERIVED / "worldcover.png.tmp"
        Image.fromarray(rgba).save(image_temp, format="PNG")
        image_temp.replace(DERIVED / "worldcover.png")
        b = list(ds.bounds)
        result = {"bounds": b, "rasterCoordinates": [[b[0], b[3]], [b[2], b[3]], [b[2], b[1]], [b[0], b[1]]], "shape": [ds.height, ds.width], "crs": str(ds.crs), "pixelSizeDegrees": list(ds.res), "nodata": ds.nodata, "rawSHA256": sha(source), "canonicalSHA256": sha(target), "displayResampling": "nearest", "displayShape": [height, width], "classValues": [int(v) for v in np.unique(values)]}
    # The default display uses the documented pre-2025 province reference.
    # This never changes the full-resolution canonical analysis geometry.
    from prepare_pre2025_boundary import SOURCE as PRE2025_SOURCE, prepare_pre2025_display
    if PRE2025_SOURCE.exists():
        try:
            result.update(prepare_pre2025_display(LAND_CLASSES))
        except Exception as exc:
            result["displayClip"] = {"status": "unavailable", "reason": str(exc)}
            print(f"Pre-2025 province display clipping unavailable; original raster display retained: {exc}")
    return result


def write_manifest(craters, coverage, landcover, errors):
    now = datetime.now(timezone.utc).isoformat()
    record = json.loads((META / "zenodo-record-10629987.json").read_text()) if (META / "zenodo-record-10629987.json").exists() else {}
    commit = json.loads((META / "research-commit.json").read_text()).get("sha") if (META / "research-commit.json").exists() else None
    common = {"access": "public", "acquisition": "ready", "retrieved_at": now, "retrieval_date": now, "capabilities": {"canRender": True, "canInspect": True, "canAnalyze": True}, "license": "CC BY 4.0", "coverage": "partial"}
    layers = []
    if craters:
        layers.append({**common, "id": "zenodo-crater-predictions", "name": "Historical crater detections", "cluster": "History", "importance": 3, "dataNature": "predicted", "type": "geojson", "canonicalPath": "data/processed/craters.geojson", "arrayPath": "data/processed/craters.npz", "indexPath": "data/processed/craters.npz", "render": {"type": "crater-index", "gridUrl": "/api/data/crater-grid.geojson", "pointsUrl": "/api/craters/display"}, "coverageUrl": "/api/data/coverage.geojson" if coverage else None, "studyCoveragePath": "data/processed/coverage.geojson" if coverage else None, "bounds": craters["bounds"], "version": "zenodo-10629987-v1.0.0", "release_version": "1.0.0", "publication_date": "2024-02-08", "observation_period": "1973-03-20", "availableYears": [1973], "classField": "value", "classes": CRATER_CLASSES, "featureCount": craters["count"], "originalCRS": "EPSG:32648", "checksum": craters["archiveSHA256"], "providerChecksum": craters["providerChecksum"], "source_url": "https://zenodo.org/records/10629987", "raw_asset_url": "https://zenodo.org/api/records/10629987/files/predictions.zip/content", "publisher": "Barthelme, Darbyshire, Spracklen & Watmough / Zenodo", "attribution": "Barthelme et al. (2024), Zenodo 10629987, CC BY 4.0", "description": "Predicted historical crater centroids detected from KH-9 imagery acquired 20 March 1973 in the Quảng Trị study area.", "resolution": "1 m input imagery; positional and detection uncertainty not per-feature quantified", "limitations": ["Historical detections are not current UXO locations, clearance records or safety assessments.", "No per-feature confidence field exists in the source.", "Centroids and polygons represent the same detections and must not be added together.", "Source has no IDs; stable IDs preserve original zero-based centroid row order."], "processing_steps": ["Verified provider MD5 and ZIP paths", "Selected predictions/quang_tri/crater_centroids.geojson only", "Validated EPSG:32648 coordinates and class labels 1–5", "Assigned stable original row-index IDs", "Transformed centroids EPSG:32648 to EPSG:4326; preserved original coordinates in NPZ", "Preserved full-resolution canonical data separately from map display"], "research_code_commit": commit})
    if landcover:
        layers.append({**common, "id": "esa-worldcover", "name": "Land cover · 2021", "cluster": "Land", "importance": 2, "dataNature": "classified", "type": "raster", "rasterPath": "data/processed/worldcover.tif", "imageUrl": "/api/data/worldcover.png", "rasterCoordinates": landcover["rasterCoordinates"], "imageCoordinates": landcover["rasterCoordinates"], "render": {"type": "image", "url": "/api/data/worldcover.png", "coordinates": landcover["rasterCoordinates"]}, "bounds": landcover["bounds"], "version": "ESA-WorldCover-2021-v200", "release_version": "v200", "publication_date": "2022-10-28", "observation_period": "2021", "availableYears": [2021], "classes": LAND_CLASSES, "checksum": landcover["canonicalSHA256"], "rawChecksum": landcover["rawSHA256"], "source_url": "https://esa-worldcover.org/en/data-access", "raw_asset_url": WORLDCOVER + "v200/2021/map/ESA_WorldCover_10m_2021_v200_N15E105_Map.tif", "publisher": "ESA WorldCover consortium", "attribution": "© ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover consortium", "description": "ESA WorldCover 2021 v200 categorical land-cover baseline, acquired as analytical pixels from the official S3 tile index.", "resolution": "10 m nominal", "nodata": 0, "crs": "EPSG:4326", "limitations": ["Single-year classified baseline supports co-location, not a postwar change trajectory.", "2020 and 2021 algorithm versions differ; this application does not infer change between them.", "Nominal 10 m pixels do not verify individual crater ponds or current building safety.", "Raster crop bounds are not an administrative or imagery-validity boundary."], "processing_steps": ["Read official access terms; CC BY 4.0", "Discovered intersecting N15E105 tile from official v200/2021/map S3 index", "Validated GeoTIFF CRS, band, dtype, nodata and class values", "Cropped analytical pixels without resampling to crater data bounds plus 0.01°", "Generated separately colorized PNG with nearest-neighbor display resampling"], "geometry_or_raster_metadata": landcover})
    for layer_id, reason in errors.items():
        if not any(layer["id"] == layer_id for layer in layers):
            layers.append({"id": layer_id, "acquisition": "failed", "access": "public", "capabilities": {"canRender": False, "canInspect": False, "canAnalyze": False}, "coverage": "unknown", "blocker": reason, "last_acquisition_attempt": now, "manual_setup": {"destination": "data/raw/zenodo/predictions.zip" if layer_id == "zenodo-crater-predictions" else "data/raw/ESA_WorldCover_10m_2021_v200_N15E105_Map.tif", "expected_format": "Provider predictions ZIP" if layer_id == "zenodo-crater-predictions" else "Original categorical GeoTIFF EPSG:4326", "command": ".venv/bin/python scripts/acquire.py --prepare-only", "unlocks": "Historical centroid rendering and overlap analysis" if layer_id == "zenodo-crater-predictions" else "Land-cover rendering, pixel inspection and crater-centroid overlap"}})
    # These are inspected reference metadata, not ready spatial layers.
    if (META / "edinburgh-imagery.html").exists():
        layers.append({"id": "edinburgh-kh-9-imagery", "acquisition": "not_attempted", "access": "public", "capabilities": {"canRender": False, "canInspect": False, "canAnalyze": False}, "coverage": "unknown", "dataNature": "observed", "publisher": "University of Edinburgh, School of GeoSciences", "observation_period": "1973-03-20", "source_url": "https://doi.org/10.7488/ds/7682", "raw_asset_url": "https://datashare.ed.ac.uk/bitstreams/8804f2f6-2326-425b-ae22-ddb4ca21b12a/download", "access_result": "Metadata and file listing verified; imagery pixels have not been downloaded or validated. Mosaic size 16.53 GB, provider per-scene 8 m overviews approximately 428–438 MB each.", "last_metadata_check": now, "limitations": ["The displayed imagery footprint is the published source footprint, not downloaded historical pixels.", "Imagery display requires a separate tiled preparation route and license verification before serving."]})
    if commit:
        layers.append({"id": "barthelme-analysis-code", "acquisition": "not_attempted", "access": "public", "capabilities": {"canRender": False, "canInspect": False, "canAnalyze": False}, "dataNature": "document", "source_url": "https://github.com/pbarthelme/detecting-vietnam-war-bomb-craters", "version": commit, "release_version": commit, "license": "MIT (code)", "access_result": "README, configuration and current commit metadata inspected. No repository code was executed.", "last_metadata_check": now})
    for layer in layers:
        original = {"zenodo-crater-predictions": RAW / "zenodo/predictions.zip", "esa-worldcover": RAW / "ESA_WorldCover_10m_2021_v200_N15E105_Map.tif"}.get(layer["id"])
        if original and original.exists() and layer["acquisition"] == "ready":
            layer.update(retrieval_info(original))
            prepared = PROCESSED / ("crater-metadata.json" if layer["id"] == "zenodo-crater-predictions" else "worldcover.tif")
            processed_at = datetime.fromtimestamp(prepared.stat().st_mtime, timezone.utc).isoformat()
            layer["validated_at"] = processed_at
            layer["prepared_at"] = processed_at
            layer["processing_timestamp_basis"] = "Local validated/prepared artifact modification time; separate from original HTTP retrieval"
        reference = {"edinburgh-kh-9-imagery": META / "edinburgh-imagery.html", "barthelme-analysis-code": META / "research-commit.json"}.get(layer["id"])
        if reference and reference.exists():
            info = retrieval_info(reference)
            layer["last_metadata_check"] = info["retrieved_at"] or info["retrieval_date"]
            layer["metadata_check_timestamp_basis"] = info["retrieval_timestamp_basis"]
    if coverage:
        coverage.update(retrieval_info(RAW / "zenodo/quang_tri_footprint.geojson"))
    source_guidance = []
    seed = json.loads((ROOT / "handoff/source_catalog.seed.json").read_text())
    ready_ids = {layer["id"] for layer in layers if layer["acquisition"] == "ready"}
    for source in seed["sources"]:
        if source["id"] in ready_ids: continue
        if source["suggested_resource_kind"] not in ("dataset_candidate", "requested_records", "viewer", "planned_fieldwork"): continue
        source_id = source["id"]
        access = source["catalogue_access"].lower()
        requirement = {"account": "A provider account or an authorized original file supplied by the user. Login has not been tested.", "request": "A licensed raw spatial export supplied by the custodian. No request has been sent.", "viewer": "A licensed raw GIS export. Viewer screenshots or RGB web tiles cannot supply analytical values.", "research": "Verify the source, permission and a real acquisition route before obtaining records.", "extract": "A licensed original spatial file with documented georeferencing; narrative place names are insufficient."}.get(access, "A provider original with verified license, dates, CRS and coverage. No credentials are assumed.")
        expected = "Provider's analytical GeoTIFF or vector GeoJSON/GeoPackage/shapefile export; exact schema and units still require discovery"
        filename = "ORIGINAL_FILE.tif"
        if source_id == "edinburgh-kh-9-imagery": expected = "Provider GeoTIFF, EPSG:32648; original 1 m mosaic or provider 8 m per-scene overview, with license verified"; filename = "D3C1205-100113A009-8mpp.tif"
        elif source_id == "thor-bombing-records": expected = "Provider CSV, original mission/date/coordinate fields plus documented corrections and CRS"; filename = "thor_data_vietnam.csv"
        elif source["suggested_resource_kind"] in ("requested_records", "planned_fieldwork"): expected = "Custodian-approved GeoJSON, GeoPackage/shapefile ZIP or georeferenced CSV with stable IDs, observation dates, CRS and license"; filename = "AUTHORIZED_EXPORT.geojson"
        elif source_id in ("openstreetmap-vietnam", "geoboundaries-vietnam"): expected = "Original provider vector export (GeoJSON or shapefile ZIP), license, CRS, vintage and attribution"; filename = "ORIGINAL_EXPORT.geojson"
        destination = f"data/raw/manual/{source_id}/{filename}"
        source_guidance.append({"id": source_id, "access_result": "Not attempted in this implementation. Catalogue access labels are earlier editorial metadata, not a fresh endpoint test." if source_id != "edinburgh-kh-9-imagery" else "Metadata verified 2026-11-05; imagery pixels not downloaded, license not yet validated for serving.", "manual_setup": {"source": source["source_url"], "attempted_route": "No acquisition attempt" if source_id != "edinburgh-kh-9-imagery" else "DOI resolved and file listing inspected; pixel download not attempted", "required": requirement, "expected_format": expected, "destination": destination, "command": f".venv/bin/python scripts/validate_source.py {source_id} {destination}", "unlocks": "File structure/CRS/fields/checksum validation only. Rendering and analysis remain disabled until license, dates, coverage and a source-specific preparation adapter are verified.", "validation_limitations": "Validator supports GeoTIFF, GeoJSON, ZIP directory inspection, CSV and PDF. Convert other formats with a documented provider/tool workflow; ZIP inspection does not imply member datasets are validated."}})
    manifest = {"schemaVersion": "1.0", "generatedAt": now, "layers": layers, "sources": source_guidance, "studyCoverage": coverage, "initialBounds": coverage["bounds"] if coverage else craters["bounds"] if craters else None, "notes": ["37 catalogue entries are source metadata, not 37 downloaded layers.", "Verified study scope is the published KH-9 valid imagery footprint, not a province outline.", "Full canonical datasets drive analysis; map styles and viewport do not alter full-scope totals."], "researchCodeCommit": commit}
    dump(ROOT / "data/manifest.json", manifest)
    attempts = []
    for layer in layers:
        if layer["acquisition"] == "not_attempted": continue
        attempts.append({"sourceId": layer["id"], "source": layer.get("source_url"), "attemptedAt": layer.get("retrieved_at") or layer.get("retrieval_date") or layer.get("last_acquisition_attempt"), "timestampBasis": layer.get("retrieval_timestamp_basis"), "validatedAt": layer.get("validated_at"), "status": layer["acquisition"], "route": layer.get("raw_asset_url"), "sha256": layer.get("checksum"), "providerChecksum": layer.get("providerChecksum"), "reason": layer.get("blocker"), "manualSetup": layer.get("manual_setup")})
    report = {"generatedAt": now, "attempts": attempts, "coverage": coverage, "referenceDiscovery": {"edinburgh-kh-9-imagery": {"status": "metadata_verified_pixels_not_acquired", "url": "https://doi.org/10.7488/ds/7682", "observationDate": "1973-03-20", "asset": "quang-tri-aft-1mpp.tif", "size": "16.53 GB", "reason": "The first working slice uses validated crater predictions and the published valid-imagery footprint. Historical raster pixels were not downloaded. Provider offers 8 m per-scene overviews, each approximately 428–438 MB; a tiled preprocessing route is needed for optional historical imagery display."}, "barthelme-analysis-code": {"status": "reference_metadata_inspected", "commit": commit, "files": ["README.md", "config.yaml"], "executed": False}}, "unattemptedSourceCount": 33, "environmentAccess": {"date": "2026-11-05", "initialSandboxAttempts": {"urls": [ZENODO, "https://zenodo.org/records/10629987", "https://raw.githubusercontent.com/pbarthelme/detecting-vietnam-war-bomb-craters/main/README.md"], "result": "URLError: [Errno 8] nodename nor servname provided, or not known", "resolution": "Retried through approved network execution; all three succeeded. This was an execution-environment restriction, not a provider denial."}}}
    dump(ROOT / "DATA_ACCESS_REPORT.json", report)
    dump(ROOT / "data/manifests/acquisition.json", report)
    lines = ["# Data access report", "", f"Generated from acquisition and validation: {now}.", "", "The source catalogue contains 37 entries. Only the datasets explicitly marked ready below are acquired and validated. No agency was contacted, no account was created, and no synthetic data are used.", ""]
    for layer in layers:
        lines += [f"## {layer['id']}", "", f"Status: **{layer['acquisition']}**.", "", f"Source: {layer.get('source_url', 'See source catalogue')}.", f"Verified asset route: {layer.get('raw_asset_url', 'Not acquired')}.", f"Observation: {layer.get('observation_period', 'Unknown')}; license: {layer.get('license', 'Not verified')}.", f"SHA-256: `{layer.get('checksum', 'Not acquired')}`.", ""]
        if layer.get("retrieval_date"):
            lines += [f"Original retrieval date: {layer['retrieval_date']}. {layer['retrieval_timestamp_basis']}", f"Prepared/validated artifact time: {layer['prepared_at']}. {layer['processing_timestamp_basis']}.", ""]
        if layer.get("last_metadata_check"):
            lines += [f"Metadata check date/time: {layer['last_metadata_check']}. {layer['metadata_check_timestamp_basis']}", ""]
        if layer.get("providerChecksum"): lines += [f"Provider checksum verified: `{layer['providerChecksum']}`.", ""]
        for step in layer.get("processing_steps", []): lines.append(f"- {step}")
        if layer.get("blocker"): lines += ["", layer["blocker"], "", json.dumps(layer["manual_setup"], indent=2)]
        lines.append("")
    if coverage:
        lines += ["## Verified study scope", "", "The provider's Quảng Trị valid KH-9 imagery footprint was extracted from `data/0_data_processing/quang_tri/footprint.geojson` in the published `data.zip` using its central directory and HTTP byte ranges. The archive is 1.85 GB; only its index and the approximately 614 KB compressed footprint member were retrieved. The member size and CRC32 were verified. The whole-archive MD5 was **not** verified, since the full archive was not fetched. Exact byte ranges and member CRC are retained in `data/raw/metadata/footprint-range-provenance.json`.", "", "The full-resolution footprint remains canonical. A separate 30 m topology-preserving simplification is for display only. It is labelled valid imagery coverage, never a province boundary.", ""]
    lines += ["## Historical image pixels", "", "Edinburgh's authoritative DOI resolves and metadata confirms 20 March 1973. Its 16.53 GB Quảng Trị mosaic and 428–438 MB per-scene 8 m overviews were discovered but not downloaded. This is optional display work, not a blocker for the centroid/WorldCover analysis. Metadata is preserved in `data/raw/metadata/edinburgh-imagery.html`.", "", "## Workflow reference", "", f"Research README and configuration were inspected at commit `{commit}`. No repository code was executed.", "", "## Environment access", "", "Initial sandbox urllib attempts for the Zenodo record API, landing page and GitHub README failed with `URLError: [Errno 8] nodename nor servname provided, or not known`. Approved network execution subsequently retrieved all three. This was an execution-environment restriction, not provider denial.", "", "## Other catalogue sources", "", "33 catalogue entries have not been acquired or inspected in this initial slice, in addition to two metadata/reference-only inspections and two acquired analytical datasets. Their prior catalogue access labels are not fresh API tests. Request/account/viewer/document sources remain unavailable as analytical layers. No clearance data, THOR records, population, surface-water history or forest time series is claimed loaded.", "", "## Reproduce", "", "```sh", ".venv/bin/python scripts/acquire.py", "# Revalidate and prepare previously acquired originals without network:", ".venv/bin/python scripts/acquire.py --prepare-only", "```", ""]
    (ROOT / "DATA_ACCESS_REPORT.md").write_text("\n".join(lines))
    if landcover and landcover.get("displayClip", {}).get("status") == "ready":
        from clip_worldcover import apply_to_manifest, update_reports
        boundary_source = apply_to_manifest(landcover)
        update_reports(landcover, boundary_source)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare-only", action="store_true", help="Never use network; validate existing originals and rebuild derivatives")
    args = parser.parse_args()
    for directory in [RAW / "zenodo", META, PROCESSED, DERIVED]: directory.mkdir(parents=True, exist_ok=True)
    errors = {}
    craters = coverage = landcover = None
    try:
        if not args.prepare_only: acquire_craters()
        craters = prepare_craters()
        print(f"Validated {craters['count']:,} Quảng Trị crater centroids")
    except Exception as exc:
        errors["zenodo-crater-predictions"] = str(exc)
        print(f"Crater acquisition unavailable: {exc}")
    if craters:
        try:
            if not args.prepare_only and not (RAW / "zenodo/quang_tri_footprint.geojson").exists(): acquire_footprint()
            coverage = prepare_coverage()
            print("Validated published imagery footprint")
        except Exception as exc:
            errors["study-coverage"] = str(exc)
            print(f"Study coverage unavailable; whole-study density disabled: {exc}")
    # A failed crater refresh must not block an existing verified land-cover slice.
    try:
        if not args.prepare_only: acquire_worldcover()
        landcover = prepare_worldcover()
        print("Validated WorldCover 2021 v200 analytical crop")
    except Exception as exc:
        errors["esa-worldcover"] = str(exc)
        print(f"WorldCover unavailable: {exc}")
    write_manifest(craters, coverage, landcover, errors)
    print("Wrote data/manifest.json and DATA_ACCESS_REPORT.md/json")
    return 0 if craters and landcover else 1


if __name__ == "__main__": raise SystemExit(main())
