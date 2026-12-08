#!/usr/bin/env python3
"""Register GIS.vn's public 63/34-province map geometry without guessing eras.

Only the site's openly displayed, provider-simplified GeoJSON is used. Guarded
full-detail exports are not accessed. Original downloads and receipts remain in
data/raw/gis-vn. Province and unit polygon coordinates are never repaired,
smoothed or dissolved into a substitute province outline.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import unicodedata

from shapely.geometry import mapping, shape
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
RAW = DATA / 'raw/gis-vn'
PROCESSED = DATA / 'processed'
DERIVED = DATA / 'derived'
STATE = DATA / 'manifests/gis-vn-boundaries.json'
LAYER_ID = 'quang-tri-districts-pre2025'  # Preserve existing visibility preference.
SOURCE_ID = 'gis-vn-administrative-boundaries'
LICENSE = 'Not specified for the public map-display GeoJSON'
DETAIL = 'GIS.vn public map detail; provider filename marks 70% geometry reduction. Positional accuracy is not quantified.'
CONFIG = {
    'pre2025': {'provinceCount': 63, 'provinceCode': '45', 'unitKind': 'district',
                'units': 'districts', 'unitCount': 10, 'unitCode': 'ma_huyen',
                'unitName': 'ten_huyen', 'page': 'https://gis.vn/ban-do-hanh-chinh-viet-nam-truoc-01-07',
                'period': 'Before 1 July 2025 · 63-province system',
                'layerName': 'District boundaries · pre-2025'},
    'post2025': {'provinceCount': 34, 'provinceCode': '44', 'unitKind': 'commune',
                 'units': 'communes', 'unitCount': 78, 'unitCode': 'ma_xa',
                 'unitName': 'ten_xa', 'page': 'https://gis.vn/ban-do-hanh-chinh-viet-nam',
                 'period': 'From 1 July 2025 · 34-province system',
                 'layerName': 'Commune boundaries · post-2025'},
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rel(path):
    return str(Path(path).relative_to(ROOT))


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':')))
    tmp.replace(path)


def fc(features):
    return {'type': 'FeatureCollection', 'features': features}


def simple_name(text):
    return unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode().lower()


def checked_source(name):
    path = RAW / (name + '.geojson')
    receipt = json.loads((RAW / (name + '.receipt.json')).read_text())
    if sha(path) != receipt['sha256'] or path.stat().st_size != receipt['bytes']:
        raise ValueError('The archived public download differs from its recorded receipt: ' + name)
    source = json.loads(path.read_text())
    if source['type'] != 'FeatureCollection' or len(source['features']) != receipt['featureCount']:
        raise ValueError('The recorded source feature count differs: ' + name)
    return source, receipt


def save_copies(name, content):
    dump(PROCESSED / name, content)
    dump(DERIVED / name, content)


def archive_replaced_references():
    """Retain the former 2020-derived assets before replacing active names."""
    archive = DATA / 'raw/geoboundaries/pre2025-2020/previous-display-reference'
    archive.mkdir(parents=True, exist_ok=True)
    for name in ['quang-tri-pre2025-boundary.geojson', 'quang-tri-post2025-boundary.geojson',
                 'quang-tri-boundary.geojson', 'quang-tri-pre2025-districts.geojson',
                 'quang-tri-pre2025-district-lines.geojson', 'quang-tri-pre2025-district-labels.geojson']:
        source = PROCESSED / name
        if not source.exists():
            source = DERIVED / name
        if source.exists() and not (archive / name).exists():
            shutil.copyfile(source, archive / name)


def prepare_era(era, spec):
    provinces, province_receipt = checked_source(era + '-provinces')
    units, unit_receipt = checked_source(era + '-' + spec['units'])
    codes = [feature['properties'].get('ma_tinh') for feature in provinces['features']]
    if len(provinces['features']) != spec['provinceCount'] or len(set(codes)) != spec['provinceCount']:
        raise ValueError('Wrong national administrative era for ' + era)
    selected = [feature for feature in provinces['features']
                if feature['properties'].get('ma_tinh') == spec['provinceCode']
                and feature['properties'].get('ten_tinh') == 'Quảng Trị']
    if len(selected) != 1:
        raise ValueError('Expected exactly one source province for ' + era)
    original = selected[0]
    province = shape(original['geometry'])
    if province.is_empty or not province.is_valid or province.geom_type not in ('Polygon', 'MultiPolygon'):
        raise ValueError('Invalid source Quảng Trị province geometry')
    west, south, east, north = province.bounds
    if not (105 < west < east < 108 and 16 < south < north < 18.5):
        raise ValueError('Province coordinates do not match expected longitude-latitude region')
    members = [feature for feature in units['features']
               if feature['properties'].get('ma_tinh') == spec['provinceCode']
               and feature['properties'].get('ten_tinh') == 'Quảng Trị']
    member_codes = [feature['properties'].get(spec['unitCode']) for feature in members]
    if len(members) != spec['unitCount'] or len(set(member_codes)) != spec['unitCount']:
        raise ValueError('Unexpected selected administrative unit count or duplicate codes')
    if any(not shape(feature['geometry']).is_valid or shape(feature['geometry']).is_empty for feature in members):
        raise ValueError('A selected source administrative unit is invalid')
    con_co = [feature for feature in members if 'con co' in simple_name(feature['properties'][spec['unitName']])]
    if len(con_co) != 1 or not province.intersects(shape(con_co[0]['geometry'])):
        raise ValueError('The island unit Cồn Cỏ is missing from the selected province')
    if era == 'post2025' and Counter(feature['properties']['loai'] for feature in members) != Counter({'Xã': 69, 'Phường': 8, 'Đặc khu': 1}):
        raise ValueError('Post-reform units must contain 69 communes, 8 wards and Cồn Cỏ special zone')

    attribution = f"GIS.vn / VN2000.vn · {spec['provinceCount']}-province public administrative map"
    boundary_id = f"gis-vn-{era}-province-{spec['provinceCode']}"
    boundary_feature = {'type': 'Feature', 'id': boundary_id,
                        'properties': {**original['properties'], 'name': f'Quảng Trị · {era.replace("2025", "-2025")}',
                                       'boundaryId': boundary_id, 'administrativeEra': era,
                                       'nationalProvinceCount': spec['provinceCount'], 'sourceUrl': spec['page'],
                                       'sourceDetail': DETAIL},
                        'geometry': original['geometry']}
    boundary_name = f'quang-tri-{era}-boundary.geojson'
    save_copies(boundary_name, fc([boundary_feature]))
    canonical = []
    for feature in members:
        record_id = f"{era}:{spec['unitKind']}:{feature['properties'][spec['unitCode']]}"
        canonical.append({'type': 'Feature', 'id': record_id,
                          'properties': {**feature['properties'], 'record_id': record_id,
                                         'nativeName': feature['properties'][spec['unitName']],
                                         'administrativeEra': era},
                          'geometry': feature['geometry']})
    unit_name = f"quang-tri-{era}-{spec['units']}.geojson"
    save_copies(unit_name, fc(canonical))
    geometries = {feature['id']: shape(feature['geometry']) for feature in canonical}
    unit_union = unary_union(list(geometries.values()))
    # The provider simplifies province and units independently. Remove the
    # units' own exterior FIRST, then clip to the exact source province. This
    # avoids a second solid province outline against the one dashed exterior.
    internal_by_id = {identifier: geometry.boundary.difference(unit_union.boundary).intersection(province).difference(province.boundary)
                      for identifier, geometry in geometries.items()}
    expected_internal = unary_union(list(internal_by_id.values()))
    labels, lines = [], []
    claimed = None
    for feature in sorted(canonical, key=lambda row: row['id']):
        geometry = geometries[feature['id']]
        label = geometry.intersection(province).representative_point()
        if not geometry.covers(label) or not province.covers(label):
            raise ValueError('An administrative label is outside its source unit or selected province')
        labels.append({**feature, 'geometry': mapping(label)})
        internal = internal_by_id[feature['id']]
        if claimed is not None:
            internal = internal.difference(claimed)
        if internal.is_empty:
            continue
        if internal.geom_type not in ('LineString', 'MultiLineString'):
            raise ValueError('An administrative display border has an unexpected geometry type')
        lines.append({**feature, 'geometry': mapping(internal)})
        claimed = internal if claimed is None else unary_union([claimed, internal])
    if claimed is None or not claimed.equals(expected_internal) or claimed.intersection(province.boundary).length != 0:
        raise ValueError(f'Internal display borders mismatch: era={era},difference={claimed.symmetric_difference(expected_internal).length if claimed else None},exterior={claimed.intersection(province.boundary).length if claimed else None}')
    label_name = f"quang-tri-{era}-{spec['unitKind']}-labels.geojson"
    line_name = f"quang-tri-{era}-{spec['unitKind']}-lines.geojson"
    save_copies(label_name, fc(labels))
    save_copies(line_name, fc(lines))
    canonical_sha = sha(PROCESSED / unit_name)
    limitations = [
        'These boundaries follow the selected administrative era shown on GIS.vn.',
        'The public map files have reduced geometry detail (provider marks 70% reduction); this is not a surveyed legal boundary or a positional-accuracy claim.',
        'Province and subdivision shapes are simplified separately. The exact source province sets the crop; only internal subdivision lines are displayed.',
        'The public map-display data does not state an explicit reuse license. Source links and the original downloads are retained.',
    ]
    description = ('Ten district-level units in old Quảng Trị, including Đông Hà, Quảng Trị town and Cồn Cỏ. '
                   'Uses GIS.vn’s 63-province map for the period before 1 July 2025. '
                   if era == 'pre2025' else
                   'The merged Quảng Trị has 78 commune-level units: 69 communes, 8 wards and Cồn Cỏ special zone. '
                   'Uses GIS.vn’s 34-province map from 1 July 2025. ')
    description += 'The public map shapes have reduced detail.'
    variant = {'name': spec['layerName'], 'cluster': 'Boundaries', 'importance': 2,
               'catalogue_access': 'Public', 'catalogue_confidence': 'Documented',
               'suggested_resource_kind': 'dataset_candidate', 'access': 'public', 'acquisition': 'ready',
               'capabilities': {'canRender': True, 'canInspect': True, 'canAnalyze': False},
               'dataNature': 'boundary', 'type': 'geojson', 'description': description,
               'publisher': 'GIS.vn / VN2000.vn', 'source_url': spec['page'],
               'raw_asset_url': unit_receipt['url'], 'reference_url': spec['page'],
               'referenceNote': 'Uses the openly displayed map GeoJSON. Guarded full-detail exports were not accessed.',
               'license': LICENSE, 'attribution': attribution, 'observation_period': spec['period'],
               'availableYears': [], 'retrieved_at': unit_receipt['retrievedAt'],
               'retrieval_date': unit_receipt['retrievedAt'][:10],
               'release_version': 'Public map snapshot · ' + unit_receipt['retrievedAt'][:10],
               'version': 'gis-vn-' + era + '-' + canonical_sha[:16],
               'featureCount': len(canonical), 'nationalProvinceCount': spec['provinceCount'],
               'coverage': 'full', 'bounds': list(province.bounds), 'originalCRS': 'EPSG:4326 (GeoJSON convention)',
               'canonicalPath': rel(PROCESSED / unit_name), 'checksum': canonical_sha,
               'render': {'type': 'administrative-boundary', 'url': '/api/data/' + unit_name,
                          'lineUrl': '/api/data/' + line_name, 'labelUrl': '/api/data/' + label_name,
                          'labelField': 'nativeName', 'idField': 'record_id', 'color': '#e5e3d6'},
               'legend': [{'label': 'Internal district boundary' if era == 'pre2025' else 'Internal commune / ward boundary', 'color': '#e5e3d6'}],
               'resolution': DETAIL, 'limitations': limitations,
               'processing_steps': ['Checked national province count and selected Quảng Trị by original province code and name.',
                                    'Preserved exact selected source polygon coordinates and all original attributes.',
                                    'Used province source geometry directly, without dissolving historical districts into a new outline.',
                                    'Removed unit-union exterior, clipped internal borders to the selected province and deduplicated shared segments.',
                                    'Placed each label inside both its source unit and the selected province.'],
               'provenancePath': rel(STATE),
               'territoryCoverage': {'status': 'full' if era == 'pre2025' else 'extended',
                                     'message': 'All ' + str(len(canonical)) + ' units from the selected administrative era are available.'}}
    profile = {'id': era, 'name': 'Quảng Trị · ' + era.replace('2025', '-2025'),
               'label': 'Pre-2025' if era == 'pre2025' else 'Post-2025',
               'description': 'Former Quảng Trị · 63-province system' if era == 'pre2025' else 'Merged Quảng Trị · 34-province system',
               'boundaryUrl': '/api/data/' + boundary_name, 'boundaryPath': rel(PROCESSED / boundary_name),
               'bounds': list(province.bounds), 'attribution': attribution,
               'boundaryId': boundary_id, 'boundaryYear': spec['period'], 'geometryYear': spec['period'],
               'nationalProvinceCount': spec['provinceCount'], 'provinceCode': spec['provinceCode'],
               'sourceEra': era, 'sourceUrl': spec['page'], 'rawAssetUrl': province_receipt['url'],
               'geometrySHA256': sha(PROCESSED / boundary_name), 'license': LICENSE,
               'sourceDetail': DETAIL, 'provenancePath': rel(STATE)}
    if era == 'post2025':
        profile['effectiveDate'] = '2025-07-01'
    else:
        profile['effectiveBefore'] = '2025-07-01'
    state = {'nationalProvinceCount': spec['provinceCount'], 'provinceCode': spec['provinceCode'],
             'sourcePage': spec['page'], 'provinceSource': {'path': rel(RAW / (era + '-provinces.geojson')), **province_receipt},
             'unitSource': {'path': rel(RAW / (era + '-' + spec['units'] + '.geojson')), **unit_receipt},
             'boundaryPath': profile['boundaryPath'], 'boundarySHA256': profile['geometrySHA256'],
             'unitPath': variant['canonicalPath'], 'unitSHA256': canonical_sha,
             'labelPath': rel(DERIVED / label_name), 'labelSHA256': sha(DERIVED / label_name),
             'linePath': rel(DERIVED / line_name), 'lineSHA256': sha(DERIVED / line_name),
             'bounds': list(province.bounds), 'unitCount': len(canonical), 'labelCount': len(labels),
             'internalLineFeatureCount': len(lines), 'unitCodes': member_codes,
             'includesConCo': True, 'conCoCode': con_co[0]['properties'][spec['unitCode']],
             'polygonParts': len(province.geoms) if province.geom_type == 'MultiPolygon' else 1,
             'geometryPreservedExactly': True, 'unitCoordinatesPreservedExactly': True,
             'sourceCoordinateConvention': 'RFC 7946 GeoJSON longitude/latitude degrees; no source crs member',
             'internalLineTreatment': 'Unit boundaries minus unit-union exterior; intersect exact source province; remove province boundary; deduplicate shared lines.',
             'subdivisionUnionEqualsProvince': unit_union.equals(province),
             'license': LICENSE, 'attribution': attribution, 'limitations': limitations}
    return profile, variant, state


def main():
    archive_replaced_references()
    prepared = {era: prepare_era(era, spec) for era, spec in CONFIG.items()}
    manifest = json.loads((DATA / 'manifest.json').read_text())
    manifest['territories'] = [prepared[era][0] for era in CONFIG]
    pre, pre_layer, _ = prepared['pre2025']
    _, post_layer, _ = prepared['post2025']
    layer = {'id': LAYER_ID, **pre_layer, 'territoryVariants': {'post2025': post_layer}}
    manifest['layers'] = [layer if row['id'] == LAYER_ID else row for row in manifest['layers']]
    manifest['sources'] = [layer if row['id'] == LAYER_ID else row for row in manifest.get('sources', [])]
    # Preserve the archived OCHA source as such; it no longer claims to back
    # an active filename overwritten with the user's requested GIS.vn source.
    for source in manifest['sources']:
        if source['id'] != 'geoboundaries-vietnam':
            continue
        for key in ['geojsonUrl', 'canonicalPath', 'geometrySHA256', 'bounds', 'territoryVariants']:
            source.pop(key, None)
        source.update({'activeDisplayReference': False, 'usedAsDisplayBoundary': False,
                       'boundaryReferenceReady': True,
                       'description': 'Archived 2020 OCHA / Government of Viet Nam administrative geometry. GIS.vn now supplies the active pre-2025 and post-2025 map boundaries.',
                       'archivedReferencePath': 'data/raw/geoboundaries/pre2025-2020/previous-display-reference',
                       'access_result': 'The pinned historical archive is retained; it no longer supplies the active province outline.'})
    source = {'id': SOURCE_ID, 'name': 'GIS.vn · 63 / 34-province administrative maps',
              'cluster': 'Boundaries', 'importance': 2, 'access': 'public', 'acquisition': 'ready',
              'capabilities': {'canRender': False, 'canInspect': False, 'canAnalyze': False},
              'dataNature': 'boundary', 'description': 'Era-specific province outlines from GIS.vn’s publicly displayed 63-province and 34-province maps. The source reduces geometry detail.',
              'source_url': CONFIG['pre2025']['page'], 'reference_url': CONFIG['post2025']['page'],
              'publisher': 'GIS.vn / VN2000.vn', 'license': LICENSE,
              'observation_period': 'Before / from 1 July 2025', 'resolution': DETAIL,
              'activeDisplayReference': True, 'usedAsDisplayBoundary': True, 'boundaryReferenceReady': True,
              'provenancePath': rel(STATE), 'limitations': pre_layer['limitations']}
    manifest['sources'] = [row for row in manifest['sources'] if row['id'] != SOURCE_ID] + [source]
    manifest['provinceBoundary'] = {**pre, 'geojsonUrl': pre['boundaryUrl'], 'canonicalPath': pre['boundaryPath'],
                                    'isStudyCoverage': False, 'derived': False, 'includesConCo': True}
    # Legacy fallback filenames mirror the pre-reform source, never a third
    # independent outline. Active consumers use the explicit era profile.
    save_copies('quang-tri-boundary.geojson', json.loads((PROCESSED / 'quang-tri-pre2025-boundary.geojson').read_text()))
    manifest['initialBounds'] = pre['bounds']
    state = {'version': 'gis-vn-public-administrative-v1', 'preparedAt': datetime.now(timezone.utc).isoformat(),
             'publisher': 'GIS.vn / VN2000.vn', 'license': LICENSE, 'sourceDetail': DETAIL,
             'downloadRoute': 'Public map-display GeoJSON; no protected full-detail exports used',
             'territories': {era: prepared[era][2] for era in CONFIG}}
    dump(STATE, state)
    dump(DATA / 'manifest.json', manifest)
    print(json.dumps({'ready': True, 'territories': {era: {'provinceCount': row[2]['nationalProvinceCount'], 'unitCount': row[2]['unitCount'], 'boundarySHA256': row[2]['boundarySHA256']} for era, row in prepared.items()}}))


if __name__ == '__main__':
    main()
