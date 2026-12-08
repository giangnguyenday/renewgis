"""Isolated fixtures verify newly registered point sources and existing crater routes."""
import json
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from server import analysis
from server import catalog as catalog_module
from server import main
from server import points


def test_runtime_sources_and_layers_join_the_source_catalogue(monkeypatch, tmp_path):
    handoff = tmp_path / 'handoff'
    handoff.mkdir()
    seed_source = {
        'id': 'seed-source',
        'name': 'Seed reference',
        'cluster': 'History',
        'catalogue_access': 'Public',
        'suggested_resource_kind': 'dataset_candidate',
    }
    (handoff / 'source_catalog.seed.json').write_text(json.dumps({
        'sources': [seed_source], 'cluster_order': ['History'], 'snapshot_date': 'test-only',
    }))
    ready = {'canRender': True, 'canInspect': True, 'canAnalyze': False}
    runtime = {
        'sources': [
            {'id': 'seed-source', 'description': 'Updated seed description'},
            {'id': 'runtime-source', 'name': 'New public source', 'access': 'public'},
        ],
        'layers': [
            {'id': 'runtime-source', 'name': 'New point layer', 'acquisition': 'ready',
             'capabilities': ready, 'render': {'type': 'point-index'}},
            {'id': 'layer-only', 'name': 'Layer with its own source metadata',
             'access': 'public', 'acquisition': 'blocked', 'capabilities': ready},
        ],
    }
    monkeypatch.setattr(catalog_module, 'ROOT', tmp_path)
    monkeypatch.setattr(catalog_module, 'manifest', lambda: runtime)

    catalogue = catalog_module.catalog()
    sources = {source['id']: source for source in catalogue['sources']}
    assert catalogue['sourceCount'] == 3
    assert list(sources) == ['seed-source', 'runtime-source', 'layer-only']
    assert sources['seed-source']['description'] == 'Updated seed description'
    assert sources['runtime-source']['name'] == 'New point layer'
    assert sources['runtime-source']['canInspect'] is True
    assert sources['runtime-source']['canAnalyze'] is False
    assert sources['layer-only']['capabilities'] == {
        'canRender': False, 'canInspect': False, 'canAnalyze': False,
    }


@pytest.fixture
def test_point_layer(monkeypatch, tmp_path):
    features = []
    for source_id, longitude in [(101, 107.0), (203, 107.01), (409, 108.0)]:
        features.append({
            'type': 'Feature',
            'id': source_id,
            'properties': {'OBJECTID': source_id, 'TEST_ONLY_ATTRIBUTE': 'Original source text',
                           'TEST_ONLY_DATE': 'test-only date'},
            'geometry': {'type': 'Point', 'coordinates': [longitude, 17.0]},
        })
    canonical = tmp_path / 'TEST_ONLY_ORIGINAL_POINTS.geojson'
    canonical.write_text(json.dumps({'type': 'FeatureCollection', 'features': features}))
    index = tmp_path / 'TEST_ONLY_POINT_INDEX.npz'
    np.savez(index, id=np.array([101, 203, 409]), longitude=np.array([107.0, 107.01, 108.0]),
             latitude=np.array([17.0, 17.0, 17.0]), value=np.array([101, 203, 409]))
    layer = {
        'id': 'test-only-points',
        'acquisition': 'ready',
        'capabilities': {'canRender': True, 'canInspect': True, 'canAnalyze': False},
        'render': {'type': 'point-index'},
        'indexPath': str(index),
        'canonicalPath': str(canonical),
        'classField': 'OBJECTID',
    }
    monkeypatch.setattr(main, 'layer_by_id', lambda layer_id: layer if layer_id in (
        'test-only-points', 'zenodo-crater-predictions') else None)
    for module in (main, points, analysis):
        monkeypatch.setattr(module, 'local_path', lambda value: Path(value) if value else None)
    return layer


def test_indexed_point_display_limits_subset_and_preserves_legacy_route(test_point_layer):
    bounds = '?west=106&south=16&east=107.5&north=18&limit=1'
    with TestClient(main.app) as client:
        response = client.get('/api/points/test-only-points/display' + bounds)
        legacy = client.get('/api/craters/display' + bounds)
        outside = client.get('/api/points/test-only-points/display'
                             '?west=109&south=16&east=110&north=18')
    assert response.status_code == legacy.status_code == 200
    result = response.json()
    assert legacy.json() == result
    assert result['metadata']['matchedCount'] == 2
    assert result['metadata']['returnedCount'] == 1
    assert result['metadata']['truncated'] is True
    assert result['features'][0]['id'] == '101'
    assert result['features'][0]['properties']['OBJECTID'] == 101
    assert result['features'][0]['geometry']['coordinates'] == [107.0, 17.0]
    assert outside.json()['features'] == []
    assert outside.json()['metadata']['matchedCount'] == 0


def test_indexed_point_display_rejects_unknown_layers_and_invalid_queries(test_point_layer):
    bounds = '?west=106&south=16&east=108&north=18'
    with TestClient(main.app) as client:
        assert client.get('/api/points/unknown-source/display' + bounds).status_code == 404
        assert client.get('/api/points/test-only-points/display' + bounds + '&limit=20001').status_code == 422
        assert client.get('/api/points/test-only-points/display'
                          '?west=108&south=16&east=106&north=18').status_code == 422
        assert client.get('/api/points/test-only-points/display'
                          '?west=-181&south=16&east=108&north=18').status_code == 422
        test_point_layer['acquisition'] = 'blocked'
        assert client.get('/api/points/test-only-points/display' + bounds).status_code == 503


def test_indexed_point_inspection_returns_all_original_attributes(test_point_layer):
    with TestClient(main.app) as client:
        response = client.get('/api/features/test-only-points/203')
        missing = client.get('/api/features/test-only-points/999')
    assert response.status_code == 200
    result = response.json()['feature']
    assert result['id'] == '203'
    assert result['properties'] == {
        'OBJECTID': 203,
        'TEST_ONLY_ATTRIBUTE': 'Original source text',
        'TEST_ONLY_DATE': 'test-only date',
    }
    assert result['geometry']['coordinates'] == [107.01, 17.0]
    assert missing.status_code == 404
