#!/usr/bin/env python3
"""Acquire native JRC GSW v1.5 windows and prepare two era-specific map layers.

Only native HTTP-range windows covering the selected province are read from the
official 10-degree tiles. Raw regional windows are retained separately from
province-masked analytical TIFFs and nearest-neighbour Web Mercator displays.
This script publishes layer definitions in its own provenance file; the main
catalogue registration is a separate coordinated step.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import xml.etree.ElementTree as ET

import certifi
import httpx
import numpy as np
from PIL import Image
from pyproj import Transformer
import rasterio
from rasterio.features import geometry_mask
from rasterio.windows import Window, from_bounds as window_from_bounds
from rasterio.transform import from_bounds
from rasterio.warp import reproject, Resampling
from shapely.geometry import mapping, shape
from shapely.ops import transform

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
RAW = DATA / 'raw/jrc-surface-water-v1.5'
PROCESSED = DATA / 'processed'
DERIVED = DATA / 'derived'
STATE = DATA / 'manifests/jrc-surface-water.json'
BASE = 'https://s3.waw4-1.cloudferro.com/swift/v1/global-surface-water/download2024/Aggregated/VER1-5/'
SOURCE_PAGE = 'https://global-surface-water.appspot.com/download'
GUIDE = 'https://storage.googleapis.com/water-world/downloads_ancillary/DataUsersGuidev2024_v.5.pdf'
VERSION = 'renew-jrc-gsw-2024-v1.5-v1'
ATTRIBUTION = 'Source: EC JRC/Google · Global Surface Water v1.5 (1984–2024)'
LICENSE = 'Copernicus data: free of charge, without restriction of use; acknowledgement required'
PRODUCTS = {
    'occurrence': {'id': 'jrc-water-occurrence', 'name': 'Water frequency · 1984–2024'},
    'transitions': {'id': 'jrc-water-transitions', 'name': 'Water change · 1984–2024'},
}
METADATA = {
    'occurrence.qml': 'https://storage.googleapis.com/global-surface-water/downloads_ancillary/occurrence.qml',
    'transitions.qml': 'https://storage.googleapis.com/global-surface-water/downloads_ancillary/transitions.qml',
    'occurrence_2024.xml': 'https://storage.googleapis.com/water-world/downloads_ancillary/occurrence_2024.xml',
    'transitions_2024.xml': 'https://storage.googleapis.com/water-world/downloads_ancillary/transitions_2024.xml',
    'guide-v5.pdf': GUIDE,
}


def now():
    return datetime.now(timezone.utc).isoformat()


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def relative(path):
    return str(Path(path).relative_to(ROOT))


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':')))
    temporary.replace(path)


def qml_palette(product):
    entries = ET.parse(RAW / (product + '.qml')).getroot().iter('paletteEntry')
    return {int(row.attrib['value']): {'value': int(row.attrib['value']),
            'label': row.attrib.get('label', row.attrib['value']), 'color': row.attrib['color']}
            for row in entries}


def acquire_metadata(offline):
    receipts = {}
    RAW.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=40, follow_redirects=True) as client:
        for name, url in METADATA.items():
            path = RAW / name
            receipt_path = path.with_name(path.name + '.receipt.json')
            if path.exists() and receipt_path.exists():
                receipt = json.loads(receipt_path.read_text())
                if receipt.get('sha256') == sha(path):
                    receipts[name] = receipt
                    continue
            if offline:
                raise ValueError('Verified official metadata unavailable: ' + name)
            response = client.get(url)
            response.raise_for_status()
            path.write_bytes(response.content)
            receipt = {'url': url, 'resolvedUrl': str(response.url), 'retrievedAt': now(),
                       'bytes': len(response.content), 'sha256': sha(path),
                       'etag': response.headers.get('etag'), 'lastModified': response.headers.get('last-modified')}
            dump(receipt_path, receipt)
            receipts[name] = receipt
    return receipts


def geometry(profile):
    path = ROOT / profile['boundaryPath']
    data = json.loads(path.read_text())
    if data.get('type') != 'FeatureCollection' or len(data['features']) != 1:
        raise ValueError('Expected one registered province feature.')
    province = shape(data['features'][0]['geometry'])
    if province.is_empty or not province.is_valid or province.geom_type not in ('Polygon', 'MultiPolygon'):
        raise ValueError('The registered province geometry is invalid.')
    return province


def source_url(product):
    return BASE + product + '/' + product + '_100E_20N_v1_5_2024.tif'


def write_raster(path, values, grid, palette):
    temporary = path.with_name(path.stem + '.tmp.tif')
    with rasterio.open(temporary, 'w', driver='GTiff', height=values.shape[0], width=values.shape[1],
                       count=1, dtype='uint8', crs='EPSG:4326', transform=grid, nodata=255,
                       tiled=True, blockxsize=512, blockysize=512, compress='deflate') as destination:
        destination.write(values, 1)
        destination.write_colormap(1, {value: tuple(int(row['color'][i:i + 2], 16) for i in (1, 3, 5)) + (255,)
                                      for value, row in palette.items()})
    temporary.replace(path)


def acquire_window(product, bounds, palette, offline=False):
    output = RAW / (product + '-quang-tri-native-window.tif')
    receipt_path = output.with_suffix('.receipt.json')
    url = source_url(product)
    if output.exists() and receipt_path.exists():
        receipt = json.loads(receipt_path.read_text())
        if receipt.get('sha256') == sha(output) and receipt.get('url') == url:
            with rasterio.open(output) as existing:
                left, bottom, right, top = existing.bounds
                if left <= bounds[0] and bottom <= bounds[1] and right >= bounds[2] and top >= bounds[3]:
                    return output, receipt
    if offline:
        raise ValueError('A verified native regional water window is unavailable: ' + product)
    with httpx.Client(timeout=40, follow_redirects=True) as client:
        response = client.head(url)
        response.raise_for_status()
        if response.headers.get('accept-ranges') != 'bytes':
            raise ValueError('The provider no longer advertises native byte-range access.')
        headers = {key: response.headers.get(key) for key in ('content-length', 'etag', 'last-modified')}
    print('Reading original-grid JRC water window: ' + product, flush=True)
    environment = {'GDAL_DISABLE_READDIR_ON_OPEN': 'EMPTY_DIR', 'CPL_VSIL_CURL_ALLOWED_EXTENSIONS': '.tif',
                   'GDAL_HTTP_TIMEOUT': '45', 'GDAL_HTTP_MAX_RETRY': '2', 'GDAL_CURL_CA_BUNDLE': certifi.where(),
                   'VSI_CACHE': True, 'VSI_CACHE_SIZE': 64 * 1024 * 1024}
    with rasterio.Env(**environment), rasterio.open('/vsicurl/' + url) as source:
        if source.crs != rasterio.crs.CRS.from_epsg(4326) or source.count != 1 or source.dtypes != ('uint8',):
            raise ValueError('Unexpected JRC water raster schema.')
        if not np.allclose(source.res, (.00025, .00025), rtol=0, atol=1e-12) or source.scales != (1.0,) or source.offsets != (0.0,):
            raise ValueError('Unexpected native raster resolution, scale or offset.')
        window = window_from_bounds(*bounds, source.transform)
        left, top = math.floor(window.col_off), math.floor(window.row_off)
        right, bottom = math.ceil(window.col_off + window.width), math.ceil(window.row_off + window.height)
        window = Window(left, top, right - left, bottom - top)
        values = source.read(1, window=window)
        grid = source.window_transform(window)
        allowed = [*range(101), 255] if product == 'occurrence' else [*range(11), 255]
        if not np.isin(values, allowed).all():
            raise ValueError('The provider window contains undocumented raster values.')
        # A deterministic independent single-pixel probe reads source coordinates
        # again, rather than validating only the new compressed file against itself.
        sample_rows = np.linspace(0, values.shape[0] - 1, 16, dtype=int)
        sample_cols = np.linspace(0, values.shape[1] - 1, 16, dtype=int)
        probes = 0
        for row, col in zip(sample_rows, sample_cols):
            original = source.read(1, window=Window(left + int(col), top + int(row), 1, 1))[0, 0]
            if int(original) != int(values[row, col]):
                raise ValueError('A native source pixel differs from its regional window.')
            probes += 1
        write_raster(output, values, grid, palette)
        receipt = {'url': url, 'retrievedAt': now(), **headers, 'wholeTileChecksumVerified': False,
                   'acquisition': 'Native categorical/percentage values read by HTTP byte-range windows; no source resampling.',
                   'sourceShape': list(source.shape), 'sourceBounds': list(source.bounds),
                   'sourceCrs': source.crs.to_string(), 'sourceResolution': list(source.res),
                   'sourceNoDataTag': source.nodata, 'semanticNoData': 255,
                   'semanticNoDataBasis': 'JRC Data Users Guide v5 specifies 255=no data even though the TIFF has no nodata tag.',
                   'sourceScale': source.scales[0], 'sourceOffset': source.offsets[0],
                   'sourceWindow': [int(window.col_off), int(window.row_off), int(window.width), int(window.height)],
                   'rawRegionalPath': relative(output), 'shape': list(values.shape),
                   'nativePixelProbesVerified': probes, 'sha256': sha(output), 'bytes': output.stat().st_size}
    dump(receipt_path, receipt)
    return output, receipt


def prepare_mode(product, source_path, profile, palette):
    province = geometry(profile)
    raster = PROCESSED / f'jrc-water-{product}-{profile["id"]}.tif'
    image = DERIVED / f'jrc-water-{product}-{profile["id"]}.png'
    with rasterio.open(source_path) as source:
        raw = window_from_bounds(*province.bounds, source.transform)
        col, row = math.floor(raw.col_off), math.floor(raw.row_off)
        right, bottom = math.ceil(raw.col_off + raw.width), math.ceil(raw.row_off + raw.height)
        window = Window(col, row, right - col, bottom - row)
        values = source.read(1, window=window)
        grid = source.window_transform(window)
    inside = geometry_mask([mapping(province)], values.shape, grid, invert=True)
    before = values.copy()
    values[~inside] = 255
    write_raster(raster, values, grid, palette)
    valid = inside & (values != 255)
    if not valid.any() or not np.array_equal(values[inside], before[inside]):
        raise ValueError('A province crop altered original valid values.')
    project = Transformer.from_crs(4326, 3857, always_xy=True)
    inverse = Transformer.from_crs(3857, 4326, always_xy=True)
    projected = transform(project.transform, province)
    left, bottom, right, top = projected.bounds
    scale = 2400 / max(right - left, top - bottom)
    width, height = max(1, round((right - left) * scale)), max(1, round((top - bottom) * scale))
    display_grid = from_bounds(left, bottom, right, top, width, height)
    labels = np.full((height, width), 255, dtype='uint8')
    reproject(values, labels, src_transform=grid, src_crs='EPSG:4326', dst_transform=display_grid,
              dst_crs='EPSG:3857', src_nodata=255, dst_nodata=255, resampling=Resampling.nearest)
    display_inside = geometry_mask([mapping(projected)], labels.shape, display_grid, invert=True)
    rgba = np.zeros((*labels.shape, 4), dtype='uint8')
    maximum = 100 if product == 'occurrence' else 10
    for value in range(1, maximum + 1):
        color = palette[value]['color']
        rgba[display_inside & (labels == value)] = [*[int(color[i:i + 2], 16) for i in (1, 3, 5)], 255]
    # Zero remains valid in every native analytical file. It is transparent only
    # on the water overlay so land-cover maps remain visible beneath it.
    if np.any(rgba[~display_inside, 3]) or np.any(rgba[labels == 255, 3]) or np.any(rgba[labels == 0, 3]):
        raise ValueError('A water display contains opacity outside the intended valid-water overlay.')
    temp_image = image.with_name(image.name + '.tmp')
    Image.fromarray(rgba).save(temp_image, format='PNG', optimize=True)
    temp_image.replace(image)
    corners = [list(inverse.transform(left, top)), list(inverse.transform(right, top)),
               list(inverse.transform(right, bottom)), list(inverse.transform(left, bottom))]
    boundary_sha = sha(ROOT / profile['boundaryPath'])
    clip = {'status': 'ready', 'type': 'province-boundary', 'boundaryName': profile['name'],
            'boundaryPath': profile['boundaryPath'], 'boundaryUrl': profile['boundaryUrl'],
            'boundaryYear': profile.get('geometryYear', profile['label']),
            'geometrySHA256': boundary_sha, 'attribution': profile.get('attribution'),
            'displaySHA256': sha(image), 'resampling': 'nearest'}
    missing = int((inside & ~valid).sum())
    coverage = {'status': 'limited' if missing else 'full',
                'message': 'Some pixels have no observations in this source. Transparent land pixels with a value of zero remain valid and can be inspected.' if missing else
                           'The source has observations across the selected province. Land with no detected water is transparent on the overlay and remains inspectable.'}
    override = {'acquisition': 'ready', 'rasterPath': relative(raster), 'inspectionRasterPath': relative(raster),
                'canonicalPath': relative(raster), 'checksum': sha(raster),
                'version': 'jrc-gsw-v1.5-2024-' + sha(raster)[:12],
                'imageUrl': '/api/data/' + image.name, 'imageCoordinates': corners, 'rasterCoordinates': corners,
                'bounds': [corners[0][0], corners[2][1], corners[2][0], corners[0][1]],
                'render': {'type': 'image', 'url': '/api/data/' + image.name, 'coordinates': corners},
                'displayClip': clip, 'displayMetadata': {'displayCrs': 'EPSG:3857', 'displayShape': [height, width],
                                                       'displayTransform': list(display_grid)[:6], 'displaySHA256': sha(image),
                                                       'zeroAlpha': 0, 'noDataAlpha': 0, 'zeroIsValidAnalyticalValue': True},
                'territoryCoverage': coverage, 'coverage': 'partial' if missing else 'full'}
    report = {'boundaryPath': profile['boundaryPath'], 'boundarySHA256': boundary_sha,
              'nativePath': relative(raster), 'nativeSHA256': sha(raster), 'nativeTransform': list(grid)[:6],
              'nativeShape': list(values.shape), 'displayPath': relative(image), 'displaySHA256': sha(image),
              'displayShape': [height, width], 'displayTransform': list(display_grid)[:6],
              'insideProvincePixels': int(inside.sum()), 'validPixels': int(valid.sum()),
              'zeroValidPixels': int((valid & (values == 0)).sum()), 'waterPixels': int((valid & (values > 0)).sum()),
              'noDataPixelsInside': missing, 'validPixelCoveragePercent': 100 * int(valid.sum()) / int(inside.sum()),
              'observedValues': [int(value) for value in np.unique(values[inside])],
              'checks': {'canonicalOriginalValuesPreserved': True, 'zeroValidDistinctFromNoData': True,
                         'displayExteriorTransparent': True, 'displayNoDataTransparent': True, 'displayZeroTransparentOnly': True}}
    return override, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare-only', action='store_true', help='Use verified local native windows and metadata without network access.')
    args = parser.parse_args()
    PROCESSED.mkdir(parents=True, exist_ok=True)
    DERIVED.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((DATA / 'manifest.json').read_text())
    profiles = {profile['id']: profile for profile in manifest['territories']}
    if set(profiles) != {'pre2025', 'post2025'}:
        raise ValueError('Both reviewed Quảng Trị territory profiles must be registered.')
    all_bounds = [geometry(profiles[key]).bounds for key in profiles]
    bounds = [min(b[0] for b in all_bounds), min(b[1] for b in all_bounds), max(b[2] for b in all_bounds), max(b[3] for b in all_bounds)]
    metadata = acquire_metadata(args.prepare_only)
    layers, source_receipts, reports = [], {}, {}
    for product, definition in PRODUCTS.items():
        palette = qml_palette(product)
        if product == 'transitions' and [palette[v]['label'] for v in range(11)] != ['Not water', 'Permanent', 'New permanent', 'Lost permanent', 'Seasonal', 'New seasonal', 'Lost seasonal', 'Seasonal to permanent', 'Permanent to seasonal', 'Ephemeral permanent', 'Ephemeral seasonal']:
            raise ValueError('The official transition legend differs from the reviewed definitions.')
        source, receipt = acquire_window(product, bounds, palette, args.prepare_only)
        source_receipts[product] = receipt
        variants, product_reports = {}, {}
        for era in ('pre2025', 'post2025'):
            print(f'Preparing {product}: {era}', flush=True)
            variants[era], product_reports[era] = prepare_mode(product, source, profiles[era], palette)
        limitations = ['The map describes observed open surface water, not water depth, water quality, irrigation infrastructure or current flood conditions.',
                       'The product combines Landsat Collection 1 through 2021 with Collection 2 thereafter. Residual alignment offsets can reach or exceed one 30 m pixel in some locations.',
                       'The 2016–2024 extensions have not received the same validation as the original 1984–2015 publication.',
                       'No-data pixels are unknown, not a measured absence of water. A valid value of zero means water was not detected in this source.',
                       'Zero-value land is transparent only in the map overlay. Inspection and calculations retain those valid zeros.']
        layer = {'id': definition['id'], 'name': definition['name'], 'cluster': 'Water', 'importance': 2,
                 'catalogue_access': 'Public', 'catalogue_confidence': 'Documented', 'access': 'public',
                 'suggested_resource_kind': 'dataset_candidate', 'type': 'raster',
                 'dataNature': 'classified', 'capabilities': {'canRender': True, 'canInspect': True, 'canAnalyze': False},
                 'defaultVisible': False, 'defaultOpacity': .85, 'nodata': 255, 'crs': 'EPSG:4326',
                 'source_url': SOURCE_PAGE, 'raw_asset_url': source_url(product),
                 'publisher': 'European Commission Joint Research Centre / Google', 'license': LICENSE,
                 'attribution': ATTRIBUTION, 'observation_period': '1984–2024', 'availableYears': list(range(1984, 2025)),
                 'release_version': 'JRC Global Surface Water v1.5 · 2024 aggregate',
                 'retrieved_at': receipt['retrievedAt'], 'retrieval_date': receipt['retrievedAt'][:10],
                 'resolution': '30 m nominal native Landsat pixels (0.00025° grid).', 'provenancePath': relative(STATE),
                 'limitations': limitations, 'displayNote': 'The overlay hides valid zeros so other map layers remain visible. Click to distinguish zero from no data.',
                 'processing_steps': ['Read official source rasters using native aligned HTTP-range windows.',
                                      'Retained original native values and official QGIS symbology in the raw regional archive.',
                                      'Masked analytical regional windows to each selected province using nodata=255; zero remains valid.',
                                      'Created Web Mercator PNG overlays with nearest-neighbour sampling and exact province masks.'],
                 **variants['pre2025'], 'territoryVariants': {'post2025': variants['post2025']}}
        if product == 'occurrence':
            layer.update({'rasterKind': 'continuous', 'unit': '%', 'validRange': [0, 100], 'valueRange': [0, 100],
                          'valueLabel': 'Water detection frequency',
                          'valueMeaning': 'Monthly-weighted long-term frequency of observed open surface water over 1984–2024.',
                          'description': 'How often open water was detected in the satellite observation record from 1984 to 2024. Higher percentages mean more frequent water detections.',
                          'colorRamp': [{'value': value, 'color': palette[value]['color']} for value in (0, 25, 50, 75, 100)]})
            layer['limitations'].append('Frequency is a monthly-weighted summary of observations across the whole period. It is not a current water extent or a fraction of every calendar day.')
        else:
            layer.update({'rasterKind': 'categorical', 'classField': 'value',
                          'description': 'Changes between not-water, seasonal water and permanent water, comparing each pixel’s first representative observation year with 2024.',
                          'classes': [palette[value] for value in range(11)]})
            layer['limitations'].append('Transition classes compare the first representative year with the last observation year. They do not describe all changes in the intervening years.')
        layers.append(layer)
        reports[product] = product_reports
    dump(STATE, {'processingVersion': VERSION, 'preparedAt': now(), 'sourcePage': SOURCE_PAGE,
                 'guideUrl': GUIDE, 'metadataReceipts': metadata, 'sourceReceipts': source_receipts,
                 'territories': reports, 'layers': layers})
    print(json.dumps({'waterLayersReady': True, 'definitionPath': relative(STATE),
                      'layers': [layer['id'] for layer in layers],
                      'coverage': {product: {era: report['validPixelCoveragePercent'] for era, report in modes.items()} for product, modes in reports.items()}}), flush=True)


if __name__ == '__main__':
    main()
