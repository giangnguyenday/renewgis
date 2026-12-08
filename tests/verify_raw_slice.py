#!/usr/bin/env python3
"""Cross-check a real selected-area analysis against ORIGINAL provider assets.

This integration check never creates data fixtures or puts data into app paths.
Run from the project root: .venv/bin/python tests/verify_raw_slice.py
"""
from collections import Counter
import json
from pathlib import Path
import sys
import zipfile

import numpy as np
from pyproj import Transformer
import rasterio

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
BOUNDS = [106.995, 16.795, 107.005, 16.805]


def original_measurements():
    with zipfile.ZipFile(ROOT / 'data/raw/zenodo/predictions.zip') as archive:
        features = json.loads(archive.read(
            'predictions/quang_tri/crater_centroids.geojson'))['features']
    xy = np.asarray([feature['geometry']['coordinates'] for feature in features])
    project = Transformer.from_crs('EPSG:32648', 'EPSG:4326', always_xy=True)
    lng, lat = project.transform(xy[:, 0], xy[:, 1])
    west, south, east, north = BOUNDS
    included = ((lng >= west) & (lng <= east) & (lat >= south) & (lat <= north))
    rows = np.flatnonzero(included)
    classes = Counter(int(features[i]['properties']['value']) for i in rows)
    with rasterio.open(ROOT / 'data/raw/ESA_WorldCover_10m_2021_v200_N15E105_Map.tif') as raster:
        pixels = list(raster.sample(list(zip(lng[included], lat[included])), masked=True))
    labels = [None if np.ma.is_masked(pixel[0]) else int(pixel[0]) for pixel in pixels]
    return {
        'count': len(rows), 'rowIds': {str(i) for i in rows}, 'classes': classes,
        'landcover': Counter(value for value in labels if value is not None),
        'valid': sum(value is not None for value in labels),
        'missing': sum(value is None for value in labels),
    }


def main():
    # Expected values are measured from the immutable acquired provider versions.
    raw = original_measurements()
    assert raw['count'] == 237
    assert raw['classes'] == {1: 102, 2: 85, 3: 4, 4: 15, 5: 31}
    assert raw['landcover'] == {10: 83, 30: 26, 40: 105, 50: 10, 60: 7, 80: 6}
    assert raw['valid'] == 237 and raw['missing'] == 0

    # Import the service only after independent raw-source measurements are complete.
    from fastapi.testclient import TestClient
    from server.main import app

    west, south, east, north = BOUNDS
    aoi = {'type': 'Polygon', 'coordinates': [[[west, south], [east, south],
            [east, north], [west, north], [west, south]]]}
    with TestClient(app) as client:
        response = client.post('/api/analysis', json={
            'layerIds': ['zenodo-crater-predictions', 'esa-worldcover'],
            'scope': 'drawn', 'aoi': aoi,
        })
        assert response.status_code == 200, response.text
        evidence = response.json()
        metrics = {metric['id']: metric for metric in evidence['metrics']}
        assert metrics['crater-count']['value'] == raw['count']
        assert set(evidence['supportingFeatureIds']) == raw['rowIds']
        for label, count in raw['classes'].items():
            assert metrics[f'crater-class-{label}']['value'] == count
        for label, count in raw['landcover'].items():
            item = metrics[f'crater-landcover-{label}']
            assert item['value'] == count
            assert item['denominator'] == raw['valid']
        assert evidence['coverage']['validCraterSamples'] == raw['valid']
        assert evidence['coverage']['missingCraterSamples'] == raw['missing']
        for fmt in ['json', 'csv', 'geojson']:
            export = client.get(f"/api/analysis/{evidence['id']}/export?format={fmt}")
            assert export.status_code == 200
        print(json.dumps({'analysisId': evidence['id'], 'count': raw['count'],
            'validSamples': raw['valid'], 'missingSamples': raw['missing'],
            'landcoverCounts': dict(raw['landcover']),
            'originalRowIdsMatch': True, 'exports': ['json', 'csv', 'geojson']}, indent=2))


if __name__ == '__main__':
    main()
