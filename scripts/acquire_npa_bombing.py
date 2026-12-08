#!/usr/bin/env python3
"""Acquire the public bombing records linked by NPA's Quang Tri viewer.

Run with .venv/bin/python scripts/acquire_npa_bombing.py. Completed downloads
are reused after checksum validation. Use --refresh for a new service snapshot
or --prepare-only to rebuild local display assets without making requests.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import time

import httpx
import numpy as np
from pyproj import Transformer


ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / 'data/raw/npa-bombing-quang-tri'
PROCESSED = ROOT / 'data/processed'
DERIVED = ROOT / 'data/derived'
LAYER_ID = 'npa-us-bombing-quang-tri'
PORTAL = 'https://npaid.maps.arcgis.com/sharing/rest/content/items/'
APP_ID = '7c53fbb7a9954abf8132dc904c4fad2e'
WEBMAP_ID = '49c4f888e49c46b88ef7440eba0d422d'
SERVICE_ITEM_ID = 'f86a2c529a0d4a54a20728870bee1372'
VIEWER = 'https://npaid.maps.arcgis.com/apps/webappviewer/index.html?id=' + APP_ID
SERVICE = ('https://services1.arcgis.com/9pLtiug18wgR3gBR/arcgis/rest/services/'
           'US_Bombing_Data_QuangTri/FeatureServer/0')
PROCESSING_VERSION = 'npa-bombing-records-v1'


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def relative(path):
    return str(path.relative_to(ROOT))


def sha256(path):
    checksum = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            checksum.update(block)
    return checksum.hexdigest()


def write_json(path, value, *, indent=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False,
                                    separators=None if indent else (',', ':'), indent=indent))
    temporary.replace(path)


def downloaded_json(client, url, path, params, *, refresh=False, prepare_only=False):
    sidecar = path.with_name(path.name + '.download.json')
    if path.exists() and sidecar.exists() and not refresh:
        provenance = json.loads(sidecar.read_text())
        if provenance.get('sha256') == sha256(path) and provenance.get('params') == params:
            return json.loads(path.read_text()), provenance
    if prepare_only:
        raise ValueError(f'Verified local download is unavailable: {relative(path)}')
    for attempt in range(4):
        try:
            response = client.get(url, params=params)
            response.raise_for_status()
            data = response.json()
            if data.get('error'):
                error = data['error']
                raise ValueError(f"ArcGIS query failed ({error.get('code')}): {error.get('message')}")
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_name(path.name + '.tmp')
            temporary.write_bytes(response.content)
            temporary.replace(path)
            provenance = {'url': url, 'params': params, 'responseUrl': str(response.url),
                          'retrievedAt': utc_now(), 'httpStatus': response.status_code,
                          'bytes': path.stat().st_size, 'sha256': sha256(path)}
            write_json(sidecar, provenance, indent=2)
            return data, provenance
        except httpx.HTTPError as exc:
            status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            if attempt == 3 or (status is not None and status not in (408, 429, 500, 502, 503, 504)):
                raise
            time.sleep(2 ** attempt)
    raise RuntimeError('Download attempts exhausted')


def acquire(refresh=False, prepare_only=False):
    RAW.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=60, follow_redirects=True,
                      headers={'User-Agent': 'RENEW-local-research/1.0'}) as client:
        def get(url, name, params=None):
            return downloaded_json(client, url, RAW / name, params or {'f': 'json'},
                                   refresh=refresh, prepare_only=prepare_only)

        metadata, metadata_download = get(SERVICE, 'service-layer.json')
        item, _ = get(PORTAL + SERVICE_ITEM_ID, 'service-item.json')
        app, _ = get(PORTAL + APP_ID, 'app-item.json')
        app_data, _ = get(PORTAL + APP_ID + '/data', 'app-data.json')
        webmap, _ = get(PORTAL + WEBMAP_ID + '/data', 'webmap-data.json')
        if app_data.get('map', {}).get('itemId') != WEBMAP_ID:
            raise ValueError('Viewer now references a different web map; review its sources')
        source_layer = next((layer for layer in webmap.get('operationalLayers', [])
                             if layer.get('url', '').rstrip('/') == SERVICE), None)
        if source_layer is None:
            raise ValueError('Expected bombing service is absent from the viewer')
        if metadata.get('geometryType') != 'esriGeometryPoint':
            raise ValueError('Expected point geometries')
        if metadata.get('objectIdField') != 'OBJECTID':
            raise ValueError('The stable source identifier changed')
        if 'geojson' not in metadata.get('supportedQueryFormats', '').lower():
            raise ValueError('Service does not support GeoJSON queries')
        count_result, _ = get(SERVICE + '/query', 'record-count.json',
                              {'f': 'json', 'where': '1=1', 'returnCountOnly': 'true'})
        id_result, _ = get(SERVICE + '/query', 'record-ids.json',
                           {'f': 'json', 'where': '1=1', 'returnIdsOnly': 'true'})
        count = count_result['count']
        expected_ids = sorted(id_result['objectIds'])
        if count != len(expected_ids) or len(set(expected_ids)) != count:
            raise ValueError('Source count and stable identifiers disagree')
        page_size = min(metadata.get('maxRecordCount', 2000), 2000)
        offsets = list(range(0, count, page_size))
        print(f'Acquiring {count:,} records in {len(offsets)} pages', flush=True)

        def page(offset):
            params = {'f': 'geojson', 'where': '1=1', 'outFields': '*', 'outSR': '4326',
                      'returnGeometry': 'true', 'orderByFields': 'OBJECTID ASC',
                      'resultOffset': offset, 'resultRecordCount': page_size}
            data, download = get(SERVICE + '/query', f'pages/{offset:08d}.geojson', params)
            features = data.get('features', [])
            if data.get('type') != 'FeatureCollection':
                raise ValueError('Service did not return a GeoJSON FeatureCollection')
            if len(features) != min(page_size, count - offset):
                raise ValueError(f'Incomplete result page at offset {offset}')
            return offset, features, download

        pages = {}
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(page, offset) for offset in offsets]
            for future in as_completed(futures):
                offset, features, download = future.result()
                pages[offset] = (features, download)
                if len(pages) % 10 == 0 or len(pages) == len(offsets):
                    print(f'Downloaded {len(pages)}/{len(offsets)} pages', flush=True)
        features = [feature for offset in offsets for feature in pages[offset][0]]
        downloads = [pages[offset][1] for offset in offsets]
        actual_ids = [feature.get('id') for feature in features]
        if actual_ids != expected_ids:
            raise ValueError('Downloaded features do not match the complete ordered service IDs')
        if not prepare_only:
            current = client.get(SERVICE, params={'f': 'json'})
            current.raise_for_status()
            current_data = current.json()
            if current_data.get('error'):
                raise ValueError('Service metadata could not be rechecked')
            if current_data.get('editingInfo') != metadata.get('editingInfo'):
                raise ValueError('Service changed during acquisition; rerun with --refresh')
        return metadata, item, app, features, downloads, metadata_download


def prepare(metadata, item, app, features, downloads, metadata_download):
    coordinates = []
    dates = []
    for feature in features:
        geometry = feature.get('geometry') or {}
        point = geometry.get('coordinates', [])
        if geometry.get('type') != 'Point' or len(point) != 2:
            raise ValueError('Source record lacks a valid point geometry')
        if not all(isinstance(value, (float, int)) and math.isfinite(value) for value in point):
            raise ValueError('Source point contains invalid coordinates')
        if not (-180 <= point[0] <= 180 and -90 <= point[1] <= 90):
            raise ValueError('Source coordinates are outside WGS84 bounds')
        if feature['properties'].get('OBJECTID') != feature['id']:
            raise ValueError('Feature ID differs from source OBJECTID')
        coordinates.append(point)
        observed = feature['properties'].get('DATE_')
        if observed is not None:
            dates.append(datetime.fromtimestamp(observed / 1000, timezone.utc))
    if not features:
        raise ValueError('The public service returned no records')
    coordinates = np.array(coordinates, dtype='float64')
    ids = np.array([feature['id'] for feature in features], dtype='int64')
    canonical = PROCESSED / 'npa-bombing-quang-tri.geojson'
    write_json(canonical, {'type': 'FeatureCollection', 'features': features})
    index = PROCESSED / 'npa-bombing-quang-tri.npz'
    index_temp = index.with_name(index.stem + '.tmp.npz')
    np.savez_compressed(index_temp, id=ids, longitude=coordinates[:, 0],
                        latitude=coordinates[:, 1], value=ids)
    index_temp.replace(index)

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
        grid.append({'type': 'Feature', 'id': f'npa-utm48n-{column}-{row}',
                     'properties': {'count': int(count), 'grid_size_m': 1000,
                                    'method': 'Count of source bombing records in EPSG:32648 aligned 1 km cells'},
                     'geometry': {'type': 'Polygon', 'coordinates': [ring]}})
    if int(counts.sum()) != len(features):
        raise ValueError('Overview counts do not match the complete source records')
    grid_path = DERIVED / 'npa-bombing-grid.geojson'
    write_json(grid_path, {'type': 'FeatureCollection', 'features': grid})
    bounds = [float(coordinates[:, 0].min()), float(coordinates[:, 1].min()),
              float(coordinates[:, 0].max()), float(coordinates[:, 1].max())]
    date_range = [min(dates).date().isoformat(), max(dates).date().isoformat()] if dates else None
    retrieved_at = max(download['retrievedAt'] for download in downloads)
    editing = metadata.get('editingInfo') or {}
    updated = editing.get('dataLastEditDate')
    source_version = ('Source updated ' + datetime.fromtimestamp(updated / 1000, timezone.utc).date().isoformat()
                      if updated else 'Source update date not recorded')
    date_text = f'{min(dates).year}–{max(dates).year}' if dates else 'Date not recorded'
    license_text = item.get('licenseInfo') or 'The public service provides no explicit reuse license.'
    checksum = sha256(canonical)
    attribution = 'NPA public ArcGIS viewer, US Bombing Data in Quang Tri Province'
    if item.get('accessInformation'):
        attribution += ' · ' + item['accessInformation']
    layer = {
        'id': LAYER_ID, 'name': 'U.S. bombing records · NPA', 'cluster': 'History', 'importance': 3,
        'catalogue_access': 'Public', 'catalogue_confidence': 'Documented',
        'suggested_resource_kind': 'dataset_candidate', 'access': 'public', 'acquisition': 'ready',
        'capabilities': {'canRender': True, 'canInspect': True, 'canAnalyze': False},
        'dataNature': 'observed', 'type': 'geojson',
        'description': 'Historical U.S. bombing records shared through the NPA Quảng Trị map. Select a record to see its date, aircraft, ordnance and target details.',
        'publisher': 'NPA public ArcGIS map', 'source_url': VIEWER,
        'raw_asset_url': SERVICE + '/query', 'service_url': SERVICE,
        'sourceItemId': SERVICE_ITEM_ID, 'sourceOwner': item.get('owner'),
        'license': license_text, 'attribution': attribution,
        'observation_period': date_text, 'observationDateRange': date_range,
        'availableYears': sorted({date.year for date in dates}),
        'retrieved_at': retrieved_at, 'retrieval_date': retrieved_at[:10],
        'release_version': source_version,
        'version': f"npa-bombing-{editing.get('dataLastEditDate', 'unrecorded')}-{checksum[:12]}",
        'featureCount': len(features), 'coverage': 'partial', 'bounds': bounds,
        'originalCRS': 'EPSG:4326', 'canonicalPath': relative(canonical),
        'arrayPath': relative(index), 'indexPath': relative(index), 'classField': 'OBJECTID',
        'dateFields': ['DATE_'], 'checksum': checksum,
        'render': {'type': 'point-index', 'gridUrl': '/api/data/npa-bombing-grid.geojson',
                   'pointsUrl': f'/api/points/{LAYER_ID}/display', 'color': '#e60000',
                   'gridLabel': 'Bombing records / 1 km cell', 'idField': 'OBJECTID'},
        'legend': [{'label': 'Recorded bombing location', 'color': '#e60000'}],
        'resolution': 'Mapped source locations. The service does not specify their positional accuracy.',
        'limitations': [
            'These are historical bombing records. They do not establish current explosive contamination, clearance or land safety.',
            'A record is a source entry. It is not a count of individual bombs, confirmed craters or unexploded ordnance.',
            'The service does not provide a positional-accuracy estimate or a verified completeness boundary.',
            'A local snapshot is shown. Changes to the public service require refreshing the downloaded source.',
        ],
        'processing_steps': [
            'Resolved the supplied public viewer to its web map and bombing-record feature service.',
            'Fetched all source OBJECTIDs and every result page in source OBJECTID order.',
            'Validated source count, unique identifiers, point geometries and WGS84 coordinates.',
            'Preserved all original attributes and coordinates without clipping to a province boundary.',
            'Prepared a full-record coordinate index and a 1 km overview whose counts sum to the source record count.',
        ],
        'provenancePath': 'data/manifests/npa-bombing-quang-tri.json',
    }
    provenance = {
        'processingVersion': PROCESSING_VERSION, 'preparedAt': utc_now(),
        'viewerUrl': VIEWER, 'viewerTitle': app.get('title'), 'webMapId': WEBMAP_ID,
        'serviceUrl': SERVICE, 'serviceItemId': SERVICE_ITEM_ID, 'serviceOwner': item.get('owner'),
        'serviceEditingInfo': editing, 'serviceMetadataDownload': metadata_download,
        'licenseInfo': item.get('licenseInfo'), 'accessInformation': item.get('accessInformation'),
        'recordCount': len(features), 'stableIdentifier': 'Original source OBJECTID',
        'bounds': bounds, 'crs': 'EPSG:4326', 'observationDateRange': date_range,
        'recordsWithDates': len(dates), 'recordsWithoutDates': len(features) - len(dates),
        'overviewGridCells': len(grid), 'overviewGridCountSum': int(counts.sum()),
        'downloads': downloads,
        'artifacts': [{'path': relative(path), 'bytes': path.stat().st_size, 'sha256': sha256(path)}
                      for path in (canonical, index, grid_path)],
    }
    write_json(ROOT / 'data/manifests/npa-bombing-quang-tri.json', provenance, indent=2)
    manifest_path = ROOT / 'data/manifest.json'
    manifest = json.loads(manifest_path.read_text())
    for collection in ('layers', 'sources'):
        rows = manifest.setdefault(collection, [])
        if isinstance(rows, dict):
            rows[LAYER_ID] = layer
        else:
            existing = [row for row in rows if row['id'] != LAYER_ID]
            manifest[collection] = [layer, *existing] if collection == 'layers' else [*existing, layer]
    manifest['generatedAt'] = utc_now()
    write_json(manifest_path, manifest, indent=2)
    print(json.dumps({'layerId': LAYER_ID, 'recordCount': len(features),
                      'dateRange': date_range, 'bounds': bounds,
                      'gridCells': len(grid), 'gridTotal': int(counts.sum()),
                      'canonicalSha256': checksum, 'license': license_text}, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--refresh', action='store_true', help='Retrieve a new complete service snapshot')
    parser.add_argument('--prepare-only', action='store_true', help='Use verified downloaded JSON only')
    args = parser.parse_args()
    if args.refresh and args.prepare_only:
        parser.error('--refresh and --prepare-only cannot be combined')
    prepare(*acquire(refresh=args.refresh, prepare_only=args.prepare_only))


if __name__ == '__main__':
    main()
