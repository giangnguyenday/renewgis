#!/usr/bin/env python3
"""Acquire the published historical Vietnam L2 30 m product and prepare map layers.

Only the necessary members are read from the public Zenodo ZIP archives.
Original categorical pixels and legends are retained separately from display
assets. Province preparation uses nearest-neighbour reprojection throughout.
"""
from __future__ import annotations

import argparse
import ast
import binascii
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
import math
from pathlib import Path, PurePosixPath
import struct
import zlib

import httpx
import numpy as np
from PIL import Image
from pyproj import Transformer
import rasterio
from rasterio.features import geometry_mask
from rasterio.transform import from_bounds
from rasterio.warp import calculate_default_transform, reproject, Resampling
from rasterio.windows import Window
from shapely.geometry import shape, mapping
from shapely.ops import transform

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
RAW = DATA / 'raw/historical-landuse-15357898'
PROCESSED = DATA / 'processed'
DERIVED = DATA / 'derived'
STATE = DATA / 'manifests/historical-landuse.json'
LAYER_ID = 'historical-landuse-zenodo'
RECORD_URL = 'https://zenodo.org/records/15357898'
API_URL = 'https://zenodo.org/api/records/15357898'
PRODUCT_MEMBER = 'luc_maps/topo_vnm_l2_30m.tif'
SOURCE = RAW / 'topo_vnm_l2_30m.tif'
VERSION = 'historical-vietnam-l2-30m-v2'
CODE_URL = 'https://github.com/pbarthelme/large-scale-historical-land-use-mapping/tree/86f3e735353915da01418ed021cd06f481c0f069'
PAPER_URL = 'https://doi.org/10.1088/1748-9326/ae1bbe'


def now():
    return datetime.now(timezone.utc).isoformat()


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def relative(path):
    return str(path.relative_to(ROOT))


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':')))
    temporary.replace(path)


def range_bytes(client, url, start, end):
    expected = end - start + 1
    if expected <= 0 or expected > 50_000_000:
        raise ValueError('The requested archive range exceeds this acquisition route.')
    with client.stream('GET', url, headers={'Range': f'bytes={start}-{end}', 'Accept-Encoding': 'identity'}) as response:
        response.raise_for_status()
        if response.status_code != 206 or not response.headers.get('Content-Range', '').startswith(f'bytes {start}-{end}/'):
            raise ValueError('Provider did not return the requested archive range.')
        pieces = []
        received = 0
        for piece in response.iter_bytes(1024 * 1024):
            received += len(piece)
            if received > expected:
                raise ValueError('The provider returned an oversized archive range.')
            pieces.append(piece)
        if received != expected:
            raise ValueError('The provider returned an incomplete archive range.')
        return b''.join(pieces)


def archive_entries(client, asset):
    path = RAW / (asset['key'].replace('.zip', '.entries.json'))
    if path.exists():
        return json.loads(path.read_text())
    size = asset['size']
    tail = range_bytes(client, asset['links']['self'], max(0, size - 65536), size - 1)
    offset = tail.rfind(b'PK\x05\x06')
    if offset < 0:
        raise ValueError('The public ZIP has no end-of-directory record.')
    fields = struct.unpack_from('<4s4H2LH', tail, offset)
    count, directory_size, directory_start = fields[4:7]
    directory = range_bytes(client, asset['links']['self'], directory_start, directory_start + directory_size - 1)
    (RAW / asset['key'].replace('.zip', '.central-directory.bin')).write_bytes(directory)
    entries = []
    cursor = 0
    while directory[cursor:cursor + 4] == b'PK\x01\x02':
        row = struct.unpack_from('<4s6H3L5H2L', directory, cursor)
        name_size, extra, comment = row[10:13]
        name = directory[cursor + 46:cursor + 46 + name_size].decode('utf8')
        member = PurePosixPath(name)
        if member.is_absolute() or '..' in member.parts:
            raise ValueError('The source archive contains an unsafe member name.')
        entries.append({'name': name, 'compressed_size': row[8], 'size': row[9],
                        'offset': row[-1], 'method': row[4], 'crc': row[7]})
        cursor += 46 + name_size + extra + comment
    if len(entries) != count:
        raise ValueError('The source ZIP directory record count differs.')
    dump(path, entries)
    return entries


