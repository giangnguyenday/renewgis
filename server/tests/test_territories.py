"""Temporary assets exercise territory-specific data selection and bounded raster processing."""
import asyncio
import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
from fastapi.testclient import TestClient
from rasterio.transform import from_origin
from shapely.geometry import box, mapping, shape

from server import analysis, catalog as catalog_module, insights, main


@pytest.fixture
def territories(monkeypatch, tmp_path):
    data = tmp_path / 'data'
    processed = data / 'processed'
    processed.mkdir(parents=True)
    handoff = tmp_path / 'handoff'
    handoff.mkdir()
    (handoff / 'source_catalog.seed.json').write_text(json.dumps({
        'sources': [], 'cluster_order': ['Land', 'History'], 'snapshot_date': 'test-only',
    }))
    profiles = []
    for identifier, right in [('pre2025', 107.02), ('post2025', 107.04)]:
        boundary = processed / (identifier + '.geojson')
        boundary.write_text(json.dumps({'type': 'Feature', 'properties': {},
                                        'geometry': mapping(box(107, 16.98, right, 17))}))
        profiles.append({'id': identifier, 'name': 'Test ' + identifier,
                         'label': 'Test ' + identifier, 'boundaryPath': 'data/processed/' + boundary.name,
                         'boundaryUrl': '/api/data/' + boundary.name, 'bounds': [107, 16.98, right, 17]})
    raster_paths = {}
    point_variants = {}
    for identifier, values in [('pre2025', [[10, 10], [10, 0]]),
                               ('post2025', [[10, 10, 20, 20], [10, 0, 20, 20]])]:
        raster = processed / (identifier + '.tif')
        with rasterio.open(raster, 'w', driver='GTiff', width=len(values[0]), height=2,
                           count=1, dtype='uint8', crs='EPSG:4326',
                           transform=from_origin(107, 17, .01, .01), nodata=0) as destination:
            destination.write(np.asarray(values, dtype='uint8'), 1)
        raster_paths[identifier] = 'data/processed/' + raster.name
        ids = ['south:7'] if identifier == 'pre2025' else ['south:7', 'north:7']
        longitudes = [107.005] if identifier == 'pre2025' else [107.005, 107.035]
        points = [{'type': 'Feature', 'id': source_id,
                   'properties': {'OBJECTID': 7, 'sourceRegion': source_id.split(':')[0]},
                   'geometry': {'type': 'Point', 'coordinates': [longitude, 16.995]}}
                  for source_id, longitude in zip(ids, longitudes)]
        canonical = processed / (identifier + '-points.geojson')
        canonical.write_text(json.dumps({'type': 'FeatureCollection', 'features': points}))
        index = processed / (identifier + '-points.npz')
        np.savez(index, id=np.asarray(ids), longitude=np.asarray(longitudes),
                 latitude=np.asarray([16.995] * len(ids)), value=np.asarray([7] * len(ids)))
        point_variants[identifier] = {
            'canonicalPath': 'data/processed/' + canonical.name,
            'indexPath': 'data/processed/' + index.name,
            'territoryCoverage': {'status': 'extended', 'message': 'Test source coverage.'},
        }
    crater_path = processed / 'test-craters.geojson'
    crater_path.write_text(json.dumps({'type': 'FeatureCollection', 'features': [
        {'type': 'Feature', 'id': 'test-crater', 'properties': {'value': 1},
         'geometry': {'type': 'Point', 'coordinates': [107.015, 16.995]}},
    ]}))
    runtime = {
        'territories': profiles,
        'studyCoverage': {'verified': True, 'geometry': mapping(box(107.01, 16.98, 107.03, 17))},
        'layers': [
            {'id': 'test-raster', 'name': 'Test land cover', 'cluster': 'Land', 'access': 'public',
             'acquisition': 'ready', 'publisher': 'Test publisher',
             'capabilities': {'canRender': True, 'canInspect': True, 'canAnalyze': True},
             'rasterPath': raster_paths['pre2025'], 'classes': [{'value': 10, 'label': 'Trees'}, {'value': 20, 'label': 'Shrubs'}],
             'territoryVariants': {'post2025': {'rasterPath': raster_paths['post2025'],
                                               'territoryCoverage': {'status': 'extended', 'message': 'Test raster extension.'}}}},
            {'id': 'test-points', 'name': 'Test bombing records', 'cluster': 'History', 'access': 'public',
             'acquisition': 'ready', 'capabilities': {'canRender': True, 'canInspect': True, 'canAnalyze': False},
             'classField': 'OBJECTID', 'render': {'type': 'point-index'},
             **point_variants['pre2025'], 'territoryVariants': {'post2025': point_variants['post2025']}},
            {'id': 'zenodo-crater-predictions', 'name': 'Test historical craters', 'cluster': 'History',
             'access': 'public', 'acquisition': 'ready', 'canonicalPath': 'data/processed/' + crater_path.name,
             'capabilities': {'canRender': True, 'canInspect': True, 'canAnalyze': True},
             'dataNature': 'predicted'},
        ],
    }
    (data / 'manifest.json').write_text(json.dumps(runtime))
    monkeypatch.setattr(catalog_module, 'ROOT', tmp_path)
    monkeypatch.setattr(catalog_module, 'DATA', data)
    monkeypatch.setattr(analysis, 'RESULTS', tmp_path / 'results')
    monkeypatch.setattr(main, 'RESULTS', tmp_path / 'results')
    return runtime


