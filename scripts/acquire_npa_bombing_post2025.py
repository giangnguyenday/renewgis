#!/usr/bin/env python3
"""Prepare the combined former Quang Tri and Quang Binh bombing-record layer.

Requires the original Quang Tri acquisition to exist. Saves a post-2025 variant
and its metadata without changing the original files or runtime catalogue.
Use --refresh for a new Quang Binh snapshot, or --prepare-only to work offline.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
import math
from pathlib import Path

import httpx
import numpy as np
from pyproj import Transformer

from acquire_npa_bombing import (
    APP_ID, DERIVED, LAYER_ID, PORTAL, PROCESSED, ROOT, SERVICE as SQT_SERVICE,
    VIEWER, downloaded_json, relative, sha256, utc_now, write_json,
)


RAW = ROOT / 'data/raw/npa-bombing-quang-binh'
NQT_SERVICE = ('https://services1.arcgis.com/9pLtiug18wgR3gBR/arcgis/rest/services/'
               'QB_Bombing_Strike/FeatureServer/73')
NQT_ITEM_ID = '559be393df16484db61d0828d53d99a1'
SQT_PROVENANCE = ROOT / 'data/manifests/npa-bombing-quang-tri.json'
OUTPUT_METADATA = ROOT / 'data/manifests/npa-bombing-post2025.json'


def acquire_northern_records(refresh=False, prepare_only=False):
    with httpx.Client(timeout=60, follow_redirects=True,
                      headers={'User-Agent': 'RENEW-local-research/1.0'}) as client:
        def get(url, name, params=None):
            return downloaded_json(client, url, RAW / name, params or {'f': 'json'},
                                   refresh=refresh, prepare_only=prepare_only)

        metadata, metadata_download = get(NQT_SERVICE, 'service-layer.json')
        item, item_download = get(PORTAL + NQT_ITEM_ID, 'service-item.json')
        if metadata.get('geometryType') != 'esriGeometryPoint':
            raise ValueError('The northern service must contain point geometries')
        if metadata.get('objectIdField') != 'OBJECTID':
            raise ValueError('The northern service stable identifier has changed')
        if 'geojson' not in metadata.get('supportedQueryFormats', '').lower():
            raise ValueError('The northern service cannot provide GeoJSON')
        count_result, _ = get(NQT_SERVICE + '/query', 'record-count.json',
                              {'f': 'json', 'where': '1=1', 'returnCountOnly': 'true'})
        id_result, _ = get(NQT_SERVICE + '/query', 'record-ids.json',
                           {'f': 'json', 'where': '1=1', 'returnIdsOnly': 'true'})
        count = count_result['count']
        expected_ids = sorted(id_result['objectIds'])
        if count != len(expected_ids) or len(set(expected_ids)) != count:
            raise ValueError('Northern source count and unique identifiers disagree')
        page_size = min(metadata.get('maxRecordCount', 2000), 2000)
        offsets = list(range(0, count, page_size))
        print(json.dumps({'northSourceRecords': count, 'sourceExtent': metadata.get('extent'),
                          'sourceOwner': item.get('owner'), 'licenseInfo': item.get('licenseInfo')},
                         ensure_ascii=False), flush=True)

        def page(offset):
            params = {'f': 'geojson', 'where': '1=1', 'outFields': '*', 'outSR': '4326',
                      'returnGeometry': 'true', 'orderByFields': 'OBJECTID ASC',
                      'resultOffset': offset, 'resultRecordCount': page_size}
            data, download = get(NQT_SERVICE + '/query', f'pages/{offset:08d}.geojson', params)
            if data.get('type') != 'FeatureCollection':
                raise ValueError('Northern service query did not return GeoJSON')
            features = data.get('features', [])
            if len(features) != min(page_size, count - offset):
                raise ValueError(f'Incomplete northern source page at offset {offset}')
            return offset, features, download

        pages = {}
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(page, offset) for offset in offsets]
            for future in as_completed(futures):
                offset, features, download = future.result()
                pages[offset] = (features, download)
                if len(pages) % 10 == 0 or len(pages) == len(offsets):
                    print(f'Northern source pages ready: {len(pages)}/{len(offsets)}', flush=True)
        features = [feature for offset in offsets for feature in pages[offset][0]]
        if [feature.get('id') for feature in features] != expected_ids:
            raise ValueError('Northern source features differ from its complete ordered identifiers')
        if not prepare_only:
            response = client.get(NQT_SERVICE, params={'f': 'json'})
            response.raise_for_status()
            current = response.json()
            if current.get('error') or current.get('editingInfo') != metadata.get('editingInfo'):
                raise ValueError('Northern service changed during download; rerun with --refresh')
        return metadata, item, features, [pages[offset][1] for offset in offsets], metadata_download, item_download


def original_southern_records():
    provenance = json.loads(SQT_PROVENANCE.read_text())
    for artifact in provenance['artifacts']:
        path = ROOT / artifact['path']
        if sha256(path) != artifact['sha256']:
            raise ValueError('Original southern artifact differs from its acquisition provenance')
    path = PROCESSED / 'npa-bombing-quang-tri.geojson'
    features = json.loads(path.read_text())['features']
    raw_dir = ROOT / 'data/raw/npa-bombing-quang-tri'
    expected = sorted(json.loads((raw_dir / 'record-ids.json').read_text())['objectIds'])
    if len(features) != provenance['recordCount'] or [feature.get('id') for feature in features] != expected:
        raise ValueError('Original southern records do not match their complete source identifiers')
    return features, provenance


def prepare(southern, southern_provenance, northern, metadata, item, downloads,
            metadata_download, item_download):
    combined = []
    coordinates = []
    dates = []
    original_ids = []
    for prefix, url, features in (('sqt', SQT_SERVICE, southern), ('nqt', NQT_SERVICE, northern)):
        for feature in features:
            geometry = feature.get('geometry') or {}
            point = geometry.get('coordinates', [])
            if geometry.get('type') != 'Point' or len(point) != 2:
                raise ValueError('Source record lacks a point geometry')
            if not all(isinstance(value, (int, float)) and math.isfinite(value) for value in point):
                raise ValueError('Source record has nonfinite coordinates')
            if not (-180 <= point[0] <= 180 and -90 <= point[1] <= 90):
                raise ValueError('Source coordinates lie outside WGS84 bounds')
            properties = feature['properties']
            source_id = properties['OBJECTID']
            if source_id != feature['id'] or 'source_service' in properties:
                raise ValueError('Original source identifier or provenance field is ambiguous')
            composite_id = f'{prefix}:{source_id}'
            combined.append({**feature, 'id': composite_id,
                             'properties': {**properties, 'source_service': url}})
            original_ids.append(source_id)
            coordinates.append(point)
            observed = properties.get('DATE_')
            if observed is not None:
                dates.append(datetime.fromtimestamp(observed / 1000, timezone.utc))
    ids = np.array([feature['id'] for feature in combined])
    if len(np.unique(ids)) != len(combined):
        raise ValueError('Composite feature identifiers are not unique')
    coordinates = np.array(coordinates, dtype='float64')
    canonical = PROCESSED / 'npa-bombing-post2025.geojson'
    write_json(canonical, {'type': 'FeatureCollection', 'features': combined})
    index = PROCESSED / 'npa-bombing-post2025.npz'
    temporary = index.with_name(index.stem + '.tmp.npz')
    np.savez_compressed(temporary, id=ids, longitude=coordinates[:, 0], latitude=coordinates[:, 1],
                        value=np.array(original_ids, dtype='int64'))
    temporary.replace(index)

    to_projected = Transformer.from_crs(4326, 32648, always_xy=True)
    x, y = to_projected.transform(coordinates[:, 0], coordinates[:, 1])
    cells = np.floor(np.column_stack((x, y)) / 1000).astype('int64')
    unique_cells, counts = np.unique(cells, axis=0, return_counts=True)
    to_geographic = Transformer.from_crs(32648, 4326, always_xy=True)
    grid = []
    for (column, row), count in zip(unique_cells, counts):
        west, south = int(column) * 1000, int(row) * 1000
        corners = [(west, south), (west + 1000, south), (west + 1000, south + 1000),
                   (west, south + 1000), (west, south)]
        ring = [[round(value, 7) for value in to_geographic.transform(*point)] for point in corners]
        grid.append({'type': 'Feature', 'id': f'npa-post2025-utm48n-{column}-{row}',
                     'properties': {'count': int(count), 'grid_size_m': 1000,
                                    'method': 'Count of source bombing records in EPSG:32648 aligned 1 km cells'},
                     'geometry': {'type': 'Polygon', 'coordinates': [ring]}})
    if int(counts.sum()) != len(combined):
        raise ValueError('Combined overview counts do not match source record counts')
    grid_path = DERIVED / 'npa-bombing-post2025-grid.geojson'
    write_json(grid_path, {'type': 'FeatureCollection', 'features': grid})
    bounds = [float(coordinates[:, 0].min()), float(coordinates[:, 1].min()),
              float(coordinates[:, 0].max()), float(coordinates[:, 1].max())]
    date_range = [min(dates).date().isoformat(), max(dates).date().isoformat()] if dates else None
    checksum = sha256(canonical)
    editing = metadata.get('editingInfo') or {}
    latest_retrieval = max([source['retrievedAt'] for source in downloads]
                           + [source['retrievedAt'] for source in southern_provenance['downloads']])
    coverage = {'status': 'extended',
                'message': 'Records from both former Quảng Trị and Quảng Bình are available. Recording completeness is not established.'}
    license_text = ('Former Quảng Trị source: '
                    + (southern_provenance.get('licenseInfo') or 'no explicit reuse license provided')
                    + '. Former Quảng Bình source: '
                    + (item.get('licenseInfo') or 'no explicit reuse license provided') + '.')
    override = {
        'canonicalPath': relative(canonical), 'indexPath': relative(index), 'arrayPath': relative(index),
        'bounds': bounds, 'featureCount': len(combined), 'classField': 'OBJECTID',
        'checksum': checksum, 'version': f'npa-bombing-post2025-{checksum[:12]}',
        'release_version': f"Combined public source snapshots; north data edit {editing.get('dataLastEditDate', 'unrecorded')}",
        'source_url': VIEWER, 'raw_asset_url': NQT_SERVICE + '/query',
        'sourceServices': [SQT_SERVICE, NQT_SERVICE],
        'publisher': 'NPA / QTMAC public ArcGIS map',
        'attribution': 'NPA public ArcGIS viewer · original Quảng Trị and Quảng Bình bombing-record services',
        'license': license_text,
        'originalCRS': 'EPSG:4326 (former Quảng Trị); EPSG:32648 (former Quảng Bình), exported as EPSG:4326',
        'retrieved_at': latest_retrieval, 'retrieval_date': latest_retrieval[:10],
        'observationDateRange': date_range,
        'observation_period': f'{min(dates).year}–{max(dates).year}' if dates else 'Date not recorded',
        'availableYears': sorted({date.year for date in dates}),
        'render': {'type': 'point-index', 'gridUrl': '/api/data/npa-bombing-post2025-grid.geojson',
                   'pointsUrl': f'/api/points/{LAYER_ID}/display', 'color': '#e60000',
                   'gridLabel': 'Bombing records / 1 km cell', 'idField': 'id'},
        'territoryCoverage': coverage,
        'description': 'Historical U.S. bombing records for the former Quảng Trị and Quảng Bình territories, combined from the NPA public map. Select a record to see its date, aircraft, ordnance and target details.',
        'limitations': [
            'These are historical bombing records. They do not establish current explosive contamination, clearance or land safety.',
            'Sources may contain overlapping records. The combined count is a count of source entries rather than unique bombing events or individual bombs.',
            'The sources have separate identifiers and date values. All original attributes and timestamps are preserved.',
            'The sources do not provide positional-accuracy estimates or a verified completeness boundary.',
            'Local source snapshots are shown. Changes to either public service require refreshing its downloaded source.',
        ],
        'processing_steps': [
            'Verified all former Quảng Trị and Quảng Bình source identifiers and downloaded every northern-source result page.',
            'Preserved all original attributes and exported point coordinates without clipping to a territory boundary.',
            'Assigned composite IDs using the source region and original OBJECTID; added source_service to retain record provenance.',
            'Built a combined coordinate index and 1 km count grid whose total equals the combined source-entry count.',
        ],
    }
    provenance = {
        'processingVersion': 'npa-bombing-post2025-v1', 'preparedAt': utc_now(),
        'viewerUrl': VIEWER, 'viewerItemId': APP_ID, 'northServiceUrl': NQT_SERVICE,
        'northServiceItemId': NQT_ITEM_ID, 'northServiceOwner': item.get('owner'),
        'northServiceEditingInfo': editing, 'northServiceMetadataDownload': metadata_download,
        'northServiceItemDownload': item_download,
        'northLicenseInfo': item.get('licenseInfo'), 'northAccessInformation': item.get('accessInformation'),
        'southProvenance': relative(SQT_PROVENANCE), 'southCanonicalSha256': southern_provenance['artifacts'][0]['sha256'],
        'recordCount': len(combined), 'southRecordCount': len(southern), 'northRecordCount': len(northern),
        'stableIdentifier': 'sqt:<original OBJECTID> or nqt:<original OBJECTID>',
        'derivedAttribute': {'source_service': 'Exact source feature-service URL; added only to combined records'},
        'bounds': bounds, 'crs': 'EPSG:4326', 'observationDateRange': date_range,
        'recordsWithDates': len(dates), 'recordsWithoutDates': len(combined) - len(dates),
        'overviewGridCells': len(grid), 'overviewGridCountSum': int(counts.sum()),
        'northDownloads': downloads,
        'artifacts': [{'path': relative(path), 'bytes': path.stat().st_size, 'sha256': sha256(path)}
                      for path in (canonical, index, grid_path)],
        'territoryCoverage': coverage,
        'pre2025TerritoryCoverage': {'status': 'original',
                                    'message': 'Records from the former Quảng Trị service are available. Recording completeness is not established.'},
        'layerOverride': override,
    }
    write_json(OUTPUT_METADATA, provenance, indent=2)
    print(json.dumps({'records': len(combined), 'southRecords': len(southern), 'northRecords': len(northern),
                      'dateRange': date_range, 'bounds': bounds, 'gridCells': len(grid),
                      'metadata': relative(OUTPUT_METADATA)}, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--refresh', action='store_true')
    parser.add_argument('--prepare-only', action='store_true')
    args = parser.parse_args()
    if args.refresh and args.prepare_only:
        parser.error('--refresh and --prepare-only cannot be combined')
    southern, southern_provenance = original_southern_records()
    metadata, item, northern, downloads, metadata_download, item_download = acquire_northern_records(
        refresh=args.refresh, prepare_only=args.prepare_only)
    prepare(southern, southern_provenance, northern, metadata, item, downloads, metadata_download, item_download)


if __name__ == '__main__':
    main()
