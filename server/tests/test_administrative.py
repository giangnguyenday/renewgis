"""Independent small fixtures for administrative selection and province comparison."""
import asyncio
import json

import httpx
import numpy as np
import pytest
import rasterio
from fastapi.testclient import TestClient
from pyproj import Geod
from rasterio.transform import from_origin
from shapely.geometry import box, mapping, shape

from server import administrative, analysis, catalog as catalogue, insights, main


@pytest.fixture
def regional_sources(tmp_path, monkeypatch):
    data = tmp_path / 'data'
    processed = data / 'processed'
    processed.mkdir(parents=True)
    handoff = tmp_path / 'handoff'
    handoff.mkdir()
    (handoff / 'source_catalog.seed.json').write_text(json.dumps({'sources': [], 'cluster_order': [], 'snapshot_date': 'test-only'}))
    profiles = []
    admin_variants = {}
    for era, right in [('pre2025', 107.04), ('post2025', 107.08)]:
        province = processed / (era + '-province.geojson')
        province.write_text(json.dumps({'type': 'Feature', 'properties': {}, 'geometry': mapping(box(107, 16.96, right, 17))}))
        profiles.append({'id': era, 'name': 'Test province ' + era, 'label': era,
                         'boundaryPath': 'data/processed/' + province.name,
                         'boundaryUrl': '/api/data/' + province.name, 'bounds': [107, 16.96, right, 17]})
        unit = processed / (era + '-units.geojson')
        # The source unit extends slightly beyond the province; calculations
        # must use the intersection, while source geometry remains immutable.
        left, unit_right = (106.999, 107.02) if era == 'pre2025' else (107.04, 107.08)
        feature = {'type': 'Feature', 'id': era + ':unit:a',
                   'properties': {'nativeName': 'Test selected unit', 'loai': 'Huyện' if era == 'pre2025' else 'Xã',
                                  'private_test_address': 'DO_NOT_SEND_TO_AI'},
                   'geometry': mapping(box(left, 16.96, unit_right, 17))}
        unit.write_text(json.dumps({'type': 'FeatureCollection', 'features': [feature]}))
        admin_variants[era] = {'canonicalPath': 'data/processed/' + unit.name,
                                'checksum': administrative.fingerprint(unit), 'version': era,
                                'name': 'Test administrative ' + era}
    full = processed / 'full-native.tif'
    with rasterio.open(full, 'w', driver='GTiff', width=8, height=4, count=1, dtype='uint8',
                       crs='EPSG:4326', transform=from_origin(107, 17, .01, .01), nodata=0) as destination:
        destination.write(np.array([[10, 10, 20, 20, 20, 20, 20, 20]] * 4, dtype='uint8'), 1)
    crop = processed / 'old-study-crop.tif'
    with rasterio.open(crop, 'w', driver='GTiff', width=1, height=1, count=1, dtype='uint8',
                       crs='EPSG:4326', transform=from_origin(107, 17, .01, .01), nodata=0) as destination:
        destination.write(np.array([[10]], dtype='uint8'), 1)
    historical = processed / 'historical.tif'
    with rasterio.open(historical, 'w', driver='GTiff', width=8, height=4, count=1, dtype='uint8',
                       crs='EPSG:4326', transform=from_origin(107, 17, .01, .01), nodata=0) as destination:
        destination.write(np.array([[6, 0, 5, 5, 0, 0, 0, 0]] * 4, dtype='uint8'), 1)
    point_layers = []
    for identifier, positions in [('npa-us-bombing-quang-tri', [107.005, 107.015, 107.035, 107.06]),
                                   ('zenodo-crater-predictions', [107.005, 107.035])]:
        path = processed / (identifier + '.npz')
        np.savez(path, id=np.asarray(['p' + str(i) for i in range(len(positions))]),
                 longitude=np.asarray(positions), latitude=np.asarray([16.995] * len(positions)),
                 value=np.ones(len(positions), dtype='uint8'))
        point_layers.append({'id': identifier, 'name': identifier, 'indexPath': 'data/processed/' + path.name,
                             'acquisition': 'ready', 'capabilities': {'canRender': True, 'canInspect': True, 'canAnalyze': False},
                             'observation_period': 'Test historical period', 'version': 'test-only'})
    runtime = {'territories': profiles,
               'studyCoverage': {'verified': True, 'geometry': mapping(box(107, 16.96, 107.02, 17))},
               'layers': [*point_layers,
                          {'id': 'esa-worldcover', 'name': 'Test modern cover', 'acquisition': 'ready',
                           'rasterPath': 'data/processed/' + crop.name,
                           'inspectionRasterPath': 'data/processed/' + full.name,
                           'classes': [{'value': 10, 'label': 'Trees', 'color': '#004e00'}, {'value': 20, 'label': 'Shrubs', 'color': '#999900'}],
                           'observation_period': '2021'},
                          {'id': 'historical-landuse-zenodo', 'name': 'Test historical cover', 'acquisition': 'ready',
                           'rasterPath': 'data/processed/' + historical.name,
                           'classes': [{'value': 5, 'label': 'Rice', 'color': '#3a86a7'}, {'value': 6, 'label': 'Forest or brushwood', 'color': '#004e00'}],
                           'observation_period': '1965–1972'},
                          {'id': administrative.ADMIN_LAYER_ID, 'name': 'Test boundaries', 'acquisition': 'ready',
                           **admin_variants['pre2025'], 'territoryVariants': {'post2025': admin_variants['post2025']}}]}
    (data / 'manifest.json').write_text(json.dumps(runtime))
    monkeypatch.setattr(catalogue, 'ROOT', tmp_path)
    monkeypatch.setattr(catalogue, 'DATA', data)
    monkeypatch.setattr(administrative, 'RESULTS', data / 'results')
    monkeypatch.setattr(main, 'RESULTS', data / 'results')
    monkeypatch.setattr(insights, 'RESULTS', data / 'results')
    return {'root': tmp_path, 'runtime': runtime, 'full': full, 'historical': historical}