def test_catalog_selects_assets_preserves_source_and_marks_unextended_layers(territories):
    before = catalog_module.catalog()
    after = catalog_module.catalog('post2025')
    assert before['territory']['id'] == 'pre2025'
    assert after['initialBounds'] == territories['territories'][1]['bounds']
    raster = next(layer for layer in after['layers'] if layer['id'] == 'test-raster')
    assert raster['rasterPath'].endswith('/post2025.tif')
    assert raster['publisher'] == 'Test publisher'
    assert next(source for source in after['sources'] if source['id'] == raster['id'])['rasterPath'] == raster['rasterPath']
    crater = next(layer for layer in after['layers'] if layer['id'] == 'zenodo-crater-predictions')
    assert crater['territoryCoverage']['status'] == 'limited'
    with pytest.raises(ValueError, match='territory'):
        catalog_module.catalog('unknown')


def test_unprepared_territory_variant_falls_back_to_acquired_asset(territories, monkeypatch):
    territories['layers'][0]['territoryVariants']['post2025']['rasterPath'] = 'data/processed/missing.tif'
    monkeypatch.setattr(catalog_module, 'manifest', lambda: territories)
    layer = catalog_module.layer_by_id('test-raster', 'post2025')
    assert layer['rasterPath'].endswith('/pre2025.tif')
    assert layer['territoryCoverage']['status'] == 'limited'


def test_api_territory_selects_composite_point_ids_and_rejects_unknown_values(territories):
    bounds = '&west=107&south=16.98&east=107.04&north=17'
    with TestClient(main.app) as client:
        assert client.get('/api/catalog?territory=post2025').json()['territory']['id'] == 'post2025'
        assert client.get('/api/catalog?territory=unknown').status_code == 422
        assert client.get('/api/features/test-points/north:7').status_code == 404
        result = client.get('/api/features/test-points/north:7?territory=post2025')
        assert result.status_code == 200
        assert result.json()['feature']['properties']['sourceRegion'] == 'north'
        assert client.get('/api/points/test-points/display?territory=pre2025' + bounds).json()['metadata']['matchedCount'] == 1
        assert client.get('/api/points/test-points/display?territory=post2025' + bounds).json()['metadata']['matchedCount'] == 2
        assert client.get('/api/inspect?layerId=test-raster&lng=107.035&lat=16.995&territory=post2025').json()['value'] == 20


def test_analysis_clips_selected_territory_and_keeps_profile_in_cache_identity(territories):
    request_area = mapping(box(106, 16, 108, 18))
    before = analysis.analyze(['test-raster'], 'viewport', request_area)
    after = analysis.analyze(['test-raster'], 'viewport', request_area, territory='post2025')
    assert shape(before['aoi']).bounds == (107.0, 16.98, 107.02, 17.0)
    assert shape(after['aoi']).bounds == (107.0, 16.98, 107.04, 17.0)
    assert before['coverage']['validPixels'] == 3
    assert after['coverage']['validPixels'] == 7
    assert after['territory']['id'] == 'post2025'
    assert after['territory']['boundarySha256']
    same_area = mapping(box(107, 16.98, 107.02, 17))
    smaller_post = analysis.analyze(['test-raster'], 'drawn', same_area, territory='post2025')
    same_pre = analysis.analyze(['test-raster'], 'drawn', same_area)
    assert same_pre['id'] != smaller_post['id']
    assert analysis.analyze(['test-raster'], 'drawn', same_area, territory='post2025')['cached']
    with pytest.raises(analysis.AnalysisError) as caught:
        analysis.analyze(['test-raster'], 'drawn', mapping(box(108, 17, 108.01, 17.01)), territory='post2025')
    assert caught.value.code == 'outside_territory'


