"""Temporary boundary fixtures verify geometry inspection and registered-path limits."""
import json

import pytest
from fastapi.testclient import TestClient

from server import catalog as catalog_module
from server import main


@pytest.fixture
def boundary_asset(monkeypatch, tmp_path):
    processed = tmp_path / 'data' / 'processed'
    processed.mkdir(parents=True)
    path = processed / 'TEST_ONLY_BOUNDARIES.geojson'
    polygon = [[[106.9, 16.8], [107.0, 16.8], [107.0, 16.9], [106.9, 16.9], [106.9, 16.8]]]
    island = [[[107.1, 17.0], [107.11, 17.0], [107.11, 17.01], [107.1, 17.01], [107.1, 17.0]]]
    data = {
        'type': 'FeatureCollection',
        'features': [
            {'type': 'Feature', 'id': 'district-mainland',
             'geometry': {'type': 'Polygon', 'coordinates': polygon},
             'properties': {'name': 'Test-only district', 'original': {'code': 'test-a'}}},
            {'type': 'Feature', 'id': 'district-islands',
             'geometry': {'type': 'MultiPolygon', 'coordinates': [polygon, island]},
             'properties': {'name': 'Test-only islands', 'original': {'code': 'test-b'}}},
        ],
    }
    path.write_text(json.dumps(data))
    layer = {
        'id': 'test-only-districts',
        'acquisition': 'ready',
        'capabilities': {'canRender': True, 'canInspect': True, 'canAnalyze': False},
        'render': {'type': 'administrative-boundary'},
        'canonicalPath': 'data/processed/TEST_ONLY_BOUNDARIES.geojson',
    }
    monkeypatch.setattr(catalog_module, 'ROOT', tmp_path)
    monkeypatch.setattr(catalog_module, 'DATA', tmp_path / 'data')
    monkeypatch.setattr(main, 'layer_by_id', lambda layer_id: layer if layer_id == layer['id'] else None)
    return path, data, layer


def test_polygon_and_multipolygon_inspection_preserves_source_geometry(boundary_asset):
    _, data, _ = boundary_asset
    with TestClient(main.app) as client:
        for source in data['features']:
            response = client.get('/api/features/test-only-districts/' + source['id'])
            assert response.status_code == 200
            assert response.json()['feature'] == source
        assert client.get('/api/features/test-only-districts/missing').status_code == 404
        assert client.get('/api/features/unknown-districts/district-mainland').status_code == 404


@pytest.mark.parametrize('failure', ['wrong-crs', 'malformed-crs', 'invalid-geometry', 'missing-id', 'conflicting-id'])
def test_invalid_boundary_data_is_unavailable(boundary_asset, failure):
    path, data, _ = boundary_asset
    if failure == 'wrong-crs':
        data['crs'] = {'type': 'name', 'properties': {'name': 'EPSG:32648'}}
    elif failure == 'malformed-crs':
        data['crs'] = {'type': 'name', 'properties': {'name': 'TEST_ONLY_INVALID_CRS'}}
    elif failure == 'invalid-geometry':
        data['features'][0]['geometry']['coordinates'] = [
            [[107.0, 16.0], [108.0, 17.0], [107.0, 17.0], [108.0, 16.0], [107.0, 16.0]],
        ]
    elif failure == 'missing-id':
        del data['features'][0]['id']
    else:
        data['features'][1]['id'] = data['features'][0]['id']
    path.write_text(json.dumps(data))
    with TestClient(main.app) as client:
        response = client.get('/api/features/test-only-districts/district-mainland')
    assert response.status_code == 503


def test_boundary_inspection_only_reads_registered_data_assets(boundary_asset):
    path, _, layer = boundary_asset
    layer['canonicalPath'] = '../outside-data.geojson'
    with TestClient(main.app) as client:
        assert client.get('/api/features/test-only-districts/district-mainland').status_code == 503
        layer['canonicalPath'] = 'data/processed/TEST_ONLY_BOUNDARIES.geojson'
        path.unlink()
        assert client.get('/api/features/test-only-districts/district-mainland').status_code == 503
