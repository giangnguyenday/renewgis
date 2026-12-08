#!/usr/bin/env python3
"""Clip the WorldCover display to the derived pre-2025 Quảng Trị boundary.

The default province outline is the exact unsmoothed union of ten 2020 government/
OCHA districts matched to official NSO province membership. Canonical analysis
files remain unchanged. Historical study and 2008 province masks remain explicit
optional modes. --acquire downloads the pinned source for the chosen province.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import unicodedata
from urllib.parse import urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / 'data/raw'
PROCESSED = ROOT / 'data/processed'
DERIVED = ROOT / 'data/derived'
META = RAW / 'metadata'
API_URL = 'https://www.geoboundaries.org/api/current/gbOpen/VNM/ADM1/'
EXPECTED_BOUNDARY_ID = 'VNM-ADM1-63759600'
EXPECTED_BOUNDARY_YEAR = '2008'
API_FILE = META / 'geoboundaries-VNM-ADM1.json'
BOUNDARY_FILE = RAW / 'geoboundaries/geoBoundaries-VNM-ADM1.geojson'
STATE_FILE = ROOT / 'data/manifests/province-display-clip.json'
ALLOWED_HOSTS = {'www.geoboundaries.org', 'geoboundaries.org', 'github.com', 'raw.githubusercontent.com', 'media.githubusercontent.com'}


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as file:
        for block in iter(lambda: file.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def dump(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(path)


def download(url, path, max_bytes):
    if urlparse(url).hostname not in ALLOWED_HOSTS:
        raise ValueError('Boundary source host is not allowlisted')
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.part')
    with urlopen(Request(url, headers={'User-Agent': 'RENEW-local-research/1.0'}), timeout=30) as response:
        if urlparse(response.url).hostname not in ALLOWED_HOSTS:
            raise ValueError('Boundary redirect host is not allowlisted')
        length = response.headers.get('Content-Length')
        if length and int(length) > max_bytes:
            raise ValueError('Boundary response exceeds size limit')
        payload = response.read(max_bytes + 1)
        if len(payload) > max_bytes or payload.lstrip().lower().startswith((b'<!doctype html', b'<html')):
            raise ValueError('Boundary response is too large or HTML rather than data')
        json.loads(payload)  # Require real JSON, not merely HTTP success.
        temporary.write_bytes(payload)
        temporary.replace(path)
        info = {'url': url, 'resolvedUrl': response.url, 'retrievedAt': datetime.now(timezone.utc).isoformat(), 'bytes': len(payload), 'sha256': sha(path), 'httpStatus': response.status}
    dump(path.with_name(path.name + '.download.json'), info)
    return info


def acquire():
    candidate_file = META / 'geoboundaries-VNM-ADM1-current-discovery.json'
    try:
        download(API_URL, candidate_file, 1_000_000)
        candidate = json.loads(candidate_file.read_text())
        if candidate.get('boundaryID') != EXPECTED_BOUNDARY_ID or str(candidate.get('boundaryYearRepresented')) != EXPECTED_BOUNDARY_YEAR:
            raise ValueError('Current provider metadata differs from the pinned historical boundary; the saved historical reference is retained')
        candidate_file.replace(API_FILE)
        receipt = candidate_file.with_name(candidate_file.name + '.download.json')
        receipt.replace(API_FILE.with_name(API_FILE.name + '.download.json'))
    except Exception as error:
        if not API_FILE.exists():
            raise
        print(f'Provider API refresh unavailable; using saved, explicitly dated provider metadata: {error}')
        dump(META / 'geoboundaries-api-refresh-attempt.json', {'url': API_URL, 'attemptedAt': datetime.now(timezone.utc).isoformat(), 'result': str(error), 'usedSavedMetadata': True})
    metadata = json.loads(API_FILE.read_text())
    if metadata.get('boundaryISO') != 'VNM' or metadata.get('boundaryType') != 'ADM1' or metadata.get('boundaryID') != EXPECTED_BOUNDARY_ID or str(metadata.get('boundaryYearRepresented')) != EXPECTED_BOUNDARY_YEAR:
        raise ValueError('Provider metadata is not the pinned historical Vietnam ADM1 collection')
    download(metadata['gjDownloadURL'], BOUNDARY_FILE, 20_000_000)


def normalize(value):
    return ''.join(letter for letter in unicodedata.normalize('NFKD', value) if not unicodedata.combining(letter)).lower().strip()


def selected_boundary():
    from shapely.geometry import shape, mapping
    metadata = json.loads(API_FILE.read_text())
    if metadata.get('boundaryID') != EXPECTED_BOUNDARY_ID or str(metadata.get('boundaryYearRepresented')) != EXPECTED_BOUNDARY_YEAR:
        raise ValueError('Display mask requires the recorded historical boundary vintage')
    original = json.loads(BOUNDARY_FILE.read_text())
    if original.get('type') != 'FeatureCollection' or len(original.get('features', [])) != int(metadata['admUnitCount']):
        raise ValueError('Boundary collection feature count does not match provider metadata')
    if original.get('crs', {}).get('properties', {}).get('name', 'urn:ogc:def:crs:OGC:1.3:CRS84') not in ('urn:ogc:def:crs:OGC:1.3:CRS84', 'urn:ogc:def:crs:EPSG::4326', 'EPSG:4326'):
        raise ValueError('Unrecognized boundary coordinate system')
    candidates = [feature for feature in original['features'] if normalize(feature['properties'].get('shapeName', '')) in ('quang tri', 'quang tri province')]
    if len(candidates) != 1:
        raise ValueError('A single Quảng Trị province feature was not found')
    feature = candidates[0]
    geometry = shape(feature['geometry'])
    if not geometry.is_valid or geometry.is_empty or geometry.geom_type not in ('Polygon', 'MultiPolygon'):
        raise ValueError('Provider province boundary is not a valid polygon')
    # Broad geographic validation is an error check, not a replacement geometry.
    west, south, east, north = geometry.bounds
    if not (105 < west < east < 109 and 15 < south < north < 19):
        raise ValueError('Provider Quảng Trị feature is outside the expected Vietnam region')
    year = str(metadata['boundaryYearRepresented'])
    properties = {**feature['properties'], 'name': 'Quảng Trị province boundary', 'boundaryYear': year, 'boundarySource': metadata['boundarySource'], 'publisher': 'geoBoundaries', 'license': metadata['boundaryLicense'], 'boundaryID': metadata['boundaryID'], 'isStudyCoverage': False, 'purpose': 'Dated province outline used for display clipping; not current administrative certification or historical imagery coverage.'}
    collection = {'type': 'FeatureCollection', 'features': [{'type': 'Feature', 'id': feature['properties']['shapeID'], 'properties': properties, 'geometry': mapping(geometry)}]}
    dump(PROCESSED / 'quang-tri-boundary.geojson', collection)
    dump(DERIVED / 'quang-tri-boundary.geojson', collection)
    return geometry, metadata, collection


def prepare_province_display(classes):
    """Return display metadata; never rewrite the canonical WorldCover raster."""
    import numpy as np
    import rasterio
    from rasterio.features import geometry_mask
    from rasterio.transform import from_bounds
    from rasterio.warp import reproject, Resampling
    from shapely.geometry import mapping
    from shapely.ops import transform
    from pyproj import Transformer
    from PIL import Image

    geometry, boundary_metadata, collection = selected_boundary()
    source = RAW / 'ESA_WorldCover_10m_2021_v200_N15E105_Map.tif'
    if not source.exists():
        raise ValueError('Verified original WorldCover tile is not available')
    native_hash = sha(source)
    boundary_hash = sha(BOUNDARY_FILE)
    geometry_hash = sha(PROCESSED / 'quang-tri-boundary.geojson')
    display_file = DERIVED / 'worldcover-quang-tri.png'
    if STATE_FILE.exists() and display_file.exists():
        cached = json.loads(STATE_FILE.read_text())
        if cached.get('rawSHA256') == native_hash and cached.get('boundaryCollectionSHA256') == boundary_hash and cached.get('geometrySHA256') == geometry_hash and cached.get('displaySHA256') == sha(display_file) and cached.get('processingVersion') == 'province-display-clip-v1':
            receipt_file = BOUNDARY_FILE.with_name(BOUNDARY_FILE.name + '.download.json')
            if receipt_file.exists():
                receipt = json.loads(receipt_file.read_text())
                if receipt.get('sha256') == boundary_hash and cached['provinceBoundary'].get('retrievedAt') != receipt.get('retrievedAt'):
                    cached['provinceBoundary']['retrievedAt'] = receipt.get('retrievedAt')
                    dump(STATE_FILE, cached)
            return cached

    project = Transformer.from_crs(4326, 3857, always_xy=True)
    unproject = Transformer.from_crs(3857, 4326, always_xy=True)
    projected = transform(project.transform, geometry)
    west, south, east, north = projected.bounds
    max_dimension = 2000
    scale = max_dimension / max(east - west, north - south)
    width = max(1, round((east - west) * scale))
    height = max(1, round((north - south) * scale))
    display_transform = from_bounds(west, south, east, north, width, height)
    labels = np.zeros((height, width), dtype='uint8')
    with rasterio.open(source) as raster:
        if raster.crs.to_epsg() != 4326 or raster.count != 1 or raster.dtypes != ('uint8',):
            raise ValueError('Unexpected original WorldCover coordinate system or data schema')
        gw, gs, ge, gn = geometry.bounds
        if not (raster.bounds.left <= gw < ge <= raster.bounds.right and raster.bounds.bottom <= gs < gn <= raster.bounds.top):
            raise ValueError('Original WorldCover tile does not cover the whole provider province boundary')
        reproject(source=rasterio.band(raster, 1), destination=labels, src_transform=raster.transform, src_crs=raster.crs, src_nodata=0, dst_transform=display_transform, dst_crs='EPSG:3857', dst_nodata=0, resampling=Resampling.nearest)
    within = geometry_mask([mapping(projected)], out_shape=labels.shape, transform=display_transform, invert=True, all_touched=False)
    known_classes = {item['value'] for item in classes}
    if not set(np.unique(labels)).issubset({0, *known_classes}):
        raise ValueError('Display has undocumented WorldCover class values')
    rgba = np.zeros((height, width, 4), dtype='uint8')
    for item in classes:
        selected = within & (labels == item['value'])
        rgba[selected] = [int(item['color'][index:index + 2], 16) for index in (1, 3, 5)] + [255]
    if not np.any(rgba[:, :, 3] == 255) or not np.any(rgba[:, :, 3] == 0):
        raise ValueError('Province display mask did not produce both data and transparent pixels')
    temporary = display_file.with_name('worldcover-quang-tri.tmp.png')
    Image.fromarray(rgba).save(temporary, format='PNG')
    temporary.replace(display_file)
    lower_left = unproject.transform(west, south)
    upper_right = unproject.transform(east, north)
    bounds = [lower_left[0], lower_left[1], upper_right[0], upper_right[1]]
    coordinates = [[bounds[0], bounds[3]], [bounds[2], bounds[3]], [bounds[2], bounds[1]], [bounds[0], bounds[1]]]
    downloaded = json.loads(BOUNDARY_FILE.with_name(BOUNDARY_FILE.name + '.download.json').read_text()) if BOUNDARY_FILE.with_name(BOUNDARY_FILE.name + '.download.json').exists() else {}
    province = {'name': 'Quảng Trị province', 'boundaryYear': str(boundary_metadata['boundaryYearRepresented']), 'boundaryId': boundary_metadata['boundaryID'], 'shapeId': collection['features'][0]['id'], 'publisher': 'geoBoundaries', 'source': boundary_metadata['boundarySource'], 'sourceUrl': API_URL, 'rawAssetUrl': boundary_metadata['gjDownloadURL'], 'license': boundary_metadata['boundaryLicense'], 'attribution': f"geoBoundaries {boundary_metadata['boundaryID']}, boundary vintage {boundary_metadata['boundaryYearRepresented']}, {boundary_metadata['boundaryLicense']}", 'geojsonUrl': '/api/data/quang-tri-boundary.geojson', 'canonicalPath': 'data/processed/quang-tri-boundary.geojson', 'bounds': list(geometry.bounds), 'geometrySHA256': geometry_hash, 'rawSHA256': boundary_hash, 'retrievedAt': downloaded.get('retrievedAt'), 'buildDate': boundary_metadata.get('buildDate'), 'isStudyCoverage': False, 'limitations': ['Generalized historical province outline, vintage 2008; not a certification of current province boundaries.', 'A province outline is not the valid-imagery footprint or an operational safety boundary.']}
    result = {'processingVersion': 'province-display-clip-v1', 'preparedAt': datetime.now(timezone.utc).isoformat(), 'rawSource': str(source.relative_to(ROOT)), 'rawSHA256': native_hash, 'boundaryCollectionSHA256': boundary_hash, 'geometrySHA256': geometry_hash, 'displaySHA256': sha(display_file), 'displayBounds': bounds, 'imageCoordinates': coordinates, 'displayCRS': 'EPSG:3857', 'displayTransform': list(display_transform)[:6], 'displayShape': [height, width], 'displayResampling': 'nearest', 'maskPolicy': {'geometry': 'data/processed/quang-tri-boundary.geojson', 'allTouched': False, 'pixelRule': 'Pixel centre inside province and documented nonzero WorldCover class', 'outsideProvinceAlpha': 0, 'nodataAlpha': 0, 'sourceNodata': 0}, 'displayUrl': '/api/data/worldcover-quang-tri.png', 'displayClip': {'status': 'ready', 'type': 'province-boundary', 'boundaryId': province['boundaryId'], 'boundaryYear': province['boundaryYear'], 'boundaryUrl': province['geojsonUrl'], 'boundaryPath': province['canonicalPath'], 'attribution': province['attribution'], 'geometrySHA256': geometry_hash, 'rawSourceSHA256': native_hash, 'displaySHA256': sha(display_file), 'displayCRS': 'EPSG:3857', 'resampling': 'nearest', 'description': 'Map display clipped to the historical Quảng Trị province outline (2008). Calculations still use the original study raster and verified imagery coverage.'}, 'provinceBoundary': province, 'inspectionRasterPath': str(source.relative_to(ROOT)), 'validInsideProvincePixels': int(np.count_nonzero(rgba[:, :, 3])), 'outsideProvincePixels': int(np.count_nonzero(~within)), 'nodataInsideProvincePixels': int(np.count_nonzero(within & (labels == 0))), 'visibleClassValues': [int(value) for value in np.unique(labels[rgba[:, :, 3] > 0])]}
    dump(STATE_FILE, result)
    return result


def prepare_study_display(classes):
    """Mask with the exact geometry used by the dashed map line, not a province."""
    import numpy as np
    import rasterio
    from rasterio.features import geometry_mask
    from rasterio.transform import from_bounds
    from rasterio.warp import reproject, Resampling
    from shapely.geometry import shape, mapping
    from shapely.ops import transform
    from pyproj import Transformer
    from PIL import Image

    boundary_path = DERIVED / 'coverage.geojson'
    canonical_boundary = PROCESSED / 'coverage.geojson'
    collection = json.loads(boundary_path.read_text())
    if collection.get('type') != 'FeatureCollection' or len(collection.get('features', [])) != 1:
        raise ValueError('The dashed study boundary must identify one verified display geometry')
    feature = collection['features'][0]
    geometry = shape(feature['geometry'])
    if not geometry.is_valid or geometry.is_empty or geometry.geom_type not in ('Polygon', 'MultiPolygon'):
        raise ValueError('The dashed study boundary is not a valid polygon')
    if feature.get('properties', {}).get('isProvinceBoundary') is not False:
        raise ValueError('The study display geometry must be explicitly distinguished from a province boundary')
    source = RAW / 'ESA_WorldCover_10m_2021_v200_N15E105_Map.tif'
    native_hash = sha(source)
    geometry_hash = sha(boundary_path)
    canonical_hash = sha(canonical_boundary)
    display_file = DERIVED / 'worldcover-study-area.png'
    state_file = ROOT / 'data/manifests/study-display-clip.json'
    if state_file.exists() and display_file.exists():
        cached = json.loads(state_file.read_text())
        if cached.get('rawSHA256') == native_hash and cached.get('geometrySHA256') == geometry_hash and cached.get('canonicalBoundarySHA256') == canonical_hash and cached.get('displaySHA256') == sha(display_file) and cached.get('processingVersion') == 'study-display-clip-v1':
            return cached
    project = Transformer.from_crs(4326, 3857, always_xy=True)
    unproject = Transformer.from_crs(3857, 4326, always_xy=True)
    projected = transform(project.transform, geometry)
    west, south, east, north = projected.bounds
    scale = 2000 / max(east - west, north - south)
    width = max(1, round((east - west) * scale))
    height = max(1, round((north - south) * scale))
    display_transform = from_bounds(west, south, east, north, width, height)
    labels = np.zeros((height, width), dtype='uint8')
    with rasterio.open(source) as raster:
        if raster.crs.to_epsg() != 4326 or raster.count != 1 or raster.dtypes != ('uint8',):
            raise ValueError('Unexpected original WorldCover coordinate system or schema')
        gw, gs, ge, gn = geometry.bounds
        if not (raster.bounds.left <= gw < ge <= raster.bounds.right and raster.bounds.bottom <= gs < gn <= raster.bounds.top):
            raise ValueError('Original WorldCover does not cover the whole historical study outline')
        reproject(source=rasterio.band(raster, 1), destination=labels, src_transform=raster.transform, src_crs=raster.crs, src_nodata=0, dst_transform=display_transform, dst_crs='EPSG:3857', dst_nodata=0, resampling=Resampling.nearest)
    within = geometry_mask([mapping(projected)], out_shape=labels.shape, transform=display_transform, invert=True, all_touched=False)
    known_classes = {item['value'] for item in classes}
    if not set(np.unique(labels)).issubset({0, *known_classes}):
        raise ValueError('Display has undocumented WorldCover classes')
    rgba = np.zeros((height, width, 4), dtype='uint8')
    for item in classes:
        selected = within & (labels == item['value'])
        rgba[selected] = [int(item['color'][index:index + 2], 16) for index in (1, 3, 5)] + [255]
    if not np.any(rgba[:, :, 3] == 255) or not np.any(rgba[:, :, 3] == 0):
        raise ValueError('Study display mask did not produce both data and transparent pixels')
    temporary = display_file.with_name('worldcover-study-area.tmp.png')
    Image.fromarray(rgba).save(temporary, format='PNG')
    temporary.replace(display_file)
    lower_left = unproject.transform(west, south)
    upper_right = unproject.transform(east, north)
    bounds = [lower_left[0], lower_left[1], upper_right[0], upper_right[1]]
    coordinates = [[bounds[0], bounds[3]], [bounds[2], bounds[3]], [bounds[2], bounds[1]], [bounds[0], bounds[1]]]
    description = 'Land-cover display clipped to the same dashed historical-imagery study outline. This outline shows image coverage, not a province border.'
    result = {
        'processingVersion': 'study-display-clip-v1',
        'preparedAt': datetime.now(timezone.utc).isoformat(),
        'rawSource': str(source.relative_to(ROOT)), 'rawSHA256': native_hash,
        'geometrySHA256': geometry_hash, 'canonicalBoundarySHA256': canonical_hash,
        'displaySHA256': sha(display_file), 'displayBounds': bounds,
        'imageCoordinates': coordinates, 'displayCRS': 'EPSG:3857',
        'displayTransform': list(display_transform)[:6], 'displayShape': [height, width],
        'displayResampling': 'nearest', 'displayUrl': '/api/data/worldcover-study-area.png',
        'maskPolicy': {'geometry': 'data/derived/coverage.geojson', 'canonicalGeometry': 'data/processed/coverage.geojson', 'displayGeometrySimplificationM': 30, 'allTouched': False, 'pixelRule': 'Pixel centre inside the exact dashed display footprint and a documented nonzero WorldCover class', 'outsideStudyAlpha': 0, 'nodataAlpha': 0, 'sourceNodata': 0},
        'displayClip': {'status': 'ready', 'type': 'study-boundary', 'boundaryName': 'Historical imagery study area', 'boundaryId': feature.get('id'), 'boundaryUrl': '/api/data/coverage.geojson', 'boundaryPath': 'data/derived/coverage.geojson', 'canonicalBoundaryPath': 'data/processed/coverage.geojson', 'geometrySHA256': geometry_hash, 'canonicalBoundarySHA256': canonical_hash, 'attribution': 'Published KH-9 imagery footprint, Barthelme et al. (2024), Zenodo 10629987, CC BY 4.0', 'rawSourceSHA256': native_hash, 'displaySHA256': sha(display_file), 'displayCRS': 'EPSG:3857', 'resampling': 'nearest', 'description': description},
        'inspectionRasterPath': str(source.relative_to(ROOT)),
        'validInsideStudyPixels': int(np.count_nonzero(rgba[:, :, 3])),
        'outsideStudyPixels': int(np.count_nonzero(~within)),
        'nodataInsideStudyPixels': int(np.count_nonzero(within & (labels == 0))),
        'visibleClassValues': [int(value) for value in np.unique(labels[rgba[:, :, 3] > 0])],
    }
    dump(state_file, result)
    return result


def apply_study_to_manifest(metadata):
    manifest_file = ROOT / 'data/manifest.json'
    manifest = json.loads(manifest_file.read_text())
    layer = next(item for item in manifest['layers'] if item['id'] == 'esa-worldcover')
    layer.update({'imageUrl': metadata['displayUrl'], 'imageCoordinates': metadata['imageCoordinates'], 'rasterCoordinates': metadata['imageCoordinates'], 'bounds': metadata['displayBounds'], 'displayBounds': metadata['displayBounds'], 'render': {'type': 'image', 'url': metadata['displayUrl'], 'coordinates': metadata['imageCoordinates']}, 'displayClip': metadata['displayClip'], 'inspectionRasterPath': metadata['inspectionRasterPath'], 'displayMetadata': {key: metadata[key] for key in ('displayCRS', 'displayTransform', 'displayShape', 'displayResampling', 'displaySHA256', 'maskPolicy')}, 'display_boundary_url': metadata['displayClip']['boundaryUrl']})
    layer['limitations'] = [note for note in layer.get('limitations', []) if 'dated Quảng Trị province outline' not in note and 'Map display follows the dashed' not in note]
    layer['limitations'].append('Map display follows the dashed historical-imagery study outline. This is image coverage, not a province boundary; calculations keep the original full-resolution study geometry.')
    layer['processing_steps'] = [step for step in layer.get('processing_steps', []) if 'geoBoundaries 2008 Quảng Trị polygon transparent' not in step and 'exact dashed study display geometry' not in step]
    layer['processing_steps'].append('Reprojected original WorldCover labels to EPSG:3857 using nearest-neighbor resampling and masked with the exact dashed study display geometry (30 m topology-preserving footprint simplification). Canonical analytical files unchanged.')
    layer['attribution'] = '© ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover consortium; display outline: published KH-9 imagery footprint, Barthelme et al. (2024), Zenodo 10629987, CC BY 4.0'
    previous = manifest.pop('provinceBoundary', None)
    if not previous and STATE_FILE.exists():
        previous = json.loads(STATE_FILE.read_text()).get('provinceBoundary')
    if previous:
        manifest.setdefault('archivedDisplayReferences', {})['provinceBoundary'] = {**previous, 'active': False, 'reason': 'Display unified to the existing dashed historical study boundary at user request.'}
    for source in manifest.get('sources', []):
        if source.get('id') == 'geoboundaries-vietnam':
            # Rebuilding the two analytical products must not relabel an already
            # acquired, archived boundary as an unattempted source.
            if previous:
                source.update({**previous, 'id': 'geoboundaries-vietnam', 'name': 'geoBoundaries — Vietnam', 'cluster': 'Boundaries', 'importance': 1, 'acquisition': 'ready', 'capabilities': {'canRender': False, 'canInspect': False, 'canAnalyze': False}, 'dataNature': 'derived', 'observation_period': 'Boundary vintage 2008', 'source_url': API_URL, 'raw_asset_url': previous['rawAssetUrl'], 'license': previous['license'], 'release_version': previous['boundaryId'], 'checksum': previous['rawSHA256'], 'retrieved_at': previous.get('retrievedAt'), 'retrieval_date': previous['retrievedAt'][:10] if previous.get('retrievedAt') else None})
                source.pop('manual_setup', None)
            source['usedAsDisplayBoundary'] = False
            source['boundaryReferenceReady'] = True
            source['activeDisplayReference'] = False
            source['description'] = 'Acquired historical Quảng Trị province outline (2008), retained as a source reference. It is not displayed or used to crop the active map.'
            source['access_result'] = 'Original province reference acquired and validated earlier. Active map clipping now uses the published historical-imagery study footprint.'
    manifest['generatedAt'] = datetime.now(timezone.utc).isoformat()
    dump(manifest_file, manifest)
    return {'id': 'zenodo-crater-predictions', 'description': metadata['displayClip']['description']}


def update_study_reports(metadata):
    report_file = ROOT / 'DATA_ACCESS_REPORT.json'
    report = json.loads(report_file.read_text())
    previous = report.pop('provinceDisplayClip', None)
    if previous:
        report.setdefault('archivedDisplayClips', {})['province'] = {**previous, 'active': False}
    if STATE_FILE.exists():
        archived = json.loads(STATE_FILE.read_text())
        report.setdefault('archivedDisplayClips', {}).setdefault('province', {**archived, 'active': False})
        province = archived.get('provinceBoundary')
        if province and not any(item.get('sourceId') == 'geoboundaries-vietnam' for item in report.get('attempts', [])):
            report.setdefault('attempts', []).append({'sourceId': 'geoboundaries-vietnam', 'source': API_URL, 'attemptedAt': province.get('retrievedAt'), 'status': 'ready_reference_boundary', 'route': province['rawAssetUrl'], 'sha256': province['rawSHA256'], 'boundaryYear': province['boundaryYear'], 'purpose': 'Previously acquired province reference retained as inactive metadata; not an active map outline.'})
        if province:
            report['unattemptedSourceCount'] = 32
    report['studyDisplayClip'] = metadata
    report['activeDisplayClip'] = {'type': 'study-boundary', 'manifest': 'data/manifests/study-display-clip.json', 'geometry': metadata['displayClip']['boundaryPath']}
    report['generatedAt'] = datetime.now(timezone.utc).isoformat()
    dump(report_file, report)
    dump(ROOT / 'data/manifests/acquisition.json', report)
    text_file = ROOT / 'DATA_ACCESS_REPORT.md'
    text = text_file.read_text()
    marker = '\n## Active display boundary\n'
    if marker in text:
        text = text[:text.index(marker)]
    text = text.replace('## Province display boundary', '## Acquired province reference (inactive)')
    text = text.replace('The WorldCover display uses original full-tile values, nearest-neighbor reprojection to Web Mercator (EPSG:3857), and a pixel-centre mask of the provider polygon.', 'The archived province-cropped display used original full-tile values, nearest-neighbor reprojection to Web Mercator (EPSG:3857), and a pixel-centre mask of the provider polygon.')
    text += marker + '\nThe active WorldCover display is clipped to the **same dashed historical-imagery study footprint** shown on the map: `data/derived/coverage.geojson`. This is the existing 30 m topology-preserving display simplification of the full published imagery footprint, not a province boundary. Pixels outside it are transparent. The old province geometry and display are retained only as acquired reference artifacts and are no longer active map outlines.\n\n'
    text += f"Display SHA-256: `{metadata['displaySHA256']}`. Mask geometry SHA-256: `{metadata['geometrySHA256']}`. Full-resolution canonical study geometry SHA-256: `{metadata['canonicalBoundarySHA256']}`. Processing details: `data/manifests/study-display-clip.json`.\n\n"
    text += 'Original WorldCover pixels are sampled with nearest-neighbor reprojection to EPSG:3857. Canonical analysis raster, crater data and full study footprint are unchanged. No new network retrieval was made for this display change.\n'
    temporary = text_file.with_name(text_file.name + '.tmp')
    temporary.write_text(text)
    temporary.replace(text_file)


def apply_to_manifest(metadata):
    if metadata.get('processingVersion') == 'pre2025-province-display-v1':
        from prepare_pre2025_boundary import apply_pre2025_manifest
        return apply_pre2025_manifest(metadata)
    if metadata.get('displayClip', {}).get('type') == 'study-boundary':
        return apply_study_to_manifest(metadata)
    manifest_file = ROOT / 'data/manifest.json'
    manifest = json.loads(manifest_file.read_text())
    layer = next(item for item in manifest['layers'] if item['id'] == 'esa-worldcover')
    layer['imageUrl'] = metadata['displayUrl']
    layer['imageCoordinates'] = metadata['imageCoordinates']
    layer['rasterCoordinates'] = metadata['imageCoordinates']
    layer['bounds'] = metadata['displayBounds']
    layer['displayBounds'] = metadata['displayBounds']
    layer['render'] = {'type': 'image', 'url': metadata['displayUrl'], 'coordinates': metadata['imageCoordinates']}
    layer['displayClip'] = metadata['displayClip']
    layer['inspectionRasterPath'] = metadata['inspectionRasterPath']
    layer['displayMetadata'] = {key: metadata[key] for key in ('displayCRS', 'displayTransform', 'displayShape', 'displayResampling', 'displaySHA256', 'maskPolicy')}
    layer['display_boundary_url'] = metadata['displayClip']['boundaryUrl']
    note = 'Map display is cropped to the dated Quảng Trị province outline (2008). The analytical raster retains its original study-area extent.'
    if note not in layer['limitations']:
        layer['limitations'].append(note)
    step = 'Reprojected display labels to EPSG:3857 with nearest-neighbor resampling; made all pixels outside the geoBoundaries 2008 Quảng Trị polygon transparent. Canonical analytical raster unchanged.'
    if step not in layer['processing_steps']:
        layer['processing_steps'].append(step)
    layer['attribution'] = '© ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover consortium; province clipping outline: geoBoundaries, Public Domain, vintage 2008'
    manifest['provinceBoundary'] = metadata['provinceBoundary']
    source = {**metadata['provinceBoundary'], 'id': 'geoboundaries-vietnam', 'name': 'geoBoundaries — Vietnam', 'cluster': 'Boundaries', 'importance': 1, 'acquisition': 'ready', 'capabilities': {'canRender': False, 'canInspect': False, 'canAnalyze': False}, 'dataNature': 'derived', 'observation_period': 'Boundary vintage 2008', 'source_url': API_URL, 'raw_asset_url': metadata['provinceBoundary']['rawAssetUrl'], 'license': metadata['provinceBoundary']['license'], 'release_version': metadata['provinceBoundary']['boundaryId'], 'checksum': metadata['provinceBoundary']['rawSHA256'], 'retrieved_at': metadata['provinceBoundary']['retrievedAt'], 'retrieval_date': metadata['provinceBoundary']['retrievedAt'][:10] if metadata['provinceBoundary']['retrievedAt'] else None, 'description': 'Historical Quảng Trị province outline (2008), used to crop the WorldCover display. This reference boundary does not replace the published historical-imagery study area.', 'access_result': 'Provider metadata and original Vietnam ADM1 GeoJSON downloaded and validated; the single Quảng Trị feature is used as a display mask and reference outline.', 'boundaryReferenceReady': True, 'usedAsDisplayBoundary': True, 'processing_steps': ['Read provider boundary vintage, license and pinned original GeoJSON URL.', 'Checked collection feature count and selected the single Quảng Trị feature by exact normalized shape name.', 'Validated polygon geometry and preserved original province properties.', 'Used the unchanged provider polygon as a display mask; no analytical study geometry was replaced.']}
    manifest['sources'] = [item for item in manifest.get('sources', []) if item['id'] != source['id']] + [source]
    manifest['generatedAt'] = datetime.now(timezone.utc).isoformat()
    dump(manifest_file, manifest)
    return source


def update_reports(metadata, source):
    if metadata.get('processingVersion') == 'pre2025-province-display-v1':
        from prepare_pre2025_boundary import update_pre2025_reports
        return update_pre2025_reports(metadata, source)
    if metadata.get('displayClip', {}).get('type') == 'study-boundary':
        return update_study_reports(metadata)
    report_file = ROOT / 'DATA_ACCESS_REPORT.json'
    report = json.loads(report_file.read_text())
    report['generatedAt'] = datetime.now(timezone.utc).isoformat()
    report['attempts'] = [item for item in report.get('attempts', []) if item['sourceId'] != 'geoboundaries-vietnam']
    report['attempts'].append({'sourceId': 'geoboundaries-vietnam', 'source': API_URL, 'attemptedAt': source['retrieved_at'], 'status': 'ready_reference_boundary', 'route': source['raw_asset_url'], 'sha256': source['checksum'], 'boundaryYear': source['provinceBoundary']['boundaryYear'] if 'provinceBoundary' in source else metadata['provinceBoundary']['boundaryYear'], 'reason': None, 'purpose': 'Historical province display clipping and outline only; not an analytical or current safety boundary.'})
    report['provinceDisplayClip'] = metadata
    report['unattemptedSourceCount'] = 32
    dump(report_file, report)
    dump(ROOT / 'data/manifests/acquisition.json', report)
    text_file = ROOT / 'DATA_ACCESS_REPORT.md'
    text = text_file.read_text()
    marker = '\n## Province display boundary\n'
    if marker in text:
        text = text[:text.index(marker)]
    text = text.replace('33 catalogue entries have not been acquired or inspected in this initial slice, in addition to two metadata/reference-only inspections and two acquired analytical datasets.', 'The initial slice had 33 unattempted catalogue entries. The geoBoundaries reference has since been acquired; 32 remain unattempted, in addition to the two earlier reference inspections and two analytical datasets.')
    text += marker + '\nThe original geoBoundaries Vietnam ADM1 collection was downloaded from its provider-linked, revision-pinned GeoJSON URL. The single Quảng Trị feature was selected by its source name, and its polygon geometry, feature count and bounds were validated.\n\n'
    text += f"- Provider API: {API_URL}\n- Original asset: {source['raw_asset_url']}\n- Boundary represented: **2008**; provider build: {metadata['provinceBoundary']['buildDate']}.\n- License recorded by provider: **{source['license']}**; source: {metadata['provinceBoundary']['source']}.\n- Original collection SHA-256: `{source['checksum']}`.\n- Retrieval completed: {source['retrieved_at']}.\n- Selected geometry SHA-256: `{metadata['geometrySHA256']}`.\n- Display PNG SHA-256: `{metadata['displaySHA256']}`.\n\n"
    text += 'The WorldCover display uses original full-tile values, nearest-neighbor reprojection to Web Mercator (EPSG:3857), and a pixel-centre mask of the provider polygon. Pixels outside the province and nodata are transparent. The 2008 outline is a generalized historical reference, not a certification of current or legal province boundaries. The canonical study raster, canonical crater data and valid historical-imagery footprint are unchanged. The complete display mask parameters are in `data/manifests/province-display-clip.json`.\n\n'
    text += 'The additional boundary source has now been acquired as a reference. **32** other catalogue entries remain unattempted, in addition to two earlier metadata/reference inspections and the two analytical datasets. The boundary is not enabled as an analytical layer.\n'
    temporary = text_file.with_name(text_file.name + '.tmp')
    temporary.write_text(text)
    temporary.replace(text_file)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--boundary', choices=['province', 'study', 'province-2008'], default='province', help='Use the derived 2020 pre-2025 province (default), historical study area, or archived 2008 outline')
    parser.add_argument('--acquire', action='store_true', help='Fetch the pinned original province source and retrieval metadata')
    args = parser.parse_args()
    if args.acquire:
        if args.boundary == 'study':
            parser.error('--acquire is only used with a province boundary; the study boundary is already acquired')
        if args.boundary == 'province':
            from prepare_pre2025_boundary import acquire_pre2025
            acquire_pre2025()
        else:
            acquire()
    from acquire import LAND_CLASSES
    if args.boundary == 'province':
        from prepare_pre2025_boundary import prepare_pre2025_display
        metadata = prepare_pre2025_display(LAND_CLASSES)
    elif args.boundary == 'study':
        metadata = prepare_study_display(LAND_CLASSES)
    else:
        metadata = prepare_province_display(LAND_CLASSES)
    source = apply_to_manifest(metadata)
    update_reports(metadata, source)
    print(json.dumps({'boundaryType': metadata['displayClip']['type'], 'displayShape': metadata['displayShape'], 'bounds': metadata['displayBounds'], 'transparentOutsidePixels': metadata.get('outsideStudyPixels', metadata.get('outsideProvincePixels')), 'validPixels': metadata.get('validInsideStudyPixels', metadata.get('validInsideProvincePixels')), 'canonicalRasterUnchanged': True}, indent=2))


if __name__ == '__main__':
    main()