def test_unit_and_province_use_same_native_data_and_real_denominators(regional_sources):
    result = administrative.analyze_administrative('pre2025:unit:a')
    rows = {row['id']: row for row in result['comparison']['layers']}
    modern = rows['esa-worldcover']
    assert modern['unit']['validPixels'] == 8
    assert modern['province']['validPixels'] == 16
    assert modern['unit']['classes'][0]['sharePercent'] == 100
    assert modern['province']['classes'][0]['sharePercent'] == pytest.approx(50, abs=.001)
    assert rows['npa-us-bombing-quang-tri']['unit']['count'] == 2
    assert rows['npa-us-bombing-quang-tri']['province']['count'] == 3
    assert rows['npa-us-bombing-quang-tri']['sharePercent'] == pytest.approx(200 / 3)
    historical = rows['historical-landuse-zenodo']
    assert historical['unit']['coveragePercent'] == pytest.approx(50, abs=.1)
    assert historical['unit']['classes'][1]['sharePercent'] == 100
    assert historical['unit']['classes'][1]['label'] == 'Forest or brushwood'
    assert shape(result['aoi']).bounds == (107, 16.96, 107.02, 17)
    assert all(metric['sourceIds'] for metric in result['metrics'])
    assert administrative.ADMIN_LAYER_ID in result['layerIds']
    assert administrative.ADMIN_LAYER_ID in {row['id'] for row in result['inputs']}


