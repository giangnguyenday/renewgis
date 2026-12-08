#!/usr/bin/env python3
"""Inspect a manually obtained source file without enabling an unverified layer.

This validates file structure and records a checksum. Source terms, observation
period, domain coverage and a dataset-specific analytical adapter still require
review before rendering or analysis capabilities can be enabled.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_id", help="Exact ID from handoff/source_catalog.seed.json")
    parser.add_argument("file", type=Path, help="Manually obtained original file under data/raw/manual/SOURCE_ID/")
    args = parser.parse_args()
    sources = json.loads((ROOT / "handoff/source_catalog.seed.json").read_text())["sources"]
    source = next((s for s in sources if s["id"] == args.source_id), None)
    if source is None: parser.error("Unknown catalogue source ID")
    path = args.file.resolve()
    directory = (ROOT / "data/raw/manual" / args.source_id).resolve()
    if not path.is_relative_to(directory) or not path.is_file():
        parser.error(f"Place the original file inside {directory}")
    if path.stat().st_size > 20_000_000_000: parser.error("File exceeds 20 GB validation limit")
    with path.open("rb") as stream: prefix = stream.read(256).lstrip().lower()
    if prefix.startswith((b"<!doctype html", b"<html")): parser.error("HTML/login pages are not datasets")
    suffix = path.suffix.lower()
    metadata = {}
    if suffix in (".tif", ".tiff"):
        import rasterio
        with rasterio.open(path) as ds:
            if ds.crs is None: parser.error("Raster CRS is missing")
            metadata = {"format": "GeoTIFF", "crs": str(ds.crs), "bounds": list(ds.bounds), "bands": ds.count, "width": ds.width, "height": ds.height, "dtype": list(ds.dtypes), "nodata": ds.nodata, "resolution": list(ds.res), "tags": ds.tags()}
    elif suffix in (".geojson", ".json"):
        if path.stat().st_size > 800_000_000: parser.error("GeoJSON exceeds 800 MB validation limit")
        from shapely.geometry import shape
        data = json.loads(path.read_text())
        features = data.get("features", []) if data.get("type") == "FeatureCollection" else [data]
        if not features: parser.error("GeoJSON contains no features")
        for feature in features:
            geometry = shape(feature.get("geometry", feature))
            if geometry.is_empty or not geometry.is_valid: parser.error("GeoJSON has invalid or empty geometry")
        metadata = {"format": "GeoJSON", "features": len(features), "declaredCRS": data.get("crs", "GeoJSON RFC7946 WGS84 assumed; verify source"), "fields": list(features[0].get("properties", {}))}
    elif suffix == ".zip":
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > 50_000: parser.error("ZIP exceeds 50,000-entry limit")
            for member in entries:
                if PurePosixPath(member.filename).is_absolute() or ".." in PurePosixPath(member.filename).parts:
                    parser.error("Unsafe ZIP paths")
                if member.file_size > 20_000_000_000: parser.error("ZIP member exceeds 20 GB limit")
            metadata = {"format": "ZIP", "members": [{"name": e.filename, "size": e.file_size, "crc32": e.CRC} for e in entries], "contentValidation": "Directory inspected only; no extraction or dataset readiness implied"}
    elif suffix == ".pdf":
        if not prefix.startswith(b"%pdf-"): parser.error("Not a PDF")
        metadata = {"format": "PDF", "spatialCapabilities": False}
    elif suffix == ".csv":
        import csv
        with path.open(newline="", encoding="utf-8-sig") as stream:
            reader = csv.reader(stream)
            header = next(reader)
            row_count = sum(1 for _ in reader)
        metadata = {"format": "CSV", "fields": header, "rows": row_count, "spatialCapabilities": "Requires documented coordinates/CRS and a source-specific adapter"}
    else:
        parser.error("Supported inspection formats: GeoTIFF, GeoJSON, ZIP, CSV, PDF")
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""): checksum.update(chunk)
    result = {"sourceId": args.source_id, "sourceUrl": source["source_url"], "file": str(path.relative_to(ROOT)), "bytes": path.stat().st_size, "sha256": checksum.hexdigest(), "metadata": metadata, "status": "structure_validated_pending_source_review", "capabilities": {"canRender": False, "canInspect": False, "canAnalyze": False}, "next": "Verify license, dates, study coverage, units/nodata/class definitions and implement a dataset-specific preparation adapter. This command does not mark the source ready."}
    output = ROOT / "data/manifests" / f"manual-validation-{args.source_id}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__": main()