def acquire_member(client, asset, member_name, target, prepare_only=False):
    receipt_path = target.with_suffix('.range.json')
    if target.exists() and receipt_path.exists():
        receipt = json.loads(receipt_path.read_text())
        if receipt.get('sha256') == sha(target) and receipt.get('name') == member_name:
            receipt.setdefault('archiveProviderChecksum', asset['checksum'])
            receipt.setdefault('archiveBytes', asset['size'])
            if not receipt.get('retrievedAt'):
                receipt['retrievalDate'] = datetime.fromtimestamp(target.stat().st_mtime, timezone.utc).date().isoformat()
                receipt['retrievalTimestampBasis'] = 'Exact HTTP retrieval timestamp was not retained for the first verified member extraction. Date is inferred from the local original-file modification time.'
                dump(receipt_path, receipt)
            return receipt
    if prepare_only:
        raise ValueError(f'Verified local archive member is unavailable: {member_name}')
    entry = next(item for item in archive_entries(client, asset) if item['name'] == member_name)
    if entry['size'] > 100_000_000 or entry['method'] != 8:
        raise ValueError('This route expects a small DEFLATE-compressed source member.')
    url = asset['links']['self']
    header = range_bytes(client, url, entry['offset'], entry['offset'] + 29)
    fields = struct.unpack('<4s5H3L2H', header)
    if fields[0] != b'PK\x03\x04':
        raise ValueError('The source member has an invalid local header.')
    start = entry['offset'] + 30 + fields[-2] + fields[-1]
    compressed = range_bytes(client, url, start, start + entry['compressed_size'] - 1)
    content = zlib.decompress(compressed, -15)
    if len(content) != entry['size'] or binascii.crc32(content) != entry['crc']:
        raise ValueError('The extracted source member failed its ZIP CRC/size check.')
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + '.part')
    temporary.write_bytes(content)
    temporary.replace(target)
    receipt = {**entry, 'archiveUrl': url, 'archiveBytes': asset['size'],
               'archiveProviderChecksum': asset['checksum'], 'byteRange': [start, start + len(compressed) - 1],
               'localPath': relative(target), 'sha256': sha(target), 'retrievedAt': now(),
               'crc32Verified': True, 'wholeArchiveChecksumVerified': False}
    dump(receipt_path, receipt)
    return receipt


def acquire(prepare_only=False):
    RAW.mkdir(parents=True, exist_ok=True)
    record_path = RAW / 'record.json'
    with httpx.Client(timeout=120, follow_redirects=True) as client:
        if not record_path.exists():
            if prepare_only:
                raise ValueError('The source record metadata is unavailable.')
            response = client.get(API_URL)
            response.raise_for_status()
            record_path.write_bytes(response.content)
        record = json.loads(record_path.read_text())
        if record['metadata']['license']['id'] != 'cc-by-4.0':
            raise ValueError('The source output license differs from the reviewed record.')
        assets = {item['key']: item for item in record['files']}
        legend_path = RAW / 'legend.csv'
        if not legend_path.exists():
            if prepare_only:
                raise ValueError('The source legend is unavailable.')
            response = client.get(assets['legend.csv']['links']['self'])
            response.raise_for_status()
            legend_path.write_bytes(response.content)
        if 'md5:' + hashlib.md5(legend_path.read_bytes()).hexdigest() != assets['legend.csv']['checksum']:
            raise ValueError('The source legend failed the provider MD5 check.')
        product = acquire_member(client, assets['luc_maps.zip'], PRODUCT_MEMBER, SOURCE, prepare_only)
        metadata_receipts = []
        for name in ('data/raw/map_sheet_index_geo.geojson', 'data/raw/legend_topo.csv'):
            metadata_receipts.append(acquire_member(client, assets['data.zip'], name, RAW / 'metadata' / Path(name).name, prepare_only))
    return record, product, metadata_receipts