def test_outside_coverage_is_unavailable_and_era_ids_cannot_cross(regional_sources):
    result = administrative.analyze_administrative('post2025:unit:a', territory='post2025')
    rows = {row['id']: row for row in result['comparison']['layers']}
    assert rows['zenodo-crater-predictions']['unit']['count'] is None
    assert rows['zenodo-crater-predictions']['status'] == 'unavailable'
    assert rows['historical-landuse-zenodo']['unit']['areaKm2'] is None
    assert rows['historical-landuse-zenodo']['unit']['classes'] == []
    assert rows['historical-landuse-zenodo']['status'] == 'unavailable'
    assert rows['npa-us-bombing-quang-tri']['unit']['count'] == 1
    assert rows['npa-us-bombing-quang-tri']['unit']['coveragePercent'] is None
    assert not any(metric['id'] == 'zenodo-crater-predictions-unit-count' for metric in result['metrics'])
    with pytest.raises(analysis.AnalysisError) as caught:
        administrative.analyze_administrative('pre2025:unit:a', territory='post2025')
    assert caught.value.code == 'unknown_administrative_unit'


def test_cache_fingerprints_actual_native_raster_and_invalidates_source_changes(regional_sources):
    first = administrative.analyze_administrative('pre2025:unit:a', ['esa-worldcover'])
    repeat = administrative.analyze_administrative('pre2025:unit:a', ['esa-worldcover'])
    assert repeat['id'] == first['id'] and repeat['cached']
    with rasterio.open(regional_sources['full'], 'r+') as source:
        source.write(np.full((4, 8), 20, dtype='uint8'), 1)
    updated = administrative.analyze_administrative('pre2025:unit:a', ['esa-worldcover'])
    assert updated['id'] != first['id']
    row = updated['comparison']['layers'][0]
    assert row['unit']['classes'][0]['sharePercent'] == 0
    assert row['province']['classes'][1]['sharePercent'] == 100


def test_api_rejects_client_geometry_and_serves_immutable_exports(regional_sources):
    with TestClient(main.app) as client:
        invalid = client.post('/api/administrative/analysis', json={'territory': 'pre2025', 'unitId': 'pre2025:unit:a', 'aoi': mapping(box(107, 16.9, 107.01, 17))})
        assert invalid.status_code == 422
        unknown = client.post('/api/administrative/analysis', json={'territory': 'post2025', 'unitId': 'pre2025:unit:a'})
        assert unknown.status_code == 422 and unknown.json()['detail']['code'] == 'unknown_administrative_unit'
        response = client.post('/api/administrative/analysis', json={'territory': 'pre2025', 'unitId': 'pre2025:unit:a'})
        assert response.status_code == 200
        result = response.json()
        assert result['scope'] == 'administrative'
        unit = client.get(result['canonicalAoi']['url'])
        province = client.get(result['provinceAoi']['url'])
        assert unit.status_code == province.status_code == 200
        assert shape(province.json()).area > shape(unit.json()).area
        exported = client.get(result['exports']['geojson'])
        assert exported.status_code == 200
        assert {feature['properties']['comparisonLevel'] for feature in exported.json()['features']} == {'unit', 'province'}
        csv = client.get(result['exports']['csv'])
        assert csv.status_code == 200 and 'administrative-unit-area' in csv.text


def test_ai_receives_completed_comparison_without_unit_addresses_or_geometry(regional_sources, monkeypatch):
    evidence = administrative.analyze_administrative('pre2025:unit:a')
    monkeypatch.setenv('OPENAI_API_KEY', 'TEST_ONLY_NOT_A_CREDENTIAL')
    monkeypatch.setenv('OPENAI_MODEL', 'TEST_ONLY_MODEL')
    captured = {}
    source_metric = evidence['metrics'][0]
    async def interpretation(client, request):
        captured.update(json.loads(request['input']))
        return [{'type': kind, 'title': 'Test evidence', 'text': 'Tentative comparison of mapped source records.',
                 'metricIds': [source_metric['id']] if kind == 'observed' else [],
                 'sourceIds': source_metric['sourceIds'] if kind == 'observed' else [],
                 'caveats': [], 'nextCheck': ''} for kind in ('observed', 'possible_meaning', 'limits', 'next_check')], 'TEST_ONLY_MODEL'
    monkeypatch.setattr(insights, 'request_interpretation', interpretation)
    result = asyncio.run(insights.generate(evidence, 'Compare this area with its province.'))
    assert result['analysisId'] == evidence['id']
    snapshot = captured['analysisSnapshot']
    assert snapshot['scope'] == 'administrative'
    assert snapshot['comparison']['unit']['id'] == 'pre2025:unit:a'
    assert len(snapshot['comparison']['layers']) == 4
    assert 'DO_NOT_SEND_TO_AI' not in json.dumps(captured)
    assert 'coordinates' not in json.dumps(snapshot)
    assert administrative.ADMIN_LAYER_ID in {source['id'] for source in captured['sources']}


