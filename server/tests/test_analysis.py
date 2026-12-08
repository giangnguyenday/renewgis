"""Isolated artificial fixtures exercise edge cases only; they cannot enter app data paths."""
import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import box, mapping
from fastapi.testclient import TestClient

from server import analysis
from server import catalog as catalog_module
from server import insights
from server.main import app


@pytest.fixture
def test_only_raster(tmp_path, monkeypatch):
    """A tiny artificial test-only raster, exclusively in pytest's temporary directory."""
    path = tmp_path / 'TEST_ONLY_ARTIFICIAL_CLASSES.tif'
    with rasterio.open(path, 'w', driver='GTiff', width=2, height=2, count=1, dtype='uint8', crs='EPSG:4326', transform=from_origin(107, 17, .01, .01), nodata=0) as dst:
        dst.write(np.array([[10, 20], [0, 10]], dtype='uint8'), 1)
    monkeypatch.setattr(analysis, 'local_path', lambda value: Path(value) if value else None)
    return {'id': 'test-only-raster', 'rasterPath': str(path), 'classes': [{'value': 10, 'label': 'A'}, {'value': 20, 'label': 'B'}], 'acquisition': 'ready', 'capabilities': {'canAnalyze': True}}


def test_nodata_outside_and_valid_are_distinct(test_only_raster):
    values, statuses = analysis.sample_raster(test_only_raster, [[107.005, 16.995], [107.005, 16.985], [107.5, 16.5]])
    assert values == [10, None, None]
    assert statuses == ['valid', 'nodata', 'outside_coverage']


def test_partial_coverage_has_real_denominator(test_only_raster):
    aoi = box(106.99, 16.98, 107.02, 17)
    result = analysis.raster_composition(test_only_raster, aoi)
    assert result['validPixels'] == 3
    assert result['nodataPixels'] == 1
    assert 45 < result['coveragePercent'] < 55
    assert sum(result['areaByClassM2'].values()) == result['validAreaM2']
    assert result['pixelsByClass'] == {10: 2, 20: 1}


def test_no_coverage_is_not_zero(test_only_raster):
    with pytest.raises(analysis.AnalysisError, match='No analytical raster coverage') as caught:
        analysis.raster_composition(test_only_raster, box(108, 16, 108.01, 16.01))
    assert caught.value.code == 'no_coverage'


def test_invalid_raster_crs(test_only_raster, tmp_path):
    path = tmp_path / 'TEST_ONLY_NO_CRS.tif'
    with rasterio.open(path, 'w', driver='GTiff', width=1, height=1, count=1, dtype='uint8', transform=from_origin(107, 17, .01, .01)) as dst:
        dst.write(np.array([[10]], dtype='uint8'), 1)
    test_only_raster['rasterPath'] = str(path)
    with pytest.raises(analysis.AnalysisError) as caught:
        analysis.sample_raster(test_only_raster, [[107.005, 16.995]])
    assert caught.value.code == 'invalid_crs'


def test_duplicate_stable_ids_deduplicated_and_conflicts_rejected(tmp_path):
    feature = {'type': 'Feature', 'id': 'test-only', 'geometry': {'type': 'Point', 'coordinates': [107, 17]}, 'properties': {'value': 1}}
    path = tmp_path / 'TEST_ONLY_ARTIFICIAL_POINTS.geojson'
    path.write_text(json.dumps({'type': 'FeatureCollection', 'features': [feature, feature]}))
    features, duplicates = analysis._load_features(str(path), 1)
    assert len(features) == 1 and duplicates == 1
    conflict = {**feature, 'geometry': {'type': 'Point', 'coordinates': [107.1, 17]}}
    path.write_text(json.dumps({'type': 'FeatureCollection', 'features': [feature, conflict]}))
    with pytest.raises(analysis.AnalysisError) as caught:
        analysis._load_features(str(path), 2)
    assert caught.value.code == 'duplicate_conflict'