def source_classes():
    result = []
    with (RAW / 'legend.csv').open(newline='') as stream:
        for row in csv.DictReader(stream):
            value = int(row['pixel'])
            if value == 0 or row['class_l2_vnm'] in ('-', 'nodata') or value == 7:
                continue
            rgba = ast.literal_eval(row['color_rgba'])
            if len(rgba) != 4 or any(not 0 <= int(v) <= 255 for v in rgba):
                raise ValueError('The source legend has an invalid colour tuple.')
            result.append({'value': value, 'label': row['class_l2_vnm'].capitalize(),
                           'color': '#' + ''.join(f'{int(v):02x}' for v in rgba[:3])})
    return result


def map_sheet_dates(province):
    data = json.loads((RAW / 'metadata/map_sheet_index_geo.geojson').read_text())
    original_crs = data.get('crs', {}).get('properties', {}).get('name')
    projection = Transformer.from_crs(original_crs, 4326, always_xy=True)
    selected = []
    for feature in data['features']:
        if feature['properties'].get('vietnam') != 1:
            continue
        geometry = transform(projection.transform, shape(feature['geometry']))
        if geometry.intersects(province):
            selected.append(feature['properties'])
    years = sorted({int(row['map_info_date']) for row in selected})
    if not years:
        raise ValueError('No published map-sheet dates intersect the selected province.')
    return {'sheetCount': len(selected), 'years': years, 'yearRange': [min(years), max(years)],
            'sheets': [{key: row.get(key) for key in ('key', 'name', 'edition', 'map_info_date', 'source', 'url')} for row in selected],
            'method': 'Nominal source-sheet footprints reprojected from EPSG:4131 and intersected with the selected territory. Dates describe source map sheets, not a per-pixel observation date.'}