@pytest.fixture
def extended_sources(regional_sources):
    root = regional_sources['root']
    runtime = regional_sources['runtime']
    grid = from_origin(107, 17, .01, .01)
    values = np.array([[0, 100, 0, 255, 0, 100, 255, 101],
                       [20, 40, 0, 255, 0, 100, 255, 101],
                       [60, 80, 0, 255, 0, 100, 255, 101],
                       [100, 0, 0, 255, 0, 100, 255, 101]], dtype='uint8')
    definitions = [
        {'id': 'jrc-water-occurrence', 'name': 'Water frequency', 'values': values, 'nodata': 255,
         'rasterKind': 'continuous', 'unit': '%', 'valueRange': [0, 100], 'valueLabel': 'Water frequency',
         'valueMeaning': 'Frequency of open water detected during valid observations.', 'observation_period': '1984–2024'},
        {'id': 'jrc-water-transitions', 'name': 'Water transitions',
         'values': np.array([[0, 1, 2, 255, 0, 1, 2, 255]] * 4, dtype='uint8'), 'nodata': 255,
         'classes': [{'value': 0, 'label': 'Not water', 'color': '#ffffff'},
                     {'value': 1, 'label': 'Permanent water', 'color': '#0000ff'},
                     {'value': 2, 'label': 'New permanent water', 'color': '#00ffff'}], 'observation_period': '1984–2024'},
        {'id': 'jrc-tropical-moist-forest', 'name': 'Tropical moist forest changes',
         'values': np.array([[10, 20, 30, 41, 42, 43, 50, 70]] * 4, dtype='uint8'), 'nodata': 0,
         'classes': [{'value': value, 'label': label, 'color': '#009900'} for value, label in (
             (10, 'Undisturbed forest'), (20, 'Degraded forest'), (30, 'Forest regrowth'),
             (41, 'Forest converted to tree plantations'), (42, 'Forest converted to water'),
             (43, 'Forest converted to other land'), (50, 'Ongoing disturbance'),
             (60, 'Permanent or seasonal water'), (70, 'Other land'))], 'observation_period': '1990–2025'},
    ]
    for definition in definitions:
        raster = root / 'data/processed' / (definition['id'] + '.tif')
        array = definition.pop('values')
        with rasterio.open(raster, 'w', driver='GTiff', width=8, height=4, count=1, dtype='uint8',
                           crs='EPSG:4326', transform=grid, nodata=definition['nodata']) as destination:
            destination.write(array, 1)
        runtime['layers'].append({**definition, 'version': 'test-only-v1', 'acquisition': 'ready',
                                  'rasterPath': 'data/processed/' + raster.name,
                                  'displayClip': {'boundaryPath': runtime['territories'][0]['boundaryPath'], 'boundaryName': 'Test province'},
                                  'capabilities': {'canRender': True, 'canInspect': True, 'canAnalyze': False}})
    (root / 'data/manifest.json').write_text(json.dumps(runtime))
    return {**regional_sources, 'values': values, 'grid': grid}