def test_invalid_point_crs_rejected(tmp_path):
    path = tmp_path / 'TEST_ONLY_WRONG_CRS.geojson'
    path.write_text(json.dumps({'type': 'FeatureCollection', 'crs': {'properties': {'name': 'EPSG:32648'}}, 'features': []}))
    with pytest.raises(analysis.AnalysisError) as caught:
        analysis._load_features(str(path), 1)
    assert caught.value.code == 'invalid_crs'


def test_unverified_study_area_disabled(monkeypatch):
    monkeypatch.setattr(analysis, 'catalog', lambda: {'studyCoverage': None})
    with pytest.raises(analysis.AnalysisError) as caught:
        analysis.resolve_scope('study', None)
    assert caught.value.code == 'unverified_study_coverage'


def test_no_layers_unknown_unavailable_duplicate_and_year_mismatch(monkeypatch):
    with pytest.raises(analysis.AnalysisError) as caught:
        analysis.analyze([], 'viewport', None)
    assert caught.value.code == 'no_layers'
    monkeypatch.setattr(analysis, 'layer_by_id', lambda _: None)
    with pytest.raises(analysis.AnalysisError) as caught:
        analysis.analyze(['missing'], 'viewport', None)
    assert caught.value.code == 'unknown_layer'
    monkeypatch.setattr(analysis, 'layer_by_id', lambda _: {'id': 'blocked', 'acquisition': 'blocked'})
    with pytest.raises(analysis.AnalysisError) as caught:
        analysis.analyze(['blocked'], 'viewport', None)
    assert caught.value.code == 'unavailable_input'
    with pytest.raises(analysis.AnalysisError) as caught:
        analysis.analyze(['same', 'same'], 'viewport', None)
    assert caught.value.code == 'duplicate_layers'
    monkeypatch.setattr(analysis, 'layer_by_id', lambda _: {'id': 'real-year', 'acquisition': 'ready', 'capabilities': {'canAnalyze': True}, 'availableYears': [2021]})
    with pytest.raises(analysis.AnalysisError) as caught:
        analysis.analyze(['real-year'], 'viewport', None, {'real-year': 2020})
    assert caught.value.code == 'year_mismatch'


def test_zero_detections_is_valid_count_not_no_coverage(monkeypatch, tmp_path):
    layer = {'id': 'zenodo-crater-predictions', 'acquisition': 'ready', 'capabilities': {'canAnalyze': True}, 'observation_period': 'Test only'}
    monkeypatch.setattr(analysis, 'layer_by_id', lambda _: layer)
    monkeypatch.setattr(analysis, 'catalog', lambda: {'studyCoverage': None})
    monkeypatch.setattr(analysis, 'selected_features', lambda *_: ([], 0))
    monkeypatch.setattr(analysis, 'RESULTS', tmp_path)
    result = analysis.analyze([layer['id']], 'drawn', mapping(box(107, 16.9, 107.01, 16.91)))
    assert result['metrics'][0]['value'] == 0
    assert result['coverage']['densityAvailable'] is False
    assert result['sampleSize'] == 0


def test_canonical_properties_remain_immutable(monkeypatch, tmp_path, test_only_raster):
    canonical = {'type': 'Feature', 'id': 'test-only', 'geometry': {'type': 'Point', 'coordinates': [107.005, 16.995]}, 'properties': {'value': 1}}
    crater = {'id': 'zenodo-crater-predictions', 'acquisition': 'ready', 'capabilities': {'canAnalyze': True}}
    monkeypatch.setattr(analysis, 'layer_by_id', lambda id: crater if id == crater['id'] else test_only_raster)
    monkeypatch.setattr(analysis, 'catalog', lambda: {'studyCoverage': None})
    monkeypatch.setattr(analysis, 'selected_features', lambda *_: None)
    monkeypatch.setattr(analysis, 'canonical_features', lambda _: ([canonical], 0))
    monkeypatch.setattr(analysis, 'RESULTS', tmp_path)
    aoi = mapping(box(107, 16.98, 107.02, 17))
    result = analysis.analyze([crater['id'], test_only_raster['id']], 'drawn', aoi)
    assert 'analysis_landcover' not in canonical['properties']
    sampled = next(m for m in result['metrics'] if m['id'] == 'crater-landcover-10')
    assert sampled['value'] == 1 and sampled['denominator'] == 1
    repeat = analysis.analyze([crater['id'], test_only_raster['id']], 'drawn', aoi)
    assert repeat['id'] == result['id'] and repeat['cached']


