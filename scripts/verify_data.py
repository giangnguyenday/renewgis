#!/usr/bin/env python3
"""Independently reproduce the first overlap directly from provider originals.

Uses the original ZIP, UTM footprint and whole provider WorldCover tile, not
canonical derivatives, display assets, viewport endpoints or application caches.
"""
from pathlib import Path
import hashlib
import json
import zipfile

import numpy as np
from pyproj import Transformer
import rasterio
from shapely import intersects_xy
from shapely.geometry import shape

ROOT = Path(__file__).resolve().parents[1]


def counts(values):
    unique, count = np.unique(values, return_counts=True)
    return {str(int(k)): int(v) for k, v in zip(unique, count)}


def sample_pixels(path, longitude, latitude):
    with rasterio.open(path) as ds:
        rows, cols = rasterio.transform.rowcol(ds.transform, longitude, latitude)
        rows, cols = np.asarray(rows), np.asarray(cols)
        if np.any((rows < 0) | (rows >= ds.height) | (cols < 0) | (cols >= ds.width)):
            raise ValueError("Centroid outside analytical raster extent")
        r0, r1 = int(rows.min()), int(rows.max()) + 1
        c0, c1 = int(cols.min()), int(cols.max()) + 1
        window = rasterio.windows.Window(c0, r0, c1 - c0, r1 - r0)
        return ds.read(1, window=window)[rows - r0, cols - c0]


def main():
    archive = ROOT / "data/raw/zenodo/predictions.zip"
    expected = "c79cd869f7d5bb7bfc0e976c0ff7c783"
    if hashlib.md5(archive.read_bytes()).hexdigest() != expected:
        raise ValueError("Original prediction archive does not match provider MD5")
    with zipfile.ZipFile(archive) as z:
        data = json.loads(z.read("predictions/quang_tri/crater_centroids.geojson"))
    xy = np.asarray([f["geometry"]["coordinates"] for f in data["features"]])
    labels = np.asarray([int(f["properties"]["value"]) for f in data["features"]])
    footprint = shape(json.loads((ROOT / "data/raw/zenodo/quang_tri_footprint.geojson").read_text())["features"][0]["geometry"])
    mask = intersects_xy(footprint, xy[:, 0], xy[:, 1])
    longitude, latitude = Transformer.from_crs(32648, 4326, always_xy=True).transform(xy[:, 0], xy[:, 1])
    original = sample_pixels(ROOT / "data/raw/ESA_WorldCover_10m_2021_v200_N15E105_Map.tif", longitude, latitude)
    crop = sample_pixels(ROOT / "data/processed/worldcover.tif", longitude, latitude)
    if not np.array_equal(original, crop):
        raise ValueError("Prepared analytical crop changes sampled categorical values")
    index = np.load(ROOT / "data/processed/craters.npz")
    if not np.array_equal(index["id"], np.arange(len(xy))) or not np.array_equal(index["value"], labels):
        raise ValueError("Canonical IDs/classes differ from original row identities")
    if not np.array_equal(index["x"], xy[:, 0]) or not np.array_equal(index["y"], xy[:, 1]):
        raise ValueError("Canonical original coordinates differ")
    grid = json.loads((ROOT / "data/derived/crater-grid.geojson").read_text())
    if sum(f["properties"]["count"] for f in grid["features"]) != len(xy):
        raise ValueError("Overview grid counts do not conserve source records")
    result = {
        "method": "Independent original Zenodo centroid coordinates, original EPSG:32648 footprint and original WorldCover tile pixel lookup; nearest categorical cell, no display assets",
        "countInVerifiedFootprint": int(mask.sum()),
        "countOutsideVerifiedFootprint": int((~mask).sum()),
        "craterClasses": counts(labels[mask]),
        "worldcoverClassCounts": counts(original[mask]),
        "missingLandcoverValues": int((original[mask] == 0).sum()),
        "analyticalCropMatchesOriginalAtAllCentroids": True,
        "canonicalIndexMatchesOriginalRowsAndValues": True,
        "overviewCountSumMatchesOriginal": True,
        "reproduce": ".venv/bin/python scripts/verify_data.py",
    }
    output = ROOT / "data/manifests/independent-overlap-check.json"
    output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__": main()