def test_continuous_inspection_retains_zero_and_rejects_nodata_or_invalid_values(extended_sources):
    with TestClient(main.app) as client:
        base = '/api/inspect?layerId=jrc-water-occurrence&lat=16.995&lng='
        zero = client.get(base + '107.005').json()
        assert zero['value'] == 0 and zero['status'] == 'valid'
        assert zero['unit'] == '%' and zero['valueLabel'] == 'Water frequency'
        assert zero['valueMeaning'] and 'class' not in zero
        hundred = client.get(base + '107.015').json()
        assert hundred['value'] == 100 and hundred['status'] == 'valid'
        nodata = client.get(base + '107.035').json()
        assert nodata['value'] is None and nodata['status'] == 'nodata'
        outside = client.get(base + '107.075').json()
        assert outside['status'] == 'outside_display_boundary' and 'class' not in outside
    layer = catalogue.layer_by_id('jrc-water-occurrence')
    values, statuses = analysis.sample_raster(layer, [[107.075, 16.995], [107.2, 16.995]])
    assert values == [None, None] and statuses == ['invalid_value', 'outside_coverage']


def test_frequency_is_area_weighted_including_valid_dry_pixels(extended_sources):
    result = administrative.analyze_administrative('pre2025:unit:a', ['jrc-water-occurrence'])
    row = result['comparison']['layers'][0]
    assert row['kind'] == 'continuous' and row['sharePercent'] is None
    unit, province = row['unit'], row['province']
    assert unit['unit'] == '%' and unit['validPixels'] == 8
    assert unit['min'] == 0 and unit['max'] == 100
    geod = Geod(ellps='WGS84')
    weights = []
    for index in range(4):
        west, north = extended_sources['grid'] * (0, index)
        east, south = extended_sources['grid'] * (1, index + 1)
        area, _ = geod.polygon_area_perimeter([west, east, east, west], [north, north, south, south])
        weights.append(abs(area))
    matrix = extended_sources['values'][:, :2].astype(float)
    expected = float(np.dot(matrix.sum(axis=1), weights) / (2 * sum(weights)))
    assert abs(expected - float(matrix.mean())) > 1e-6, 'Fixture must distinguish area weights from pixel counts.'
    assert unit['mean'] == pytest.approx(expected, rel=1e-12)
    assert province['validPixels'] == 12 and province['nodataPixels'] == 4
    assert province['coveragePercent'] == pytest.approx(75, abs=.001)
    assert province['mean'] == pytest.approx(expected * 2 / 3, rel=1e-12)
    metric = next(item for item in result['metrics'] if item['id'] == 'jrc-water-occurrence-unit-mean')
    assert metric['value'] == pytest.approx(expected) and metric['unit'] == '%'
    assert metric['sourceIds'] == ['jrc-water-occurrence', administrative.ADMIN_LAYER_ID]
    post = administrative.analyze_administrative('post2025:unit:a', ['jrc-water-occurrence'], territory='post2025')['comparison']['layers'][0]
    assert post['unit']['mean'] == pytest.approx(50)
    assert post['unit']['validPixels'] == 8 and post['unit']['nodataPixels'] == 4
    assert post['unit']['invalidValuePixels'] == 4
    assert post['unit']['coveragePercent'] == pytest.approx(50, abs=.001)


def test_new_categorical_rasters_preserve_valid_zero_and_exact_forest_classes(extended_sources):
    result = administrative.analyze_administrative('pre2025:unit:a')
    rows = {row['id']: row for row in result['comparison']['layers']}
    assert len(rows) == 7
    transitions = rows['jrc-water-transitions']
    assert transitions['unit']['validPixels'] == 8
    not_water = next(item for item in transitions['unit']['classes'] if item['value'] == 0)
    assert not_water['label'] == 'Not water' and not_water['pixels'] == 4
    assert not_water['sharePercent'] == pytest.approx(50, abs=.001)
    forest = rows['jrc-tropical-moist-forest']
    assert [item['value'] for item in forest['unit']['classes']] == [10, 20, 30, 41, 42, 43, 50, 60, 70]
    assert forest['period'] == '1990–2025'
    with TestClient(main.app) as client:
        response = client.post('/api/administrative/analysis', json={'unitId': 'pre2025:unit:a', 'layerIds': list(administrative.RESEARCH_IDS)})
        assert response.status_code == 200
        snapshot = response.json()
        assert len(snapshot['inputs']) == 8
        exported = client.get(snapshot['exports']['csv'])
        assert exported.status_code == 200 and 'jrc-water-occurrence-unit-mean' in exported.text