def prepare_mode(profile, classes, source_receipt, reference_grid=None):
    province = shape(json.loads((ROOT / profile['boundaryPath']).read_text())['features'][0]['geometry'])
    territory = profile['id']
    output = PROCESSED / f'historical-landuse-{territory}.tif'
    image_path = DERIVED / f'historical-landuse-{territory}.png'
    dates = map_sheet_dates(province)
    with rasterio.open(SOURCE) as source:
        if source.count != 1 or source.dtypes != ('uint8',) or source.nodata != 0 or source.res != (30, 30):
            raise ValueError('The historical raster does not match the published L2 30 m schema.')
        if reference_grid:
            with rasterio.open(ROOT / reference_grid['analyticalPath']) as reference:
                crop = rasterio.windows.from_bounds(*province.bounds, reference.transform)
                column, row = math.floor(crop.col_off), math.floor(crop.row_off)
                stop_column, stop_row = math.ceil(crop.col_off + crop.width), math.ceil(crop.row_off + crop.height)
                crop = Window(column, row, stop_column - column, stop_row - row)
                values = reference.read(1, window=crop)
                grid = reference.window_transform(crop)
                height, width = values.shape
        else:
            projection = Transformer.from_crs(4326, source.crs, always_xy=True)
            native_geometry = transform(projection.transform, province)
            crop = rasterio.windows.from_bounds(*native_geometry.bounds, source.transform)
            column, row = math.floor(crop.col_off), math.floor(crop.row_off)
            stop_column, stop_row = math.ceil(crop.col_off + crop.width), math.ceil(crop.row_off + crop.height)
            crop = Window(column, row, stop_column - column, stop_row - row)
            native_bounds = rasterio.windows.bounds(crop, source.transform)
            grid, width, height = calculate_default_transform(source.crs, 4326, int(crop.width), int(crop.height), *native_bounds)
            values = np.zeros((height, width), dtype='uint8')
            reproject(rasterio.band(source, 1), values, src_transform=source.transform, src_crs=source.crs,
                      dst_transform=grid, dst_crs='EPSG:4326', src_nodata=0, dst_nodata=0, resampling=Resampling.nearest)
        original_crs = source.crs.to_string()
        source_bounds = list(source.bounds)
    inside = geometry_mask([mapping(province)], out_shape=values.shape, transform=grid, invert=True)
    observed = set(int(v) for v in np.unique(values[inside]))
    if observed - {0, *(item['value'] for item in classes)}:
        raise ValueError('The L2 raster contains classes outside its documented Vietnam legend.')
    values[~inside] = 0
    PROCESSED.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.stem + '.tmp.tif')
    with rasterio.open(temporary, 'w', driver='GTiff', height=height, width=width, count=1,
                       dtype='uint8', crs='EPSG:4326', transform=grid, nodata=0,
                       compress='deflate', tiled=True, blockxsize=512, blockysize=512) as destination:
        destination.write(values, 1)
        destination.write_colormap(1, {item['value']: tuple(int(item['color'][i:i + 2], 16) for i in (1, 3, 5)) + (255,) for item in classes})
    temporary.replace(output)
    native_valid = inside & (values != 0)
    project = Transformer.from_crs(4326, 3857, always_xy=True)
    inverse = Transformer.from_crs(3857, 4326, always_xy=True)
    projected = transform(project.transform, province)
    left, bottom, right, top = projected.bounds
    scale = 2400 / max(right - left, top - bottom)
    image_width, image_height = max(1, round((right - left) * scale)), max(1, round((top - bottom) * scale))
    display_grid = from_bounds(left, bottom, right, top, image_width, image_height)
    display = np.zeros((image_height, image_width), dtype='uint8')
    reproject(values, display, src_transform=grid, src_crs='EPSG:4326',
              dst_transform=display_grid, dst_crs='EPSG:3857', src_nodata=0, dst_nodata=0, resampling=Resampling.nearest)
    display_inside = geometry_mask([mapping(projected)], out_shape=display.shape, transform=display_grid, invert=True)
    rgba = np.zeros((*display.shape, 4), dtype='uint8')
    for item in classes:
        rgba[display == item['value'], :3] = [int(item['color'][i:i + 2], 16) for i in (1, 3, 5)]
    display_valid = display_inside & (display != 0)
    rgba[display_valid, 3] = 255
    DERIVED.mkdir(parents=True, exist_ok=True)
    image_temporary = image_path.with_name(image_path.name + '.tmp')
    Image.fromarray(rgba).save(image_temporary, format='PNG', optimize=True)
    image_temporary.replace(image_path)
    if np.any(rgba[~display_inside, 3]):
        raise ValueError('Historical display has opaque pixels outside its selected territory.')
    coverage_percent = 100 * int(native_valid.sum()) / int(inside.sum())
    corners = [inverse.transform(left, top), inverse.transform(right, top), inverse.transform(right, bottom), inverse.transform(left, bottom)]
    missing = int((inside & ~native_valid).sum())
    if missing:
        coverage = {'status': 'limited', 'message': 'Historical maps have gaps in this province. Transparent areas have no classification in this source.'}
    else:
        coverage = {'status': 'extended', 'message': 'Historical map classifications are available across the selected territory.'}
    state = {'territory': territory, 'boundaryPath': profile['boundaryPath'], 'boundarySHA256': sha(ROOT / profile['boundaryPath']),
             'sourcePath': relative(SOURCE), 'sourceSHA256': source_receipt['sha256'], 'sourceCrs': original_crs,
             'sourceBounds': source_bounds, 'sourceResolutionMetres': 30, 'nodata': 0,
             'analyticalPath': relative(output), 'analyticalSHA256': sha(output), 'analyticalCrs': 'EPSG:4326',
             'analyticalShape': [height, width], 'analyticalTransform': list(grid),
             'insidePixels': int(inside.sum()), 'validInsidePixels': int(native_valid.sum()),
             'missingInsidePixels': missing, 'coveragePercent': coverage_percent,
             'displayPath': relative(image_path), 'displaySHA256': sha(image_path),
             'displayShape': [image_height, image_width], 'displayTransform': list(display_grid), 'displayCrs': 'EPSG:3857',
             'imageCoordinates': corners, 'bounds': [corners[0][0], corners[2][1], corners[2][0], corners[0][1]],
             'transparentExteriorPixels': int((~display_inside).sum()), 'paintedDisplayPixels': int(display_valid.sum()),
             'observedClassCodes': sorted(observed - {0}), 'mapSheets': dates, 'territoryCoverage': coverage,
             'checks': {'exteriorFullyTransparent': True, 'nonzeroClassesResolveToSourceLegend': True,
                        'nearestNeighbourReprojectionOnly': True, 'sourceNoDataPreserved': True,
                        'canonicalGridAlignedToPost2025': True}}
    year_text = f"{dates['yearRange'][0]}–{dates['yearRange'][1]} map sheets"
    clip = {'status': 'ready', 'type': 'province-boundary', 'boundaryName': profile['name'],
            'boundaryUrl': profile['boundaryUrl'], 'boundaryPath': profile['boundaryPath'],
            'boundaryYear': profile.get('geometryYear') or profile.get('sourceYear') or profile.get('effectiveDate') or profile.get('label') or territory,
            'geometrySHA256': state['boundarySHA256'], 'attribution': profile['attribution'],
            'displaySHA256': state['displaySHA256']}
    override = {'rasterPath': relative(output), 'inspectionRasterPath': relative(output),
                'imageUrl': '/api/data/' + image_path.name, 'imageCoordinates': corners, 'rasterCoordinates': corners,
                'bounds': state['bounds'], 'displayBounds': state['bounds'], 'displayClip': clip,
                'display_boundary_url': profile['boundaryUrl'], 'checksum': state['analyticalSHA256'],
                'render': {'type': 'image', 'url': '/api/data/' + image_path.name, 'coordinates': corners},
                'observation_period': year_text, 'availableYears': dates['years'],
                'territoryCoverage': coverage, 'coverage': 'partial' if missing else 'full'}
    return state, override


