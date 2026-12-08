#!/usr/bin/env python3
"""Prepare district labels and internal borders from the verified 2020 source.

This offline preparation reuses the original ten district geometries selected
for the active pre-2025 province outline. It does not alter their geometry.
"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from shapely.geometry import mapping, shape
from shapely.ops import unary_union


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
CANONICAL = DATA / 'processed/quang-tri-pre2025-districts.geojson'
PROVINCE = DATA / 'processed/quang-tri-pre2025-boundary.geojson'
BOUNDARY_PROVENANCE = DATA / 'manifests/quang-tri-pre2025-boundary.json'
DERIVED = DATA / 'derived'
LINE_FILE = DERIVED / 'quang-tri-pre2025-district-lines.geojson'
LABEL_FILE = DERIVED / 'quang-tri-pre2025-district-labels.geojson'
DISPLAY_POLYGONS = DERIVED / CANONICAL.name
PROVENANCE = DATA / 'manifests/district-overlay.json'
LAYER_ID = 'quang-tri-districts-pre2025'
VERSION = 'quang-tri-district-overlay-v1'
GISVN_REFERENCE = 'https://gis.vn/ban-do-hanh-chinh-viet-nam-truoc-01-07'


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def relative(path):
    return str(path.relative_to(ROOT))


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False,
                                    separators=(',', ':')))
    temporary.replace(path)


def upsert(rows, item):
    existing = next((row for row in rows if row['id'] == item['id']), {})
    result = [row for row in rows if row['id'] != item['id']]
    result.append({**existing, **item})
    return result


def prepare():
    districts = json.loads(CANONICAL.read_text())
    province_data = json.loads(PROVINCE.read_text())
    source = json.loads(BOUNDARY_PROVENANCE.read_text())
    features = districts['features']
    province = shape(province_data['features'][0]['geometry'])
    if len(features) != 10 or len({feature['id'] for feature in features}) != 10:
        raise ValueError('Expected ten uniquely identified original district records')
    geometries = {feature['id']: shape(feature['geometry']) for feature in features}
    if not all(geometry.is_valid and not geometry.is_empty for geometry in geometries.values()):
        raise ValueError('A canonical district geometry is invalid')
    union = unary_union(list(geometries.values()))
    if not union.equals(province):
        raise ValueError('Districts do not exactly form the active province outline')

    borders = []
    labels = []
    claimed_borders = None
    for feature in sorted(features, key=lambda item: item['properties']['officialCode']):
        geometry = geometries[feature['id']]
        label = geometry.representative_point()
        if not geometry.contains(label):
            raise ValueError('District label falls outside its source polygon')
        display_properties = {**feature['properties'], 'record_id': feature['id']}
        labels.append({**feature, 'properties': display_properties, 'geometry': mapping(label)})

        internal = geometry.boundary.difference(province.boundary)
        if claimed_borders is not None:
            internal = internal.difference(claimed_borders)
        if internal.is_empty:
            continue
        if internal.geom_type not in ('LineString', 'MultiLineString'):
            raise ValueError('An internal boundary has an unexpected geometry type')
        if internal.intersection(province.boundary).length != 0:
            raise ValueError('District overlay includes part of the province exterior')
        borders.append({**feature, 'properties': display_properties, 'geometry': mapping(internal)})
        claimed_borders = internal if claimed_borders is None else unary_union([claimed_borders, internal])

    expected_borders = unary_union([geometry.boundary for geometry in geometries.values()]).difference(province.boundary)
    if claimed_borders is None or not claimed_borders.equals(expected_borders):
        raise ValueError('Internal district borders are incomplete')
    if len(labels) != 10:
        raise ValueError('The district label collection is incomplete')
    write_json(LINE_FILE, {'type': 'FeatureCollection', 'features': borders})
    write_json(LABEL_FILE, {'type': 'FeatureCollection', 'features': labels})
    # The unchanged full polygons remain available for original-record inspection.
    write_json(DISPLAY_POLYGONS, districts)
    canonical_hash = sha256(CANONICAL)
    if sha256(DISPLAY_POLYGONS) != canonical_hash:
        if json.loads(DISPLAY_POLYGONS.read_text()) != districts:
            raise ValueError('The display polygon collection differs from the canonical records')

    prepared_at = datetime.now(timezone.utc).isoformat()
    layer = {
        'id': LAYER_ID,
        'name': 'District boundaries · pre-2025',
        'cluster': 'Boundaries',
        'importance': 2,
        'catalogue_access': 'Public',
        'catalogue_confidence': 'Documented',
        'suggested_resource_kind': 'dataset_candidate',
        'access': 'public',
        'acquisition': 'ready',
        'capabilities': {'canRender': True, 'canInspect': True, 'canAnalyze': False},
        'dataNature': 'boundary',
        'type': 'geojson',
        'description': 'The ten district-level units of pre-2025 Quảng Trị, including Đông Hà city, Quảng Trị town and Cồn Cỏ. Names and internal borders use the same 2020 source as the province outline.',
        'publisher': 'OCHA ROAP / Government of Viet Nam, via geoBoundaries',
        'source_url': 'https://data.humdata.org/dataset/viet-nam-administrative-boundaries-polygon-polyline',
        'raw_asset_url': source['sourceArchiveUrl'],
        'reference_url': GISVN_REFERENCE,
        'referenceNote': 'GIS.vn was supplied as an administrative-map reference. Its protected GIS exports were not downloaded. The district geometry comes from the verified 2020 OCHA/Government of Viet Nam source.',
        'license': source['license'],
        'attribution': 'OCHA ROAP / Government of Viet Nam (2020), via geoBoundaries; district labels and internal-border display; CC BY 3.0 IGO',
        'observation_period': '2020 · pre-2025 districts',
        'availableYears': [2020],
        'retrieved_at': source.get('retrievedAt'),
        'retrieval_date': source.get('retrievedAt', '')[:10] if source.get('retrievedAt') else None,
        'prepared_at': prepared_at,
        'release_version': '2020 source boundaries',
        'version': VERSION + '-' + canonical_hash[:12],
        'featureCount': len(features),
        'coverage': 'full',
        'bounds': list(province.bounds),
        'originalCRS': 'EPSG:4326',
        'canonicalPath': relative(CANONICAL),
        'checksum': canonical_hash,
        'render': {
            'type': 'administrative-boundary',
            'url': '/api/data/' + DISPLAY_POLYGONS.name,
            'lineUrl': '/api/data/' + LINE_FILE.name,
            'labelUrl': '/api/data/' + LABEL_FILE.name,
            'labelField': 'nativeName',
            'idField': 'record_id',
            'color': '#e5e3d6',
        },
        'legend': [{'label': 'Internal district boundary', 'color': '#e5e3d6'}],
        'resolution': 'Original district polygons with no smoothing. Positional accuracy is not quantified by this app.',
        'limitations': [
            'These are 2020 district boundaries for the pre-2025 province. They describe that historical administrative geography.',
            'District names and official unit codes are joined from independently checked membership records. Original source fields are retained.',
            'District borders are a map reference. They do not represent imagery coverage or land safety.',
        ],
        'processing_steps': [
            'Reused the ten original district polygons selected and verified for the active province outline.',
            'Confirmed their exact union equals the active pre-2025 province geometry.',
            'Removed the province exterior and deduplicated shared internal lines for display.',
            'Placed each name at a representative point contained in its original district polygon.',
            'Preserved original feature IDs and properties for record inspection.',
        ],
        'provenancePath': relative(PROVENANCE),
    }
    provenance = {
        'version': VERSION,
        'preparedAt': prepared_at,
        'canonicalPath': relative(CANONICAL),
        'canonicalSHA256': canonical_hash,
        'provincePath': relative(PROVINCE),
        'provinceSHA256': sha256(PROVINCE),
        'sourceProvenancePath': relative(BOUNDARY_PROVENANCE),
        'sourceArchiveUrl': source['sourceArchiveUrl'],
        'sourceArchiveSHA256': source['sourceSHA256'],
        'sourceYear': '2020',
        'sourceCrs': 'EPSG:4326',
        'license': source['license'],
        'attribution': layer['attribution'],
        'referenceUrl': GISVN_REFERENCE,
        'referenceIsGeometrySource': False,
        'districtCount': len(features),
        'labelCount': len(labels),
        'lineFeatureCount': len(borders),
        'displayPolygonPath': relative(DISPLAY_POLYGONS),
        'displayPolygonSHA256': sha256(DISPLAY_POLYGONS),
        'linePath': relative(LINE_FILE),
        'lineSHA256': sha256(LINE_FILE),
        'labelPath': relative(LABEL_FILE),
        'labelSHA256': sha256(LABEL_FILE),
        'checks': {
            'districtUnionEqualsActiveProvince': True,
            'allLabelsInsideOriginalDistricts': True,
            'provinceExteriorOverlapLength': 0,
            'internalBordersComplete': True,
            'originalCanonicalGeometryUnchanged': True,
        },
        'lineOwnership': 'Each shared internal segment is assigned to the first district in official-code order. Stable IDs refer to that original district.',
    }
    write_json(PROVENANCE, provenance)
    manifest_path = DATA / 'manifest.json'
    manifest = json.loads(manifest_path.read_text())
    manifest['layers'] = upsert(manifest.get('layers', []), layer)
    manifest['sources'] = upsert(manifest.get('sources', []), layer)
    write_json(manifest_path, manifest)
    return provenance


if __name__ == '__main__':
    result = prepare()
    print(json.dumps({key: result[key] for key in ('districtCount', 'labelCount', 'lineFeatureCount', 'checks')}, ensure_ascii=False))
