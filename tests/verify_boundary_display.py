#!/usr/bin/env python3
"""Independently verify the 63/34-province era sources and clipped map assets.

This check reads the preserved public GIS.vn display downloads directly. It does
not import boundary preparation or re-clipping code. Provider simplification is
part of the source, so source-exact geometry is tested rather than an invented
claim that independently simplified province and subdivision polygons coincide.
"""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
import unicodedata

import numpy as np
from PIL import Image
from pyproj import Transformer
import rasterio
from rasterio.features import geometry_mask
from rasterio.transform import from_bounds, xy
from shapely.geometry import Point, mapping, shape
from shapely.ops import transform, unary_union

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
LAYER_ID = 'quang-tri-districts-pre2025'
PINNED_INPUTS = {
    'pre2025-provinces': ('294049742757c2114f68af51769276060bbaed070c8684ff669168d7d5812ed1', 63),
    'pre2025-districts': ('0a00513f0e1696e78af5346302189f7dbe63f83d83eb45716ef96efb679b762b', 705),
    'post2025-provinces': ('ca2d348297787d174aff75dd8fc3d3cc89b0028d34e5e87e710c2b548bbf04bc', 34),
    'post2025-communes': ('bfaa34c7195c7f0aa9ac3a9bcf3db718037a53b875686c4e2ec3dc48209c1abd', 3321),
}
BASELINE_CANONICAL_SHA256 = {
    'data/processed/worldcover.tif': 'fd9a016c57e45f96d2abbcc98ab00cc11942e61ea1aee512232f26f38bcfb700',
    'data/processed/coverage.geojson': '0b669a5e190c5c3ceacfd1743f8662675c4ec29db7149a8ba8a45fc428d8b211',
    'data/processed/craters.npz': '11f9a02ded2b8bc8eebf832d34dc0e0de3e45164bf479f5374b481f2dfeadb51',
    'data/processed/craters.geojson': '38ca3a05ffc55f7e8ddd2c92ba35e3211929d603789fb1d3887fddcf51534056',
    'data/processed/historical-landuse-post2025.tif': '3be5f3387aad0cfdbf55685f0ad2a8e10674f6736d61c27ce7950f38acd0c7cd',
    'data/processed/historical-landuse-pre2025.tif': '768c51d325c930086c0cce297b2d03acf68ae73aafc7f229d45733622757d1ea',
    'data/processed/worldcover-post2025.tif': '79c22c9fb1810e81018edb226ea39060137f171dd28c6885615a2b4f9a15266f',
    'data/raw/ESA_WorldCover_10m_2021_v200_N15E105_Map.tif': '0d7bd5dba168799d855ed149d3d45ad7f040145fa54e3df3556d94474510eaed',
}
NATIVE_CLASSES = {
    'historical-landuse-zenodo': [
        (1, 'Built-up', '#be0000'), (5, 'Rice', '#3a86a7'),
        (6, 'Forest or brushwood', '#004e00'), (8, 'Plantation', '#bc8f8f'),
        (9, 'Swamp', '#ffc0cb'), (10, 'Inundation', '#4d68ff'),
        (11, 'Mangrove', '#c233e9'), (12, 'Water', '#0e00a8'),
        (13, 'Grassland or bare', '#c8c8c8'), (14, 'Sand', '#e4c977'),
    ],
    'esa-worldcover': [
        (10, 'Tree cover', '#006400'), (20, 'Shrubland', '#ffbb22'),
        (30, 'Grassland', '#ffff4c'), (40, 'Cropland', '#f096ff'),
        (50, 'Built-up', '#fa0000'), (60, 'Bare / sparse vegetation', '#b4b4b4'),
        (70, 'Snow and ice', '#f0f0f0'), (80, 'Permanent water bodies', '#0064c8'),
        (90, 'Herbaceous wetland', '#0096a0'), (95, 'Mangroves', '#00cf75'),
        (100, 'Moss and lichen', '#fae6a0'),
    ],
}
# This independent crosswalk is intentionally broad and display-only. In
# particular plantations stay source-specific; they are not equated with
# either modern cropland or tree cover.
EXPECTED_DISPLAY_GROUPS = {
    'historical-landuse-zenodo': {1: 'built', 5: 'crops', 6: 'woody', 8: 'plantation',
                                9: 'wet', 10: 'wet', 11: 'mangrove', 12: 'water',
                                13: 'open', 14: 'open'},
    'esa-worldcover': {10: 'woody', 20: 'woody', 30: 'open', 40: 'crops',
                      50: 'built', 60: 'open', 70: 'snow', 80: 'water',
                      90: 'wet', 95: 'mangrove', 100: 'moss'},
}
SHARED_GROUP_IDS = {'woody', 'crops', 'built', 'wet', 'mangrove', 'water',
                    'open', 'plantation', 'snow', 'moss'}