def register(record, receipt, metadata_receipts, classes, modes, overrides):
    metadata = record['metadata']
    creators = ', '.join(row['name'] for row in metadata.get('creators', []))
    layer = {'id': LAYER_ID, 'name': 'Historical land use · 1960s–1970s', 'cluster': 'Land', 'importance': 3,
             'catalogue_access': 'Public', 'catalogue_confidence': 'Documented', 'suggested_resource_kind': 'dataset_candidate',
             'access': 'public', 'acquisition': 'ready', 'dataNature': 'classified',
             'capabilities': {'canRender': True, 'canInspect': True, 'canAnalyze': False},
             'type': 'raster', 'defaultOpacity': 1.0, 'nodata': 0, 'crs': 'EPSG:4326', 'classes': classes,
             'source_url': RECORD_URL, 'raw_asset_url': receipt['archiveUrl'], 'publisher': creators,
             'license': 'CC BY 4.0', 'attribution': creators + ' (2025), Zenodo 15357898, CC BY 4.0',
             'publication_date': metadata['publication_date'], 'release_version': metadata.get('version', '1.0.0'),
             'version': VERSION + '-' + receipt['sha256'][:12], 'retrieved_at': receipt.get('retrievedAt'),
             'retrieval_date': receipt.get('retrievedAt', '')[:10] or receipt.get('retrievalDate'),
             'description': 'Land use and cover reconstructed from historical military topographic maps. The published Vietnam Level 2 product is shown at 30 m resolution, with forests and brushwood grouped together.',
             'resolution': 'Author-provided 30 m Level 2 categorical product. Source map sheets have different dates and mapped detail.',
             'limitations': ['Dates describe intersecting map sheets and vary across the mosaic. A sheet date is not a per-pixel observation date.',
                             'Map georeferencing and automated classification introduce uncertainty. The product does not provide per-pixel confidence.',
                             'Vietnam Level 2 combines forest and brushwood. Historical and modern class definitions differ.',
                             'Transparent areas have no classification in the published raster. They must not be treated as a land-cover class.',
                             'This layer supports viewing and inspection. No land-change statistics are calculated from these different products.'],
             'processing_steps': ['Read the provider metadata, license and original categorical legend.',
                                  'Extracted only the published Vietnam Level 2 30 m raster member using verified ZIP byte ranges and CRC32.',
                                  'Retained the original ESRI:102028 raster and original legend with local SHA-256 checksums.',
                                  'Reprojected categorical labels to WGS84 using nearest-neighbour resampling and masked each selected territory.',
                                  'Created separate Web Mercator display images with nearest-neighbour labels and exact province masks.',
                                  'Matched nominal map-sheet footprints to each selected territory to report their date range.'],
             'code_url': CODE_URL, 'paper_url': PAPER_URL, 'provenancePath': relative(STATE),
             **overrides['pre2025'], 'territoryVariants': {'post2025': overrides['post2025']}}
    provenance = {'processingVersion': VERSION, 'preparedAt': now(), 'recordUrl': RECORD_URL,
                  'sourceRecordSHA256': sha(RAW / 'record.json'), 'sourceTitle': metadata['title'],
                  'publicationDate': metadata['publication_date'], 'sourceVersion': metadata.get('version'),
                  'license': 'CC BY 4.0', 'productReceipt': receipt, 'metadataReceipts': metadata_receipts,
                  'legendPath': relative(RAW / 'legend.csv'), 'legendSHA256': sha(RAW / 'legend.csv'),
                  'legendProviderMD5Verified': True, 'legendColorField': 'color_rgba',
                  'sourceClassification': 'Vietnam Level 2; original pixel 7 is grouped into pixel 6 (forest or brushwood).',
                  'sourceCodeUrl': CODE_URL, 'paperUrl': PAPER_URL, 'territories': modes}
    if STATE.exists():
        previous = json.loads(STATE.read_text())
        unchanged = (previous.get('processingVersion') == VERSION
                     and previous.get('productReceipt', {}).get('sha256') == receipt['sha256']
                     and all(previous.get('territories', {}).get(key, {}).get('analyticalSHA256') == mode['analyticalSHA256']
                             and previous.get('territories', {}).get(key, {}).get('displaySHA256') == mode['displaySHA256']
                             for key, mode in modes.items()))
        if unchanged and previous.get('checks'):
            provenance['checks'] = previous['checks']
    dump(STATE, provenance)
    manifest_path = DATA / 'manifest.json'
    manifest = json.loads(manifest_path.read_text())
    layers = [row for row in manifest['layers'] if row['id'] != LAYER_ID]
    position = next((i for i, row in enumerate(layers) if row['id'] == 'esa-worldcover'), len(layers))
    layers.insert(position, layer)
    manifest['layers'] = layers
    manifest['sources'] = [row for row in manifest.get('sources', []) if row['id'] != LAYER_ID] + [layer]
    manifest['generatedAt'] = now()
    dump(manifest_path, manifest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare-only', action='store_true')
    args = parser.parse_args()
    record, receipt, metadata_receipts = acquire(args.prepare_only)
    classes = source_classes()
    manifest = json.loads((DATA / 'manifest.json').read_text())
    modes, overrides = {}, {}
    profiles = {profile['id']: profile for profile in manifest['territories']}
    for territory in ('post2025', 'pre2025'):
        profile = profiles[territory]
        print(f"Preparing historical land use for {profile['id']}", flush=True)
        reference = modes.get('post2025') if territory == 'pre2025' else None
        modes[profile['id']], overrides[profile['id']] = prepare_mode(profile, classes, receipt, reference)
    register(record, receipt, metadata_receipts, classes, modes, overrides)
    print(json.dumps({'layerId': LAYER_ID, 'territories': {key: {'coveragePercent': value['coveragePercent'], 'mapYears': value['mapSheets']['yearRange'], 'classes': value['observedClassCodes']} for key, value in modes.items()}}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
