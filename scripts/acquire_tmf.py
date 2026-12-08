#!/usr/bin/env python3
"""Prepare the 2025 JRC TMF transition classes for both province profiles.

Analytical TIFFs retain native categorical pixels, masked by the selected
province. Web Mercator PNGs use nearest-neighbour sampling and the same boundary.
The official server ignores Range. A complete tile, a proven sufficient source
prefix, or an independently checked public COG mirror can supply native pixels.
Only data/manifests/jrc-tmf.json is published; catalogue registration is separate.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import struct
import tempfile
import xml.etree.ElementTree as ET

import certifi
import httpx
import numpy as np
from PIL import Image
from pyproj import Transformer
import rasterio
from rasterio.features import geometry_mask
from rasterio.transform import from_bounds
from rasterio.warp import reproject, Resampling
from rasterio.windows import Window, from_bounds as window_from_bounds
from shapely.geometry import mapping
from shapely.ops import transform

from reclip_current_boundaries import selected_province

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
RAW = DATA / 'raw/tmf'
PROCESSED = DATA / 'processed'
DERIVED = DATA / 'derived'
STATE = DATA / 'manifests/jrc-tmf.json'
SOURCE_PAGE = 'https://forobs.jrc.ec.europa.eu/TMF/data'
SOURCE_URL = ('https://ies-ows.jrc.ec.europa.eu/iforce/tmf_v1/download.py?'
              'type=tile&dataset=TransitionMap_MainClasses&lat=N20&lon=E100')
SOURCE_NAME = 'JRC_TMF_TransitionMap_MainClasses_v1_1982_2025_ASI_ID74_N20_E100.tif'
SOURCE_BYTES = 85248436
SOURCE = RAW / SOURCE_NAME
MIRROR_URL = 'https://data.source.coop/epoch/jrc-tmf/v1_2025/N20_E100/TransitionMap_MainClasses.tif'
MIRROR_STAC = 'https://data.source.coop/epoch/jrc-tmf/transition-map-main-classes/N20_E100/N20_E100.json'
MIRROR_README = 'https://source.coop/epoch/jrc-tmf/README.md'
METADATA = {
    'TransitionMap_MainClasses_v1.qml': 'https://forobs.jrc.ec.europa.eu/TMF/download?dataset=TransitionMap_MainClasses&output=qgis&type=symbology',
    'TMF_DataUsersGuide.pdf': 'https://forobs.jrc.ec.europa.eu/static/tmf/TMF_DataUsersGuide.pdf',
}
REVIEWED = {
    10: ('Undisturbed tropical moist forest', '#005000'),
    20: ('Degraded tropical moist forest', '#648723'),
    30: ('Tropical moist forest regrowth', '#d2fa3c'),
    41: ('Deforested Land - Forest converted to tree plantations', '#ffc894'),
    42: ('Deforested Land - Forest converted to water', '#00c896'),
    43: ('Deforested Land - Forest converted to other land cover', '#ffe664'),
    50: ('Ongoing deforestation or degradation (2023-2025)', '#fa8c0a'),
    60: ('Permanent and seasonal water', '#0046a0'),
    70: ('Other land cover (including afforestation)', '#ffffff'),
}


def now():
    return datetime.now(timezone.utc).isoformat()


def relative(path):
    return str(Path(path).relative_to(ROOT))


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':')))
    temporary.replace(path)


def palette_from_qml():
    qml = ET.parse(RAW / 'TransitionMap_MainClasses_v1.qml')
    ramps = [element for element in qml.iter('colorrampshader')
             if element.get('colorRampType') == 'EXACT']
    if len(ramps) != 1:
        raise ValueError('Expected the official exact-value TMF class legend.')
    palette = {}
    for element in ramps[0].iter('item'):
        value = int(element.attrib['value'])
        label = re.sub(r'^\s*\d+\.\s*', '', element.attrib['label']).strip()
        palette[value] = {'value': value, 'label': label,
                          'sourceLabel': label, 'color': element.attrib['color'].lower()}
    if {value: (item['label'], item['color']) for value, item in palette.items()} != REVIEWED:
        raise ValueError('The official TMF exact-value legend differs from the reviewed 2025 nine-class legend.')
    return palette


def metadata(offline):
    receipts = {}
    with httpx.Client(timeout=60, follow_redirects=True) as client:
        for name, url in METADATA.items():
            path = RAW / name
            receipt_path = path.with_name(path.name + '.receipt.json')
            if not path.exists():
                if offline:
                    raise ValueError('Official metadata unavailable locally: ' + name)
                response = client.get(url)
                response.raise_for_status()
                path.write_bytes(response.content)
                receipt = {'url': url, 'resolvedUrl': str(response.url), 'retrievedAt': now(),
                           'bytes': len(response.content), 'sha256': sha(path)}
            elif receipt_path.exists():
                receipt = json.loads(receipt_path.read_text())
                if receipt.get('sha256') != sha(path) or receipt.get('url') != url:
                    raise ValueError('Archived official metadata does not match its receipt: ' + name)
            else:
                receipt = {'url': url, 'resolvedUrl': url, 'receiptCreatedAt': now(),
                           'acquisition': 'Previously downloaded official metadata; receipt records the retained local archive.',
                           'bytes': path.stat().st_size, 'sha256': sha(path)}
            dump(receipt_path, receipt)
            receipts[name] = receipt
    return receipts


def native_block_extent(path, profiles):
    """Prove every encoded TIFF block needed for both windows is present.

    This BigTIFF's IFD and full tile tables precede its compressed image data.
    Never rely on a partial TIFF reader silently supplying zero for missing data.
    """
    type_sizes = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2,
                  9: 4, 10: 8, 11: 4, 12: 8, 16: 8, 17: 8, 18: 8}
    with Path(path).open('rb') as stream:
        if stream.read(8) != b'II+\x00\x08\x00\x00\x00':
            raise ValueError('Expected the reviewed little-endian BigTIFF source.')
        ifd = struct.unpack('<Q', stream.read(8))[0]
        stream.seek(ifd)
        count = struct.unpack('<Q', stream.read(8))[0]
        entries = [struct.unpack('<HHQQ', stream.read(20)) for _ in range(count)]
        if struct.unpack('<Q', stream.read(8))[0] != 0:
            raise ValueError('Unexpected additional source TIFF images.')
        tags = {tag: (kind, number, value) for tag, kind, number, value in entries}
        metadata_end = ifd + 8 + count * 20 + 8
        for tag, kind, number, value in entries:
            size = type_sizes[kind] * number
            if size > 8:
                metadata_end = max(metadata_end, value + size)
        if tags[324][:2] != (16, 21170) or tags[325][:2] != (4, 21170):
            raise ValueError('Unexpected source BigTIFF tile tables.')
        stream.seek(tags[324][2])
        offsets = struct.unpack('<' + 'Q' * tags[324][1], stream.read(8 * tags[324][1]))
        stream.seek(tags[325][2])
        sizes = struct.unpack('<' + 'I' * tags[325][1], stream.read(4 * tags[325][1]))
    required = set()
    windows = {}
    with rasterio.open(path) as source:
        tile_width, tile_height = tags[322][2], tags[323][2]
        columns = math.ceil(source.width / tile_width)
        for era, profile in profiles.items():
            province, _ = selected_province(profile)
            raw = window_from_bounds(*province.bounds, source.transform)
            left, top = math.floor(raw.col_off), math.floor(raw.row_off)
            right, bottom = math.ceil(raw.col_off + raw.width), math.ceil(raw.row_off + raw.height)
            windows[era] = [left, top, right - left, bottom - top]
            for tile_row in range(top // tile_height, (bottom - 1) // tile_height + 1):
                for tile_col in range(left // tile_width, (right - 1) // tile_width + 1):
                    required.add(tile_row * columns + tile_col)
    block_end = max(offsets[index] + sizes[index] for index in required)
    return {'requiredPrefixBytes': max(metadata_end, block_end), 'requiredEncodedBlocks': len(required),
            'sourceWindows': windows, 'metadataByteEnd': metadata_end,
            'blockProof': 'All compressed TIFF blocks intersecting both complete province bounding windows have byte offset + byte count within the retained source prefix. Full native window reads are additionally verified.'}


def retained_source(profiles, allow_prefix, prefix_source=None):
    """Select a complete tile or an explicitly scoped, complete-block prefix."""
    staged = RAW / (SOURCE_NAME + '.download')
    if not SOURCE.exists() and staged.exists() and staged.stat().st_size == SOURCE_BYTES:
        staged.replace(SOURCE)
    if SOURCE.exists():
        return SOURCE, None
    if not allow_prefix:
        return None, None
    prefix = RAW / (SOURCE_NAME + '.verified-prefix.tif')
    candidates = [path for path in (prefix, prefix_source, staged, RAW / (SOURCE_NAME + '.part'))
                  if path is not None
                  if path.exists() and path.stat().st_size >= 300000]
    for path in candidates:
        proof = native_block_extent(path, profiles)
        length = proof['requiredPrefixBytes']
        if path.stat().st_size < length:
            continue
        if path != prefix:
            temporary = prefix.with_name(prefix.name + '.tmp')
            with path.open('rb') as source, temporary.open('wb') as destination:
                remaining = length
                while remaining:
                    block = source.read(min(remaining, 1024 * 1024))
                    if not block:
                        raise ValueError('Source prefix changed during archival.')
                    destination.write(block)
                    remaining -= len(block)
            temporary.replace(prefix)
        if prefix.stat().st_size != length:
            raise ValueError('Source prefix has an unexpected retained byte length.')
        return prefix, proof
    return None, None


def acquire_source(offline, profiles, allow_prefix=False, prefix_source=None):
    source_path, block_proof = retained_source(profiles, allow_prefix, prefix_source)
    staged = RAW / (SOURCE_NAME + '.download')
    if source_path is None:
        if offline:
            raise ValueError('Neither a complete tile nor a verified complete-block prefix is available yet.')
        if staged.exists() and staged.stat().st_size:
            raise ValueError('A source download is already staged. Finish it before preparing; partial tiles are not accepted.')
        print('Downloading the complete official TMF 2025 tile (85,248,436 bytes).', flush=True)
        timeout = httpx.Timeout(connect=40, read=180, write=40, pool=40)
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            with client.stream('GET', SOURCE_URL) as response:
                response.raise_for_status()
                if int(response.headers.get('content-length', 0)) != SOURCE_BYTES:
                    raise ValueError('The provider tile version/size differs from the reviewed 2025 source.')
                disposition = response.headers.get('content-disposition', '')
                if SOURCE_NAME not in disposition:
                    raise ValueError('The provider returned an unexpected TMF tile filename.')
                with staged.open('wb') as destination:
                    count, milestone = 0, 0
                    for chunk in response.iter_bytes(1024 * 1024):
                        count += len(chunk)
                        if count > SOURCE_BYTES:
                            raise ValueError('Source transfer exceeds the verified tile size.')
                        destination.write(chunk)
                        if count // (8 * 1024 * 1024) > milestone:
                            milestone = count // (8 * 1024 * 1024)
                            print(f'Archived {count:,} source bytes.', flush=True)
                if count != SOURCE_BYTES:
                    raise ValueError('Incomplete official TMF source transfer.')
        staged.replace(SOURCE)
        source_path = SOURCE
    if block_proof is None and source_path.stat().st_size != SOURCE_BYTES:
        raise ValueError('The retained TMF source is not the complete reviewed official tile.')
    receipt_path = source_path.with_name(source_path.name + '.receipt.json')
    source_sha = sha(source_path)
    if receipt_path.exists():
        receipt = json.loads(receipt_path.read_text())
        if receipt.get('sha256') != source_sha:
            raise ValueError('The archived official TMF source differs from its checksum receipt.')
        return source_path, receipt
    with rasterio.open(source_path) as source:
        if source.count != 1 or source.dtypes != ('uint8',) or source.crs != rasterio.crs.CRS.from_epsg(4326):
            raise ValueError('Unexpected native TMF tile schema.')
        if source.shape != (37368, 37107) or source.scales != (1.0,) or source.offsets != (0.0,):
            raise ValueError('Unexpected native TMF tile shape, scaling or offsets.')
        try:
            native_colors = {str(key): list(color) for key, color in source.colormap(1).items()}
        except ValueError:
            native_colors = None
        receipt = {'url': SOURCE_URL, 'resolvedUrl': SOURCE_URL, 'sourceFilename': SOURCE_NAME,
                   'receiptCreatedAt': now(), 'bytes': source_path.stat().st_size, 'sourceResponseBytes': SOURCE_BYTES,
                   'sha256': source_sha, 'wholeTileChecksumVerified': block_proof is None,
                   'checksumScope': 'Complete retained official response; no publisher checksum supplied.' if block_proof is None else
                                    'Only the explicitly retained source byte prefix, not the whole provider tile. Every encoded block needed by both native regional windows is present.',
                   'acquisition': 'Complete official BigTIFF retained.' if block_proof is None else
                                  'The official endpoint ignores Range. Retained its exact initial byte prefix after independently proving it contains complete metadata and every encoded block for both native province windows; no missing blocks are read.',
                   'sourceShape': list(source.shape), 'sourceBounds': list(source.bounds),
                   'sourceCrs': source.crs.to_string(), 'sourceResolution': list(source.res),
                   'sourceNoDataTag': source.nodata, 'sourceScale': source.scales[0], 'sourceOffset': source.offsets[0],
                   'sourceColormap': native_colors, 'semanticNoData': 0,
                   'semanticNoDataBasis': 'The official exact-value QGIS legend documents only 10,20,30,41,42,43,50,60,70. Source value 0 is unclassified/outside the mapped domain, not Other land cover; native TIFF has no nodata tag.',
                   'archivePath': relative(source_path), 'nativeBlockProof': block_proof,
                   'period': '1990–2025', 'baselinePeriod': '1982–1989',
                   'version': 'JRC TMF TransitionMap_MainClasses v1 1982_2025 ASI ID74 N20 E100'}
    dump(receipt_path, receipt)
    return source_path, receipt


def acquire_mirror(profiles, palette, offline):
    """Retain a native window from the published, independently checked COG."""
    output = RAW / 'mirror-quang-tri-native-window.tif'
    receipt_path = output.with_suffix('.receipt.json')
    verification_path = RAW / 'mirror-native-verification.json'
    if output.exists() and receipt_path.exists():
        receipt = json.loads(receipt_path.read_text())
        if receipt.get('sha256') != sha(output) or receipt.get('url') != MIRROR_URL:
            raise ValueError('The native mirror window no longer matches its receipt.')
        return output, receipt
    if offline:
        raise ValueError('A verified native mirror window is not archived locally.')
    if not verification_path.exists():
        verify_mirror(profiles)
    verification = json.loads(verification_path.read_text())
    official_prefix = ROOT / verification['officialPrefixPath']
    if (verification.get('mirrorUrl') != MIRROR_URL or not verification.get('mirrorNativeGridEqualsOfficial')
            or verification.get('nativePixelsCompared', 0) < 1000000
            or verification.get('officialPrefixSHA256') != sha(official_prefix)):
        raise ValueError('The mirror native-pixel verification does not match the archived official source.')
    with httpx.Client(timeout=60, follow_redirects=True) as client:
        stac_response = client.get(MIRROR_STAC)
        stac_response.raise_for_status()
        stac = stac_response.json()
        if stac['assets']['data']['href'] != MIRROR_URL:
            raise ValueError('Published mirror STAC points to an unexpected asset.')
        (RAW / 'mirror-stac-item.json').write_bytes(stac_response.content)
        response = client.head(MIRROR_URL)
        response.raise_for_status()
        if response.headers.get('accept-ranges') != 'bytes':
            raise ValueError('The published TMF mirror no longer supports native range windows.')
        headers = {key: response.headers.get(key) for key in ('content-length', 'etag', 'last-modified')}
    provinces = [selected_province(profile)[0] for profile in profiles.values()]
    bounds = [min(p.bounds[0] for p in provinces), min(p.bounds[1] for p in provinces),
              max(p.bounds[2] for p in provinces), max(p.bounds[3] for p in provinces)]
    print('Reading verified original-grid TMF window from published Epoch / Source Cooperative mirror.', flush=True)
    local_source, byte_receipt = mirror_block_window(bounds, headers)
    with rasterio.open(local_source) as source:
        if (source.crs != rasterio.crs.CRS.from_epsg(4326) or source.count != 1 or source.dtypes != ('uint8',)
                or source.shape != (37368, 37107) or source.scales != (1.0,) or source.offsets != (0.0,)):
            raise ValueError('Unexpected native mirror raster schema.')
        official_grid = rasterio.Affine(.00026949458523585647, 0, 100.00000827054308,
                                        0, -.00026949458523585647, 20.070339740855175)
        if source.transform != official_grid:
            raise ValueError('The mirror grid differs from the independently inspected official tile.')
        raw = window_from_bounds(*bounds, source.transform)
        left, top = math.floor(raw.col_off), math.floor(raw.row_off)
        right, bottom = math.ceil(raw.col_off + raw.width), math.ceil(raw.row_off + raw.height)
        window = Window(left, top, right - left, bottom - top)
        values = source.read(1, window=window)
        grid = source.window_transform(window)
        if not np.isin(values, [0, *palette]).all():
            raise ValueError('The published mirror has undocumented native class values.')
        try:
            colors = {str(value): list(color) for value, color in source.colormap(1).items()}
        except ValueError:
            colors = None
        receipt = {'url': MIRROR_URL, 'officialSourceUrl': SOURCE_URL, 'sourcePage': SOURCE_PAGE,
                   'sourceFilename': SOURCE_NAME, 'mirrorPublisher': 'Epoch / Source Cooperative',
                   'mirrorReadmeUrl': MIRROR_README, 'mirrorStacUrl': MIRROR_STAC,
                   'mirrorStacPath': relative(RAW / 'mirror-stac-item.json'),
                   'mirrorStacSHA256': sha(RAW / 'mirror-stac-item.json'),
                   'retrievedAt': now(), **headers, 'wholeTileChecksumVerified': False,
                   'checksumScope': 'Retained native regional window, not the full source or mirror tile.',
                   'acquisition': 'Native aligned pixels read by HTTP byte ranges from the publicly documented third-party COG mirror. Exact native grid and 24 original 256×256 blocks independently match retained official JRC bytes; whole-tile pixel identity was not exhaustively verified.',
                   'sourceShape': list(source.shape), 'sourceBounds': list(source.bounds),
                   'sourceCrs': source.crs.to_string(), 'sourceResolution': list(source.res),
                   'sourceNoDataTag': source.nodata, 'sourceColormap': colors,
                   'semanticNoData': 0,
                   'semanticNoDataBasis': 'Source has no nodata tag. Official exact-value QGIS legend documents 10,20,30,41,42,43,50,60,70 only. Zero is unclassified, distinct from valid Other land cover (70).',
                   'sourceScale': source.scales[0], 'sourceOffset': source.offsets[0],
                   'sourceWindow': [int(window.col_off), int(window.row_off), int(window.width), int(window.height)],
                   'encodedBlockAcquisition': byte_receipt,
                   'nativeGridResampled': False, 'period': '1990–2025', 'baselinePeriod': '1982–1989',
                   'nativeMirrorVerificationPath': relative(verification_path),
                   'nativeMirrorVerificationSHA256': sha(verification_path),
                   'nativePixelsComparedToOfficial': verification['nativePixelsCompared'],
                   'archivePath': relative(output), 'version': 'JRC TMF v1 2025 · native COG mirror'}
    write_raster(output, values, grid, palette)
    local_source.unlink()
    receipt.update({'sha256': sha(output), 'bytes': output.stat().st_size, 'shape': list(values.shape),
                    'nativeTransform': list(grid)[:6], 'receiptCreatedAt': now()})
    dump(receipt_path, receipt)
    return output, receipt


def mirror_block_window(bounds, headers):
    """Decode only verified, complete native encoded blocks from local bytes.

    Coalescing adjacent TIFF tile ranges avoids short multi-range reads from the
    HTTP gateway. Sparse holes exist only in unused image blocks of a temporary
    file; every native block intersecting the selected bounding window is fetched
    and proved present before GDAL opens that window. No sparse file is published.
    """
    descriptor, name = tempfile.mkstemp(prefix='renew-tmf-mirror-', suffix='.tif', dir='/private/tmp')
    import os
    os.close(descriptor)
    path = Path(name)
    timeout = httpx.Timeout(connect=30, read=90, write=30, pool=30)
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        def fetch(start, end):
            expected = end - start + 1
            last_error = None
            for attempt in range(3):
                try:
                    requested = {'Range': f'bytes={start}-{end}', 'Accept-Encoding': 'identity'}
                    if headers.get('etag'):
                        requested['If-Match'] = headers['etag']
                    response = client.get(MIRROR_URL, headers=requested)
                    response.raise_for_status()
                    if (response.status_code != 206 or len(response.content) != expected
                            or response.headers.get('content-range') != f'bytes {start}-{end}/{headers["content-length"]}'
                            or response.headers.get('etag') != headers.get('etag')):
                        raise ValueError('Incomplete or changed COG byte-range response.')
                    return start, response.content, {'range': [start, end], 'bytes': expected,
                                                     'sha256': hashlib.sha256(response.content).hexdigest(), 'status': 206}
                except (httpx.HTTPError, ValueError) as error:
                    last_error = error
            raise ValueError(f'Unable to acquire a complete native COG range {start}–{end}.') from last_error

        _, header, header_receipt = fetch(0, 1048575)
        if header[:4] != b'II*\x00':
            raise ValueError('Expected the published classic little-endian COG structure.')
        ifd = struct.unpack_from('<I', header, 4)[0]
        count = struct.unpack_from('<H', header, ifd)[0]
        tags = {tag: (kind, number, value)
                for tag, kind, number, value in [struct.unpack_from('<HHII', header, ifd + 2 + index * 12)
                                                 for index in range(count)]}
        if tags[324][:2] != (4, 5329) or tags[325][:2] != (4, 5329):
            raise ValueError('Unexpected native COG block layout.')
        offsets = struct.unpack_from('<' + 'I' * tags[324][1], header, tags[324][2])
        sizes = struct.unpack_from('<' + 'I' * tags[325][1], header, tags[325][2])
        with path.open('wb') as stream:
            stream.write(header)
            stream.truncate(int(headers['content-length']))
        with rasterio.open(path) as metadata_source:
            raw = window_from_bounds(*bounds, metadata_source.transform)
            left, top = math.floor(raw.col_off), math.floor(raw.row_off)
            right, bottom = math.ceil(raw.col_off + raw.width), math.ceil(raw.row_off + raw.height)
            columns = math.ceil(metadata_source.width / 512)
        indices = [row * columns + col for row in range(top // 512, (bottom - 1) // 512 + 1)
                   for col in range(left // 512, (right - 1) // 512 + 1)]
        # Include COG block leaders/trailers; merge adjacent blocks within a row.
        ranges = []
        for index in sorted(indices, key=lambda item: offsets[item]):
            start, end = offsets[index] - 4, offsets[index] + sizes[index] + 3
            if ranges and start <= ranges[-1][1] + 16:
                ranges[-1][1] = max(end, ranges[-1][1])
            else:
                ranges.append([start, end])
        receipts = []
        try:
            with ThreadPoolExecutor(max_workers=4) as executor:
                futures = [executor.submit(fetch, start, end) for start, end in ranges]
                with path.open('r+b') as stream:
                    for future in as_completed(futures):
                        start, data, receipt = future.result()
                        stream.seek(start)
                        stream.write(data)
                        receipts.append(receipt)
                        print(f'Archived complete native COG ranges: {len(receipts)}/{len(ranges)}', flush=True)
            if any(not any(start <= offsets[index] and end >= offsets[index] + sizes[index] - 1
                           for start, end in ranges) for index in indices):
                raise ValueError('Not every required native encoded block has a complete verified range.')
        except Exception:
            path.unlink(missing_ok=True)
            raise
    return path, {'sourceUrl': MIRROR_URL, 'method': 'Verified HTTP single byte ranges coalescing adjacent native blocks; decoded locally after every range was complete.',
                  'headers': headers, 'metadataRange': header_receipt,
                  'nativeEncodedBlocks': len(indices), 'nativeCompressedBytes': sum(sizes[index] for index in indices),
                  'nativeWindow': [left, top, right - left, bottom - top],
                  'ranges': sorted(receipts, key=lambda row: row['range'][0]),
                  'checks': {'allResponses206': True, 'allContentRangesExact': True,
                             'allByteCountsExact': True, 'allEtagsMatch': True,
                             'allRequiredNativeBlocksPresentBeforeDecoding': True,
                             'noSparseSourcePublished': True}}


def verify_mirror(profiles):
    """Independently compare native blocks present in retained official bytes."""
    candidates = [path for path in (SOURCE, RAW / (SOURCE_NAME + '.part'), RAW / (SOURCE_NAME + '.download'))
                  if path.exists() and path.stat().st_size >= 300000]
    if not candidates:
        raise ValueError('Retain official source bytes before checking the third-party COG mirror.')
    # Prefer a stable retained archive over an in-progress transfer.
    original = candidates[0]
    proof = native_block_extent(original, profiles)
    with original.open('rb') as stream:
        stream.seek(16)
        count = struct.unpack('<Q', stream.read(8))[0]
        tags = {tag: (kind, number, value)
                for tag, kind, number, value in [struct.unpack('<HHQQ', stream.read(20)) for _ in range(count)]}
        stream.seek(tags[324][2])
        offsets = struct.unpack('<' + 'Q' * tags[324][1], stream.read(8 * tags[324][1]))
        stream.seek(tags[325][2])
        sizes = struct.unpack('<' + 'I' * tags[325][1], stream.read(4 * tags[325][1]))
    environment = {'GDAL_DISABLE_READDIR_ON_OPEN': 'EMPTY_DIR', 'CPL_VSIL_CURL_ALLOWED_EXTENSIONS': '.tif',
                   'GDAL_HTTP_TIMEOUT': '60', 'GDAL_HTTP_MAX_RETRY': '2', 'GDAL_CURL_CA_BUNDLE': certifi.where(),
                   'VSI_CACHE': True, 'VSI_CACHE_SIZE': 64 * 1024 * 1024}
    with rasterio.open(original) as official:
        columns = math.ceil(official.width / 256)
        left, top, width, height = proof['sourceWindows']['post2025']
        available = [row * columns + col
                     for row in range(top // 256, (top + height - 1) // 256 + 1)
                     for col in range(left // 256, (left + width - 1) // 256 + 1)
                     if offsets[row * columns + col] + sizes[row * columns + col] <= original.stat().st_size]
        if len(available) < 24:
            raise ValueError('Retained official bytes contain fewer than 24 complete regional blocks for independent comparison.')
        sampled = [available[index] for index in np.linspace(0, len(available) - 1, 24, dtype=int)]
        with rasterio.Env(**environment), rasterio.open('/vsicurl/' + MIRROR_URL) as mirror:
            if (mirror.shape != official.shape or mirror.transform != official.transform or mirror.crs != official.crs
                    or mirror.count != official.count or mirror.dtypes != official.dtypes):
                raise ValueError('The third-party mirror does not retain the official native grid/schema.')
            blocks = []
            for index in sampled:
                row, col = divmod(index, columns)
                window = Window(col * 256, row * 256, 256, 256)
                native = official.read(1, window=window)
                candidate = mirror.read(1, window=window)
                if not np.array_equal(native, candidate):
                    raise ValueError('The mirror has a pixel value different from the independently read official block.')
                blocks.append({'window': [col * 256, row * 256, 256, 256],
                               'sha256': hashlib.sha256(native.tobytes()).hexdigest(),
                               'observedValues': [int(value) for value in np.unique(native)]})
            receipt = {'mirrorUrl': MIRROR_URL, 'officialSourceUrl': SOURCE_URL, 'verifiedAt': now(),
                       'mirrorNativeGridEqualsOfficial': True, 'mirrorSourceNoDataTag': mirror.nodata,
                       'officialPrefixPath': relative(original), 'officialPrefixBytes': original.stat().st_size,
                       'officialPrefixSHA256': sha(original),
                       'comparisonScope': '24 complete native 256×256 blocks present in the official response, sampled across the available part of the selected province bounding window; not a whole-tile equality proof.',
                       'nativeBlocks': blocks, 'nativePixelsCompared': 24 * 256 * 256}
    dump(RAW / 'mirror-native-verification.json', receipt)
    return receipt


def write_raster(path, labels, grid, palette):
    temporary = path.with_name(path.stem + '.tmp.tif')
    with rasterio.open(temporary, 'w', driver='GTiff', height=labels.shape[0], width=labels.shape[1],
                       count=1, dtype='uint8', crs='EPSG:4326', transform=grid, nodata=0,
                       tiled=True, blockxsize=512, blockysize=512, compress='deflate') as destination:
        destination.write(labels, 1)
        destination.write_colormap(1, {value: tuple(int(item['color'][i:i + 2], 16) for i in (1, 3, 5)) + (255,)
                                      for value, item in palette.items()})
        destination.update_tags(SOURCE=SOURCE_NAME, SOURCE_PERIOD='1990–2025', BASELINE_PERIOD='1982–1989',
                                CLASSIFICATION='JRC TMF official nine main transition classes',
                                NODATA_POLICY='0=unclassified or outside province; 70=valid Other land cover')
    temporary.replace(path)


def prepare_mode(profile, palette, source_path, source_receipt, maximum_dimension):
    province, boundary_path = selected_province(profile)
    raster = PROCESSED / f'jrc-tmf-{profile["id"]}.tif'
    image = DERIVED / f'jrc-tmf-{profile["id"]}.png'
    with rasterio.open(source_path) as source:
        if not (source.bounds.left <= province.bounds[0] and source.bounds.bottom <= province.bounds[1]
                and source.bounds.right >= province.bounds[2] and source.bounds.top >= province.bounds[3]):
            raise ValueError('The official source tile does not cover the registered province.')
        raw = window_from_bounds(*province.bounds, source.transform)
        col, row = math.floor(raw.col_off), math.floor(raw.row_off)
        right, bottom = math.ceil(raw.col_off + raw.width), math.ceil(raw.row_off + raw.height)
        window = Window(col, row, right - col, bottom - row)
        original = source.read(1, window=window)
        grid = source.window_transform(window)
        if not np.isin(original, [0, *palette]).all():
            raise ValueError('Native TMF source window contains undocumented class values.')
        probes = 0
        for local_row, local_col in zip(np.linspace(0, original.shape[0] - 1, 32, dtype=int),
                                        np.linspace(0, original.shape[1] - 1, 32, dtype=int)):
            value = source.read(1, window=Window(col + int(local_col), row + int(local_row), 1, 1))[0, 0]
            if value != original[local_row, local_col]:
                raise ValueError('A source-aligned native TMF pixel probe did not match.')
            probes += 1
    inside = geometry_mask([mapping(province)], original.shape, grid, invert=True, all_touched=False)
    values = original.copy()
    values[~inside] = 0
    valid = inside & np.isin(values, list(palette))
    missing = int((inside & ~valid).sum())
    if not valid.any() or not np.array_equal(original[inside], values[inside]):
        raise ValueError('Province masking altered an original native TMF pixel.')
    write_raster(raster, values, grid, palette)
    with rasterio.open(raster) as check:
        if check.nodata != 0 or check.transform != grid or not np.array_equal(check.read(1), values):
            raise ValueError('The canonical native TMF archive did not preserve its categorical values.')
    project = Transformer.from_crs(4326, 3857, always_xy=True)
    inverse = Transformer.from_crs(3857, 4326, always_xy=True)
    projected = transform(project.transform, province)
    left, bottom, right, top = projected.bounds
    scale = maximum_dimension / max(right - left, top - bottom)
    width, height = max(1, round((right - left) * scale)), max(1, round((top - bottom) * scale))
    display_grid = from_bounds(left, bottom, right, top, width, height)
    labels = np.zeros((height, width), dtype='uint8')
    reproject(values, labels, src_transform=grid, src_crs='EPSG:4326', dst_transform=display_grid,
              dst_crs='EPSG:3857', src_nodata=0, dst_nodata=0, resampling=Resampling.nearest)
    display_inside = geometry_mask([mapping(projected)], labels.shape, display_grid, invert=True, all_touched=False)
    rgba = np.zeros((*labels.shape, 4), dtype='uint8')
    for value, item in palette.items():
        rgba[display_inside & (labels == value)] = [*[int(item['color'][i:i + 2], 16) for i in (1, 3, 5)], 255]
    if np.any(rgba[~display_inside, 3]) or np.any(rgba[labels == 0, 3]):
        raise ValueError('TMF display is not transparent outside the province or over unclassified pixels.')
    if np.any(rgba[display_inside & (labels == 70), 3] != 255):
        raise ValueError('Other land cover was incorrectly treated as nodata.')
    temporary = image.with_name(image.name + '.tmp')
    Image.fromarray(rgba).save(temporary, format='PNG', optimize=True)
    temporary.replace(image)
    corners = [list(inverse.transform(left, top)), list(inverse.transform(right, top)),
               list(inverse.transform(right, bottom)), list(inverse.transform(left, bottom))]
    boundary_sha = sha(boundary_path)
    native_sha = sha(raster)
    image_sha = sha(image)
    clip = {'status': 'ready', 'type': 'province-boundary', 'boundaryName': profile['name'],
            'boundaryId': profile.get('boundaryId', profile['id']), 'boundaryPath': profile['boundaryPath'],
            'boundaryUrl': profile['boundaryUrl'], 'boundaryYear': profile.get('geometryYear', profile['label']),
            'geometrySHA256': boundary_sha, 'attribution': profile.get('attribution'),
            'rawSourceSHA256': source_receipt['sha256'], 'displaySHA256': image_sha,
            'displayCRS': 'EPSG:3857', 'resampling': 'nearest'}
    coverage = {'status': 'limited' if missing else 'full',
                'message': 'The source tile covers this province. Some pixels have no TMF class and remain transparent; they are excluded from class percentages.' if missing else
                           'The source has a valid class across the selected province. Other land cover is a valid class, including areas outside tropical moist forest.'}
    override = {'acquisition': 'ready', 'rasterPath': relative(raster), 'inspectionRasterPath': relative(raster),
                'canonicalPath': relative(raster), 'checksum': native_sha, 'version': 'jrc-tmf-2025-' + native_sha[:12],
                'imageUrl': '/api/data/' + image.name, 'imageCoordinates': corners, 'rasterCoordinates': corners,
                'bounds': [corners[0][0], corners[2][1], corners[2][0], corners[0][1]],
                'render': {'type': 'image', 'url': '/api/data/' + image.name, 'coordinates': corners},
                'displayClip': clip, 'displayMetadata': {'displayCRS': 'EPSG:3857', 'displayShape': [height, width],
                                                       'displayTransform': list(display_grid)[:6], 'displaySHA256': image_sha,
                                                       'resampling': 'nearest', 'noDataAlpha': 0, 'otherLandIsValid': True},
                'territoryCoverage': coverage, 'coverage': 'partial' if missing else 'full'}
    report = {'boundaryPath': profile['boundaryPath'], 'boundarySHA256': boundary_sha,
              'nativePath': relative(raster), 'nativeSHA256': native_sha, 'nativeTransform': list(grid)[:6],
              'nativeShape': list(values.shape), 'nativeSourceWindow': [int(window.col_off), int(window.row_off), int(window.width), int(window.height)],
              'displayPath': relative(image), 'displaySHA256': image_sha, 'displayShape': [height, width],
              'displayTransform': list(display_grid)[:6], 'insideProvincePixels': int(inside.sum()),
              'validPixels': int(valid.sum()), 'noDataPixelsInside': missing,
              'validPixelCoveragePercent': 100 * int(valid.sum()) / int(inside.sum()),
              'nativeClassCounts': {str(value): int((inside & (values == value)).sum()) for value in palette},
              'observedValues': [int(value) for value in np.unique(original[inside])],
              'maskPolicy': {'geometry': profile['boundaryPath'], 'allTouched': False,
                             'pixelRule': 'Pixel centre inside selected registered province and official exact class value',
                             'outsideProvinceValue': 0, 'outsideProvinceAlpha': 0, 'unclassifiedAlpha': 0},
              'checks': {'sourceRectangleCoversProvince': True, 'canonicalOriginalValuesPreserved': True,
                         'nativeSourcePixelProbesVerified': probes, 'documentedClassesOnly': True,
                         'otherLand70ValidDistinctFromNoData': True, 'displayExteriorTransparent': True,
                         'displayNoDataTransparent': True}}
    return override, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare-only', action='store_true', help='Prepare from a complete local official tile; no network access.')
    parser.add_argument('--allow-verified-prefix', action='store_true',
                        help='Allow an explicitly documented source prefix only after proving all compressed blocks for both native windows are present.')
    parser.add_argument('--prefix-source', type=Path,
                        help='A separately staged official response in temporary storage; archive only its verified sufficient prefix.')
    parser.add_argument('--use-verified-mirror', action='store_true',
                        help='Use the documented third-party COG after independent official-grid and source-block equality checks.')
    parser.add_argument('--maximum-dimension', type=int, default=2400)
    args = parser.parse_args()
    if not 256 <= args.maximum_dimension <= 6000:
        parser.error('--maximum-dimension must be between 256 and 6000.')
    for directory in (RAW, PROCESSED, DERIVED):
        directory.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((DATA / 'manifest.json').read_text())
    profiles = {profile['id']: profile for profile in manifest['territories']}
    if set(profiles) != {'pre2025', 'post2025'}:
        raise ValueError('Both reviewed Quảng Trị territory profiles must be registered.')
    metadata_receipts = metadata(args.prepare_only)
    palette = palette_from_qml()
    if args.prefix_source is not None and not args.allow_verified_prefix:
        parser.error('--prefix-source requires --allow-verified-prefix.')
    if args.use_verified_mirror:
        source_path, source_receipt = acquire_mirror(profiles, palette, args.prepare_only)
    else:
        source_path, source_receipt = acquire_source(args.prepare_only, profiles, args.allow_verified_prefix, args.prefix_source)
    variants, reports = {}, {}
    for era in ('pre2025', 'post2025'):
        print('Preparing native TMF classes: ' + era, flush=True)
        variants[era], reports[era] = prepare_mode(profiles[era], palette, source_path, source_receipt, args.maximum_dimension)
    limitations = [
        'This product tracks tropical moist forest histories. It is not a map of all forests, all tree cover, farming or land use.',
        'Undisturbed means no disturbance was detected in the observed Landsat record. It does not prove a forest is primary or intact.',
        'The 1990–2025 change record uses a 1982–1989 baseline. The provider filename therefore starts with 1982.',
        'Changes first detected in 2023–2025 are grouped as ongoing degradation or deforestation because a permanent conversion is not yet certain. Recent years may be revised.',
        'Forest regrowth requires at least three years of persistent forest after conversion; plantations have a separate conversion class.',
        'Other land cover (70) is valid data. It includes land outside the moist-forest domain and afforestation; it does not mean deforestation.',
        'Source zero has no documented class in the official legend. It is shown as no classification, excluded from class percentages, and is distinct from Other land cover.',
        'A map association cannot establish that war, clearance or another event caused a later forest change. Class definitions differ from WorldCover and historical land-use maps.',
    ]
    if source_receipt.get('mirrorPublisher'):
        limitations.append('Native pixels were acquired from the published Epoch / Source Cooperative COG mirror. Its grid and 1,572,864 native pixels were independently checked against official JRC bytes; full-tile pixel equality was not exhaustively checked. The source and mirror are recorded in provenance.')
    layer = {'id': 'jrc-tropical-moist-forest', 'name': 'Moist forest change · 1990–2025',
             'cluster': 'Land', 'importance': 2, 'catalogue_access': 'Public', 'catalogue_confidence': 'Documented',
             'access': 'public', 'suggested_resource_kind': 'dataset_candidate', 'type': 'raster',
             'dataNature': 'classified', 'rasterKind': 'categorical', 'classField': 'value',
             'capabilities': {'canRender': True, 'canInspect': True, 'canAnalyze': False},
             'defaultVisible': False, 'defaultOpacity': .85, 'nodata': 0, 'crs': 'EPSG:4326',
             'source_url': SOURCE_PAGE, 'raw_asset_url': SOURCE_URL,
             'mirror_asset_url': MIRROR_URL if source_receipt.get('mirrorPublisher') else None,
             'publisher': 'European Commission Joint Research Centre',
             'license': 'Copernicus data: free of charge, without restriction of use; acknowledgement required',
             'attribution': 'Source: EC JRC · Tropical Moist Forest, 1990–2025',
             'description': 'Where tropical moist forest stayed undisturbed, was degraded, regrew or changed to another cover between 1990 and 2025.',
             'observation_period': '1990–2025', 'baseline_period': '1982–1989',
             'availableYears': list(range(1990, 2026)), 'release_version': 'JRC TMF main transition classes v1 · 2025 update',
             'retrieved_at': source_receipt.get('retrievedAt', source_receipt['receiptCreatedAt']),
             'retrieval_date': source_receipt.get('retrievedAt', source_receipt['receiptCreatedAt'])[:10],
             'resolution': '30 m nominal native Landsat pixels; the original EPSG:4326 grid is retained for inspection and analysis.',
             'classes': [palette[value] for value in sorted(palette)], 'legendSource': METADATA['TransitionMap_MainClasses_v1.qml'],
             'guideUrl': METADATA['TMF_DataUsersGuide.pdf'], 'provenancePath': relative(STATE),
             'limitations': limitations,
             'displayNote': 'Colours follow the official JRC TMF legend. White is valid Other land cover. Transparent areas have no TMF class or lie outside the selected province.',
             'processing_steps': [('Archived official 2025 metadata and an official response prefix for sampled-block verification; acquired the complete native regional window from the published Epoch / Source Cooperative COG mirror, with exact acquisition scope and SHA-256 in provenance.'
                                   if source_receipt.get('mirrorPublisher') else
                                   'Retained the official 2025 source bytes needed for both native province windows, with exact acquisition scope and SHA-256 in provenance; archived the official exact-value QGIS legend.'),
                                  'Read native aligned windows with no interpolation of categorical values.',
                                  'Masked each analytical window to its registered pre-2025 or post-2025 province; unclassified and exterior pixels use nodata 0.',
                                  'Rendered Web Mercator PNGs with nearest-neighbour sampling, the provider colours and fully transparent exterior pixels.'],
             **variants['pre2025'], 'territoryVariants': {'post2025': variants['post2025']}}
    dump(STATE, {'processingVersion': 'renew-jrc-tmf-2025-v1', 'preparedAt': now(), 'sourcePage': SOURCE_PAGE,
                 'metadataReceipts': metadata_receipts, 'sourceReceipt': source_receipt,
                 'territories': reports, 'layer': layer})
    print(json.dumps({'tmfLayerReady': True, 'definitionPath': relative(STATE), 'layerId': layer['id'],
                      'coverage': {era: report['validPixelCoveragePercent'] for era, report in reports.items()}}), flush=True)


if __name__ == '__main__':
    main()