def test_post_territory_reports_partial_historical_coverage(territories):
    result = analysis.analyze(['zenodo-crater-predictions'], 'viewport',
                              mapping(box(107, 16.98, 107.04, 17)), territory='post2025')
    assert result['coverage']['craterCoverageStatus'] == 'partial'
    assert result['coverage']['imageryCoveragePercent'] == pytest.approx(50, rel=.001)
    assert result['territoryCoverage']['zenodo-crater-predictions']['status'] == 'limited'
    study = analysis.analyze(['zenodo-crater-predictions'], 'study', None, territory='post2025')
    assert shape(study['aoi']).bounds == (107.01, 16.98, 107.03, 17.0)
    outside = analysis.analyze(['zenodo-crater-predictions', 'test-raster'], 'drawn',
                               mapping(box(107.032, 16.982, 107.038, 16.998)), territory='post2025')
    assert outside['coverage']['craterCoverageStatus'] == 'outside_coverage'
    assert outside['coverage']['imageryCoveragePercent'] == 0
    assert outside['coverage']['densityAvailable'] is False
    assert outside['coverage']['validPixels'] == 2


def test_ai_snapshot_includes_completed_territory_context(territories, monkeypatch):
    evidence = analysis.analyze(['test-raster'], 'viewport',
                                mapping(box(107, 16.98, 107.04, 17)), territory='post2025')
    captured = {}
    observed_metric = evidence['metrics'][0]
    cards = [{'type': kind, 'title': 'Evidence', 'text': 'Tentative mapped association.',
              'metricIds': [observed_metric['id']] if kind == 'observed' else [],
              'sourceIds': observed_metric['sourceIds'] if kind == 'observed' else [],
              'caveats': [], 'nextCheck': ''}
             for kind in ('observed', 'possible_meaning', 'limits', 'next_check')]

    async def test_interpretation(client, request):
        captured.update(json.loads(request['input']))
        return cards, 'TEST_ONLY_MODEL'

    monkeypatch.setenv('OPENAI_API_KEY', 'TEST_ONLY_NOT_A_KEY')
    monkeypatch.setenv('OPENAI_MODEL', 'TEST_ONLY_MODEL')
    monkeypatch.setattr(insights, 'RESULTS', analysis.RESULTS)
    monkeypatch.setattr(insights, 'request_interpretation', test_interpretation)
    asyncio.run(insights.generate(evidence, 'Test territory context only'))
    snapshot = captured['analysisSnapshot']
    assert snapshot['territory']['id'] == 'post2025'
    assert snapshot['territory']['boundarySha256'] == evidence['territory']['boundarySha256']
    assert snapshot['territoryCoverage'] == evidence['territoryCoverage']


def test_chunked_raster_matches_single_window_across_chunk_seams(monkeypatch, tmp_path):
    path = tmp_path / 'TEST_ONLY_CHUNK_SEAMS.tif'
    values = np.asarray([[10, 10, 20, 20], [10, 0, 20, 20],
                         [30, 30, 99, 20], [30, 30, 20, 20]], dtype='uint8')
    with rasterio.open(path, 'w', driver='GTiff', width=4, height=4, count=1,
                       dtype='uint8', crs='EPSG:4326', transform=from_origin(107, 17, .01, .01), nodata=0) as destination:
        destination.write(values, 1)
    monkeypatch.setattr(analysis, 'local_path', lambda value: Path(value))
    layer = {'rasterPath': str(path), 'classes': [{'value': value} for value in (10, 20, 30)]}
    area = box(107.006, 16.961, 107.034, 16.999)
    monkeypatch.setattr(analysis, 'RASTER_CHUNK_SIZE', 64)
    original = analysis.raster_composition(layer, area)
    monkeypatch.setattr(analysis, 'RASTER_CHUNK_SIZE', 2)
    chunked = analysis.raster_composition(layer, area)
    assert chunked['pixelsByClass'] == {10: 1, 20: 3, 30: 2}
    assert chunked['validPixels'] == 6
    assert chunked['nodataPixels'] == chunked['unknownClassPixels'] == 1
    assert chunked['areaByClassM2'] == pytest.approx(original['areaByClassM2'])
    assert chunked['validAreaM2'] == pytest.approx(original['validAreaM2'])
    assert chunked['coveragePercent'] == original['coveragePercent']