def test_missing_ai_key_endpoint_no_canned_result(monkeypatch):
    monkeypatch.delenv('OPENAI_API_KEY', raising=False)
    with TestClient(app) as client:
        response = client.post('/api/insights', json={'analysisId': 'none', 'question': 'Test'})
        assert response.status_code == 503
        assert response.json()['detail']['message'] == 'AI not configured'
        assert client.get('/api/health').json()['aiConfigured'] is False


def _cards():
    return {'cards': [{'type': kind, 'title': 'Evidence', 'text': 'Tentative spatial association.', 'metricIds': ['m'] if kind == 'observed' else [], 'sourceIds': ['s'] if kind == 'observed' else [], 'caveats': [], 'nextCheck': 'Check original imagery.'} for kind in ['observed', 'possible_meaning', 'limits', 'next_check']]}


def test_ai_unknown_source_and_numeric_claims_rejected():
    evidence = {'inputs': [{'id': 's'}], 'metrics': [{'id': 'm', 'sourceIds': ['s'], 'value': 12}]}
    assert insights.validate_evidence_cards(_cards(), evidence)['cards']
    cards = _cards(); cards['cards'][0]['sourceIds'] = ['invented']
    with pytest.raises(insights.InsightError, match='outside'):
        insights.validate_evidence_cards(cards, evidence)
    cards = _cards(); cards['cards'][0]['text'] = 'There are 12 detections.'
    with pytest.raises(insights.InsightError, match='numerical'):
        insights.validate_evidence_cards(cards, evidence)


def test_private_raw_data_not_served_and_exports_are_bounded():
    with TestClient(app) as client:
        assert client.get('/api/data/../raw/secret').status_code == 404
        assert client.get('/api/analysis/../../etc/passwd/export').status_code == 404
        assert client.get('/api/craters/display?west=107&east=106&south=16&north=17').status_code == 422


def test_ai_provider_authentication_failure_has_no_fallback(monkeypatch, tmp_path):
    import asyncio
    monkeypatch.setenv('OPENAI_API_KEY', 'TEST_ONLY_NOT_A_CREDENTIAL')
    monkeypatch.setenv('OPENAI_MODEL', 'TEST_ONLY_MODEL')
    monkeypatch.setattr(insights, 'RESULTS', tmp_path)
    monkeypatch.setattr(insights, 'catalog', lambda: {'sources': []})
    class TestOnlyResponse:
        status_code = 401
    class TestOnlyHTTPClient:
        def __init__(self, **kwargs):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            pass
        async def post(self, url, **kwargs):
            assert url == 'https://api.openai.com/v1/responses'
            return TestOnlyResponse()
    monkeypatch.setattr(insights.httpx, 'AsyncClient', TestOnlyHTTPClient)
    evidence = {'id': 'test-only', 'version': 'test-only', 'inputHash': 'test-only', 'inputs': [], 'scope': 'drawn', 'method': {}, 'years': {}, 'coverage': {}, 'caveats': [], 'metrics': [], 'layerIds': []}
    with pytest.raises(insights.InsightError, match='HTTP 401'):
        asyncio.run(insights.generate(evidence, 'Test only'))
    assert not list(tmp_path.glob('insight-*'))