ERAS = {
    'pre2025': {'provinceCode': '45', 'provinceCount': 63, 'unitCount': 10,
                'unitFile': 'pre2025-districts', 'codeField': 'ma_huyen', 'nameField': 'ten_huyen'},
    'post2025': {'provinceCode': '44', 'provinceCount': 34, 'unitCount': 78,
                 'unitFile': 'post2025-communes', 'codeField': 'ma_xa', 'nameField': 'ten_xa'},
}


def read(path):
    return json.loads(Path(path).read_text())


def checksum(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def features(path):
    data = read(path)
    assert data['type'] == 'FeatureCollection'
    return data['features']


def source_download(name):
    source = ROOT / 'data/raw/gis-vn' / (name + '.geojson')
    receipt = read(source.with_suffix('.receipt.json'))
    expected_sha, expected_count = PINNED_INPUTS[name]
    assert checksum(source) == receipt['sha256'] == expected_sha, f'Source bytes changed: {name}'
    rows = features(source)
    assert len(rows) == receipt['featureCount'] == expected_count, f'Incomplete national source: {name}'
    assert receipt['httpStatus'] == 200 and receipt['tlsVerified'] is True
    assert receipt['url'].startswith('https://vn2000.vn/json/')
    assert 'giam70phantram' in receipt['url'], 'Keep the public display source distinct from guarded full exports.'
    return rows


def stable_id(record, field='record_id'):
    value = record.get('properties', {}).get(field, record.get('id'))
    assert value is not None and str(value), 'Canonical records and labels need stable identifiers.'
    return str(value)


def selected(rows, code):
    return [row for row in rows if str(row['properties'].get('ma_tinh')) == code
            and row['properties'].get('ten_tinh') == 'Quảng Trị']


def validate_subdivisions(layer, province, original, era, expected, client):
    canonical = features(ROOT / layer['canonicalPath'])
    assert len(canonical) == layer['featureCount'] == expected['unitCount']
    originals = {str(row['properties'][expected['codeField']]): row for row in original}
    actual = {}
    record_ids = set()
    for item in canonical:
        properties = item['properties']
        code = str(properties[expected['codeField']])
        assert code not in actual and code in originals
        source = originals[code]['properties']
        assert all(properties.get(key) == value for key, value in source.items()), 'All original source attributes must be retained.'
        assert item['geometry'] == originals[code]['geometry'], 'Canonical subdivisions must preserve source coordinates.'
        assert properties['nativeName'] == source[expected['nameField']]
        geometry = shape(item['geometry'])
        assert geometry.is_valid and not geometry.is_empty
        identifier = stable_id(item, layer['render']['idField'])
        assert identifier == str(item['id']) and identifier not in record_ids
        record_ids.add(identifier)
        actual[code] = item
    assert set(actual) == set(originals), 'Select units by their era-specific parent code, never by spatial guess.'
    labels = features(ROOT / 'data/derived' / Path(layer['render']['labelUrl']).name)
    assert len(labels) == len(canonical)
    canonical_by_id = {str(item['id']): item for item in canonical}
    assert {stable_id(item, layer['render']['idField']) for item in labels} == record_ids
    for label in labels:
        identifier = stable_id(label, layer['render']['idField'])
        point = shape(label['geometry'])
        assert point.geom_type == 'Point'
        assert shape(canonical_by_id[identifier]['geometry']).covers(point), 'A label must remain in its own source unit.'
        assert province.covers(point), 'A visible label must remain inside the selected province.'
    lines = features(ROOT / 'data/derived' / Path(layer['render']['lineUrl']).name)
    line_geometries = [shape(item['geometry']) for item in lines]
    assert line_geometries and all(item.geom_type in ('LineString', 'MultiLineString') for item in line_geometries)
    combined = unary_union(line_geometries)
    original_geometries = [shape(item['geometry']) for item in original]
    expected_lines = unary_union([item.boundary for item in original_geometries])
    expected_lines = expected_lines.difference(unary_union(original_geometries).boundary)
    expected_lines = expected_lines.intersection(province).difference(province.boundary)
    # Equivalent set-operation orders can add GEOS rounding vertices. Compare
    # continuous line coverage at millimetre tolerance rather than exact
    # segment noding; omitted/invented source borders still fail. Buffer in
    # local projected metres: tiny angular buffers can suffer GEOS precision
    # artefacts even where the underlying geographic lines are exactly equal.
    assert combined.hausdorff_distance(expected_lines) < 1e-9, 'Display every source-derived internal border without invented segments.'
    project = Transformer.from_crs(4326, 32648, always_xy=True)
    expected_metric = transform(project.transform, expected_lines)
    combined_metric = transform(project.transform, combined)
    assert expected_metric.difference(combined_metric.buffer(.001)).length < .001, 'Do not omit source internal borders.'
    assert combined_metric.difference(expected_metric.buffer(.001)).length < .001, 'Do not invent internal borders.'
    assert abs(sum(item.length for item in line_geometries) - combined.length) < 1e-8, 'Shared internal lines must be drawn only once.'
    assert province.buffer(1e-10).covers(combined), 'Internal lines must not extend outside the chosen province.'
    assert combined.intersection(province.boundary).length < 1e-8, 'Do not draw a competing solid province exterior.'
    island = next(item for item in canonical if 'Cồn Cỏ' in unicodedata.normalize('NFC', item['properties']['nativeName']))
    assert province.covers(shape(island['geometry']).representative_point()), 'Keep the Cồn Cỏ island in both eras.'
    response = client.get(f'/api/features/{LAYER_ID}/{island["id"]}', params={'territory': era})
    assert response.status_code == 200, response.text
    assert response.json()['feature'] == island
    other = 'post2025' if era == 'pre2025' else 'pre2025'
    assert client.get(f'/api/features/{LAYER_ID}/{island["id"]}', params={'territory': other}).status_code == 404
    return {'subdivisionCount': len(canonical), 'labels': len(labels), 'lineFeatures': len(lines),
            'conCoPreserved': True, 'eraIsolatedInspection': True,
            'canonicalSHA256': checksum(ROOT / layer['canonicalPath'])}, shape(island['geometry'])


def validate_raster(layer, profile, province, island, era, client):
    clip = layer['displayClip']
    boundary_path = ROOT / profile['boundaryPath']
    assert clip['boundaryPath'] == profile['boundaryPath']
    assert clip['boundaryUrl'] == profile['boundaryUrl']
    assert clip['geometrySHA256'] == checksum(boundary_path)
    assert '2020' not in str(clip['boundaryYear']), 'Remove superseded boundary-vintage claims.'
    image = ROOT / 'data/derived' / Path(layer['imageUrl'].split('?')[0]).name
    rgba = np.asarray(Image.open(image).convert('RGBA'))
    shared_state = read(ROOT / 'data/manifests/shared-landcover-display.json')
    display_record = shared_state['territories'][era][layer['id']]
    original_image = ROOT / display_record['originalDisplayPath']
    assert checksum(original_image) == display_record['originalDisplaySHA256']
    original_alpha = np.asarray(Image.open(original_image).convert('RGBA'))[:, :, 3]
    assert np.array_equal(original_alpha, rgba[:, :, 3]), 'Preserve every original nodata and exterior alpha pixel exactly.'
    assert hashlib.sha256(original_alpha.tobytes()).hexdigest() == display_record['originalAlphaSHA256']
    assert display_record['checks']['originalAlphaPreservedExactly'] is True
    assert shared_state['nativeBefore'] == shared_state['nativeAfter'], 'Display preparation must not change analytical raster bytes.'
    height, width = rgba.shape[:2]
    alpha = rgba[:, :, 3]
    assert set(np.unique(alpha)).issubset({0, 255})
    assert clip['displaySHA256'] == checksum(image)
    forward = Transformer.from_crs(4326, 3857, always_xy=True)
    inverse = Transformer.from_crs(3857, 4326, always_xy=True)
    corners = [forward.transform(*point) for point in layer['imageCoordinates']]
    grid = from_bounds(corners[0][0], corners[2][1], corners[1][0], corners[0][1], width, height)
    projected = transform(forward.transform, province)
    inside = geometry_mask([mapping(projected)], (height, width), grid, invert=True)
    assert int((~inside).sum()) > 1000
    assert np.count_nonzero(alpha[~inside]) == 0, f'{era}/{layer["id"]}: opaque pixels outside boundary.'
    assert np.count_nonzero(alpha[inside]) > 1000
    opaque = np.flatnonzero(alpha == 255)
    positions = opaque[np.linspace(0, len(opaque) - 1, min(256, len(opaque)), dtype=int)]
    rows, columns = np.unravel_index(positions, alpha.shape)
    x, y = xy(grid, rows, columns)
    lng, lat = inverse.transform(x, y)
    coordinates = list(zip(lng, lat))
    source_path = ROOT / (layer.get('inspectionRasterPath') or layer['rasterPath'])
    original = [(item['value'], item['label'], item['color']) for item in layer['classes']]
    assert original == NATIVE_CLASSES[layer['id']], 'Preserve original source classes, codes and analytical colours.'
    legend = layer['displayLegend']
    by_group = {item['value']: item for item in legend}
    assert len(legend) == len(by_group) == 10 and set(by_group) == SHARED_GROUP_IDS
    assert len({item['color'] for item in legend}) == 10, 'Each shared viewing group needs a distinct colour.'
    assert by_group['plantation']['sourceOnly'] == 'historical'
    assert by_group['snow']['sourceOnly'] == by_group['moss']['sourceOnly'] == 'worldcover'
    assert layer['displayLegendVersion'] == 'land-cover-comparison-v1'
    assert layer.get('displayLegendNote'), 'Explain that the shared groups do not replace source classifications.'
    groups = {int(code): group for code, group in layer['displayClassGroups'].items()}
    assert groups == EXPECTED_DISPLAY_GROUPS[layer['id']], 'Every native class must map to the reviewed broad viewing group exactly once.'
    assert set(groups) == {item[0] for item in NATIVE_CLASSES[layer['id']]}
    palette = {code: tuple(int(by_group[group]['color'][i:i + 2], 16) for i in (1, 3, 5))
               for code, group in groups.items()}
    with rasterio.open(source_path) as source:
        assert source.crs.to_epsg() == 4326
        values = [int(value[0]) for value in source.sample(coordinates)]
    assert set(values).issubset(palette)
    expected = np.asarray([palette[value] for value in values], dtype='uint8')
    assert np.array_equal(rgba[rows, columns, :3], expected), 'Shared colours must follow the actual nearest native class through the reviewed crosswalk.'
    index = len(coordinates) // 2
    point = coordinates[index]
    assert province.covers(Point(*point))
    inside_response = client.get('/api/inspect', params={'layerId': layer['id'], 'territory': era, 'lng': point[0], 'lat': point[1]})
    assert inside_response.status_code == 200, inside_response.text
    assert inside_response.json()['status'] == 'valid' and inside_response.json()['value'] == values[index]
    outside_row, outside_column = np.unravel_index(np.flatnonzero(~inside)[0], alpha.shape)
    outside_x, outside_y = xy(grid, outside_row, outside_column)
    outside_lng, outside_lat = inverse.transform(outside_x, outside_y)
    assert not province.covers(Point(outside_lng, outside_lat))
    response = client.get('/api/inspect', params={'layerId': layer['id'], 'territory': era, 'lng': outside_lng, 'lat': outside_lat})
    assert response.status_code == 200, response.text
    assert response.json()['status'] == 'outside_display_boundary' and response.json()['value'] is None
    image_response = client.get(layer['imageUrl'])
    assert image_response.status_code == 200
    assert hashlib.sha256(image_response.content).hexdigest() == checksum(image)
    island_pixels = geometry_mask([mapping(transform(forward.transform, island))], alpha.shape, grid, invert=True)
    island_visible = int(np.count_nonzero(alpha[island_pixels]))
    if layer['id'] == 'esa-worldcover':
        assert island_visible > 0, 'WorldCover must retain real Cồn Cỏ pixels.'
    return {'displayShape': [height, width], 'boundarySHA256': checksum(boundary_path),
            'displaySHA256': checksum(image), 'transparentExteriorPixels': int((~inside).sum()),
            'paintedInteriorPixels': int(np.count_nonzero(alpha[inside])),
            'paintedConCoPixels': island_visible, 'nativePixelProbes': len(values),
            'nativeProbeClassCounts': dict(Counter(values)), 'eraInspectionAndServingVerified': True,
            'sharedLegendVerified': True, 'nativeClassesUnchanged': True,
            'originalAlphaPreservedExactly': True}


def main():
    from fastapi.testclient import TestClient
    from server.main import app
    sources = {name: source_download(name) for name in PINNED_INPUTS}
    report = {'result': 'passed', 'source': 'GIS.vn public simplified display datasets',
              'provinceGeometrySourceExact': True, 'providerSimplificationDisclosed': True, 'territories': {}}
    ids = {}
    common_legend = None
    with TestClient(app) as client:
        for era, expected in ERAS.items():
            response = client.get('/api/catalog', params={'territory': era})
            assert response.status_code == 200
            catalog = response.json()
            profile = catalog['territory']
            assert profile['id'] == era and profile['nationalProvinceCount'] == expected['provinceCount']
            source = selected(sources[era + '-provinces'], expected['provinceCode'])
            assert len(source) == 1
            boundary_path = ROOT / profile['boundaryPath']
            boundary_records = features(boundary_path)
            assert len(boundary_records) == 1 and boundary_records[0]['geometry'] == source[0]['geometry']
            province = shape(boundary_records[0]['geometry'])
            assert province.is_valid and province.geom_type == 'MultiPolygon'
            assert np.allclose(profile['bounds'], province.bounds, rtol=0, atol=1e-10)
            assert checksum(ROOT / 'data/derived' / Path(profile['boundaryUrl']).name) == checksum(boundary_path)
            served = client.get(profile['boundaryUrl'])
            assert served.status_code == 200 and hashlib.sha256(served.content).hexdigest() == checksum(boundary_path)
            layers = {item['id']: item for item in catalog['layers']}
            for identifier in ('esa-worldcover', 'historical-landuse-zenodo'):
                legend = layers[identifier]['displayLegend']
                if common_legend is None:
                    common_legend = legend
                assert legend == common_legend, 'All four era/source display variants must share the same legend order, labels and colours.'
            administrative = layers[LAYER_ID]
            assert administrative['nationalProvinceCount'] == expected['provinceCount']
            assert '70%' in json.dumps(administrative, ensure_ascii=False), 'Disclose provider display simplification.'
            subdivisions = selected(sources[expected['unitFile']], expected['provinceCode'])
            assert len(subdivisions) == expected['unitCount']
            admin_report, island = validate_subdivisions(administrative, province, subdivisions, era, expected, client)
            ids[era] = {str(item['id']) for item in features(ROOT / administrative['canonicalPath'])}
            raster_report = {identifier: validate_raster(layers[identifier], profile, province, island, era, client)
                             for identifier in ('esa-worldcover', 'historical-landuse-zenodo')}
            report['territories'][era] = {'nationalProvinceCount': expected['provinceCount'],
                                          'provinceCode': expected['provinceCode'], **admin_report, 'rasters': raster_report}
    assert not ids['pre2025'].intersection(ids['post2025']), 'Stable unit IDs must remain unambiguous across eras.'
    actual = {path: checksum(ROOT / path) for path in BASELINE_CANONICAL_SHA256}
    assert actual == BASELINE_CANONICAL_SHA256, 'Preserve original crater/study analytical assets.'
    report['originalStudyInputsUnchanged'] = True
    report['nativeRastersAndClassDefinitionsUnchanged'] = True
    report['sharedLandcoverLegend'] = {'version': 'land-cover-comparison-v1',
                                      'groups': len(common_legend), 'fourVariantsIdentical': True}
    destination = ROOT / 'data/manifests/boundary-display-independent-check.json'
    previous = read(destination) if destination.exists() else {}
    archive = destination.with_name('boundary-display-pre-gis-vn-independent-check.json')
    if previous and previous.get('source') != report['source'] and not archive.exists():
        archive.write_text(json.dumps(previous, ensure_ascii=False, indent=2) + '\n')
    temporary = destination.with_name(destination.name + '.tmp')
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    temporary.replace(destination)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