def test_continuous_semantics_and_native_source_changes_invalidate_cache(extended_sources):
    first = administrative.analyze_administrative('pre2025:unit:a', ['jrc-water-occurrence'])
    runtime = extended_sources['runtime']
    layer = next(item for item in runtime['layers'] if item['id'] == 'jrc-water-occurrence')
    layer['valueRange'] = [0, 50]
    (extended_sources['root'] / 'data/manifest.json').write_text(json.dumps(runtime))
    changed = administrative.analyze_administrative('pre2025:unit:a', ['jrc-water-occurrence'])
    assert changed['id'] != first['id']
    assert changed['comparison']['layers'][0]['unit']['max'] == 40
    raster = extended_sources['root'] / layer['rasterPath']
    with rasterio.open(raster, 'r+') as destination:
        destination.write(np.full((4, 8), 255, dtype='uint8'), 1)
    empty = administrative.analyze_administrative('pre2025:unit:a', ['jrc-water-occurrence'])
    row = empty['comparison']['layers'][0]
    assert row['status'] == 'unavailable' and row['unit']['mean'] is None
    assert row['unit']['areaKm2'] is None and row['unit']['min'] is None and row['unit']['max'] is None
    assert not any(item['id'].endswith('-mean') for item in empty['metrics'])
    with rasterio.open(raster, 'r+') as destination:
        destination.write(np.zeros((4, 8), dtype='uint8'), 1)
    dry = administrative.analyze_administrative('pre2025:unit:a', ['jrc-water-occurrence'])
    row = dry['comparison']['layers'][0]
    assert dry['id'] != empty['id'] and row['status'] == 'available'
    assert row['unit']['mean'] == row['unit']['min'] == row['unit']['max'] == 0
    assert row['unit']['validPixels'] == 8 and row['unit']['areaKm2'] > 0
    assert next(item for item in dry['metrics'] if item['id'] == 'jrc-water-occurrence-unit-mean')['value'] == 0


def test_new_sources_reach_ai_as_completed_aggregate_evidence(extended_sources, monkeypatch):
    evidence = administrative.analyze_administrative('pre2025:unit:a')
    monkeypatch.setenv('OPENAI_API_KEY', 'TEST_ONLY_NOT_A_CREDENTIAL')
    monkeypatch.setenv('OPENAI_MODEL', 'TEST_ONLY_MODEL')
    captured = {}
    metric = next(item for item in evidence['metrics'] if item['id'] == 'jrc-water-occurrence-unit-mean')
    async def interpretation(client, request):
        captured.update(json.loads(request['input']))
        captured['instructions'] = request['instructions']
        return [{'type': kind, 'title': 'Source evidence', 'text': 'Tentative comparison of mapped observations.',
                 'metricIds': [metric['id']] if kind == 'observed' else [],
                 'sourceIds': metric['sourceIds'] if kind == 'observed' else [],
                 'caveats': [], 'nextCheck': ''} for kind in ('observed', 'possible_meaning', 'limits', 'next_check')], 'TEST_ONLY_MODEL'
    monkeypatch.setattr(insights, 'request_interpretation', interpretation)
    asyncio.run(insights.generate(evidence, 'Compare source frequency and forest classes.'))
    layers = {row['id']: row for row in captured['analysisSnapshot']['comparison']['layers']}
    assert len(layers) == 7 and layers['jrc-water-occurrence']['kind'] == 'continuous'
    assert layers['jrc-water-occurrence']['unit']['mean'] is not None
    assert 'not current water level' in captured['instructions']
    assert 'DO_NOT_SEND_TO_AI' not in json.dumps(captured)
    assert 'coordinates' not in json.dumps(captured['analysisSnapshot'])
