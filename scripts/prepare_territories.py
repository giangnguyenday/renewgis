#!/usr/bin/env python3
"""Prepare matched pre/post-merger territory references and native land cover.

The post-merger reference joins the original 2020 district geometries of former
Quang Binh and Quang Tri according to the 2025 province-merger resolution.
WorldCover pixels are read in native-grid windows from the official COG tiles.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import io
import json
import math
from pathlib import Path
import zipfile

import numpy as np
import shapefile
from pyproj import CRS, Transformer
from shapely.geometry import shape, mapping
from shapely.ops import unary_union, transform

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
RAW = DATA / 'raw'
PROCESSED = DATA / 'processed'
DERIVED = DATA / 'derived'
SOURCE = RAW / 'geoboundaries/pre2025-2020/VNM_ADM2.zip'
SOURCE_HASH = '063de5623c512650f87c24376a3f66ec74c224042bece2cc72774e96f4b18c8a'
SOURCE_URL = 'https://media.githubusercontent.com/media/wmgeolab/geoBoundaries/9469f09/sourceData/gbOpen/VNM_ADM2.zip'
MERGER_URL = 'https://baochinhphu.vn/nghi-quyet-cua-quoc-hoi-ve-sap-xep-don-vi-hanh-chinh-cap-tinh-102250612191145158.htm'
MEMBERSHIP_URL = 'https://sxd.quangbinh.gov.vn/documents/45592/0/2.-Quyet-dinh-NC-2022_thaihmsxd-03-01-2023_11h00p09%2803.01.2023_11h08p58%29_signed.pdf/f8d24fc8-b643-0ae9-7262-ef78833be608?t=1672727150519'
ATTRIBUTION = 'OCHA ROAP / Government of Viet Nam (2020), via geoBoundaries; derived 2025 merged-territory reference; CC BY 3.0 IGO'
LICENSE = 'Creative Commons Attribution 3.0 Intergovernmental Organisations (CC BY 3.0 IGO)'
S3 = 'https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/'
BOUNDARY = PROCESSED / 'quang-tri-post2025-boundary.geojson'
DISTRICTS = PROCESSED / 'quang-tri-post2025-former-districts.geojson'
BOUNDARY_STATE = DATA / 'manifests/territory-boundaries.json'
COVER_STATE = DATA / 'manifests/post2025-worldcover.json'
POST_RASTER = PROCESSED / 'worldcover-post2025.tif'
POST_IMAGE = DERIVED / 'worldcover-quang-tri-post2025.png'
QB_MEMBERS = {
    'Ba Don': ('Ba Đồn', 'town'),
    'Bo Trach': ('Bố Trạch', 'district'),
    'Dong Hoi': ('Đồng Hới', 'city'),
    'Le Thuy': ('Lệ Thủy', 'district'),
    'Minh Hoa': ('Minh Hóa', 'district'),
    'Quang Ninh': ('Quảng Ninh', 'district'),
    'Quang Trach': ('Quảng Trạch', 'district'),
    'Tuyen Hoa': ('Tuyên Hóa', 'district'),
}


def checksum(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def dump(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':')))
    temporary.replace(path)


def relative(path):
    return str(path.relative_to(ROOT))


def collection(features):
    return {'type': 'FeatureCollection', 'features': features}


def prepare_boundaries():
    if checksum(SOURCE) != SOURCE_HASH:
        raise ValueError('The pinned district archive checksum differs from its recorded source.')
    old_districts = json.loads((PROCESSED / 'quang-tri-pre2025-districts.geojson').read_text())
    old_province = shape(json.loads((PROCESSED / 'quang-tri-pre2025-boundary.geojson').read_text())['features'][0]['geometry'])
    features = list(old_districts['features'])
    qb_records = []
    with zipfile.ZipFile(SOURCE) as archive:
        crs = CRS.from_wkt(archive.read('VNM_ADM2.prj').decode())
        if not crs.equals(CRS.from_epsg(4326), ignore_axis_order=True):
            raise ValueError('The source districts are not WGS84.')
        reader = shapefile.Reader(shp=io.BytesIO(archive.read('VNM_ADM2.shp')),
                                  shx=io.BytesIO(archive.read('VNM_ADM2.shx')),
                                  dbf=io.BytesIO(archive.read('VNM_ADM2.dbf')), encoding='utf8')
        for row, record in enumerate(reader.iterShapeRecords()):
            properties = record.record.as_dict()
            name = properties.get('Name')
            if name not in QB_MEMBERS:
                continue
            geometry = shape(record.shape.__geo_interface__)
            west, south, east, north = geometry.bounds
            if not (105 < west < east < 108 and 16 < south < north < 18.5):
                continue
            if not geometry.is_valid or geometry.is_empty or properties.get('Level') != 'ADM2':
                raise ValueError('An expected Quang Binh source district is invalid.')
            native, unit = QB_MEMBERS[name]
            qb_records.append({'type': 'Feature', 'id': f'source-row-{row}',
                               'properties': {'sourceRow': row, 'sourceName': name, 'nativeName': native,
                                              'formerProvince': 'Quảng Bình', 'officialUnitType': unit,
                                              'sourceAttributes': properties},
                               'geometry': mapping(geometry)})
    if Counter(record['properties']['sourceName'] for record in qb_records) != Counter(QB_MEMBERS.keys()):
        raise ValueError('Each Quang Binh district must match exactly one original source record.')
    features.extend(qb_records)
    geometries = {feature['id']: shape(feature['geometry']) for feature in features}
    province = unary_union(list(geometries.values()))
    if not province.is_valid or province.is_empty or not province.covers(old_province):
        raise ValueError('The merged-territory reference is invalid or omits former Quang Tri.')
    if len(features) != 18 or len(geometries) != 18:
        raise ValueError('The merged territory must contain eighteen unique former district records.')
    boundary = collection([{'type': 'Feature', 'id': 'quang-tri-post2025-derived-2020',
                           'properties': {'name': 'Quảng Trị province · post-2025', 'geometryYear': '2020',
                                          'territoryEffectiveDate': '2025-07-01', 'source': ATTRIBUTION,
                                          'method': 'Union of eighteen original 2020 district geometries from former Quảng Bình and Quảng Trị.'},
                           'geometry': mapping(province)}])
    dump(BOUNDARY, boundary)
    dump(DERIVED / BOUNDARY.name, boundary)
    dump(DISTRICTS, collection(features))
    dump(DERIVED / DISTRICTS.name, collection(features))
    labels = []
    lines = []
    claimed = None
    for feature in sorted(features, key=lambda item: item['id']):
        geometry = geometries[feature['id']]
        label = geometry.representative_point()
        if not geometry.contains(label):
            raise ValueError('A district label lies outside its original geometry.')
        display_properties = {**feature['properties'], 'record_id': feature['id']}
        labels.append({**feature, 'properties': display_properties, 'geometry': mapping(label)})
        internal = geometry.boundary.difference(province.boundary)
        if claimed is not None:
            internal = internal.difference(claimed)
        if internal.is_empty:
            continue
        if internal.geom_type not in ('LineString', 'MultiLineString'):
            raise ValueError('An internal district line has an unexpected geometry type.')
        lines.append({**feature, 'properties': display_properties, 'geometry': mapping(internal)})
        claimed = internal if claimed is None else unary_union([claimed, internal])
    expected = unary_union([geometry.boundary for geometry in geometries.values()]).difference(province.boundary)
    if not claimed.equals(expected) or claimed.intersection(province.boundary).length != 0:
        raise ValueError('The internal-border display differs from the source borders.')
    dump(DERIVED / 'quang-tri-post2025-former-district-labels.geojson', collection(labels))
    dump(DERIVED / 'quang-tri-post2025-former-district-lines.geojson', collection(lines))
    state = {'preparedAt': datetime.now(timezone.utc).isoformat(), 'sourceYear': '2020',
             'territoryEffectiveDate': '2025-07-01', 'sourceArchive': relative(SOURCE),
             'sourceArchiveUrl': SOURCE_URL, 'sourceArchiveSHA256': SOURCE_HASH,
             'mergerResolutionUrl': MERGER_URL, 'formerQuangBinhMembershipUrl': MEMBERSHIP_URL,
             'membershipMethod': 'Exact unique original district names and regional coordinate checks; Quang Binh membership confirmed by its official provincial list.',
             'formerQuangBinhMembers': [{'sourceRow': f['properties']['sourceRow'], 'sourceName': f['properties']['sourceName'], 'nativeName': f['properties']['nativeName']} for f in qb_records],
             'formerDistrictCount': 18, 'boundaryPath': relative(BOUNDARY),
             'boundarySHA256': checksum(BOUNDARY), 'bounds': list(province.bounds),
             'districtPath': relative(DISTRICTS), 'districtSHA256': checksum(DISTRICTS),
             'labelCount': len(labels), 'internalBorderFeatureCount': len(lines),
             'labelPath': relative(DERIVED / 'quang-tri-post2025-former-district-labels.geojson'),
             'labelSHA256': checksum(DERIVED / 'quang-tri-post2025-former-district-labels.geojson'),
             'linePath': relative(DERIVED / 'quang-tri-post2025-former-district-lines.geojson'),
             'lineSHA256': checksum(DERIVED / 'quang-tri-post2025-former-district-lines.geojson'),
             'license': LICENSE, 'attribution': ATTRIBUTION,
             'limitations': ['The 2025 territorial union is represented using original 2020 geometry. It is a research reference, not a newly surveyed 2025 legal boundary.',
                             'District overlays show historical units. District-level administration ended with the 2025 reform.']}
    dump(BOUNDARY_STATE, state)
    return province, state


def prepare_worldcover(province, state):
    import rasterio
    from rasterio.features import geometry_mask
    from rasterio.transform import from_origin, from_bounds
    from rasterio.windows import Window, from_bounds as window_from_bounds
    from rasterio.warp import reproject, Resampling
    from PIL import Image
    import httpx
    import certifi

    if COVER_STATE.exists() and POST_RASTER.exists() and POST_IMAGE.exists():
        cached = json.loads(COVER_STATE.read_text())
        if (cached.get('boundarySHA256') == state['boundarySHA256']
                and checksum(POST_RASTER) == cached.get('analyticalSHA256')
                and checksum(POST_IMAGE) == cached.get('displaySHA256')):
            return cached
    resolution = 1 / 12000
    west, south, east, north = province.bounds
    left = 105 + math.floor((west - 105) / resolution) * resolution
    top = 21 - math.floor((21 - north) / resolution) * resolution
    width = math.ceil((east - left) / resolution)
    height = math.ceil((top - south) / resolution)
    analytical_grid = from_origin(left, top, resolution, resolution)
    target_bounds = (left, top - height * resolution, left + width * resolution, top)
    receipts = []
    temporary = POST_RASTER.with_name(POST_RASTER.stem + '.tmp.tif')
    POST_RASTER.parent.mkdir(parents=True, exist_ok=True)
    settings = {'driver': 'GTiff', 'height': height, 'width': width, 'count': 1, 'dtype': 'uint8',
                'crs': 'EPSG:4326', 'transform': analytical_grid, 'nodata': 0,
                'tiled': True, 'compress': 'deflate', 'blockxsize': 512, 'blockysize': 512,
                'BIGTIFF': 'IF_SAFER'}
    environment = {'GDAL_DISABLE_READDIR_ON_OPEN': 'EMPTY_DIR', 'CPL_VSIL_CURL_ALLOWED_EXTENSIONS': '.tif',
                   'GDAL_HTTP_TIMEOUT': '60', 'GDAL_HTTP_MAX_RETRY': '3',
                   'GDAL_CURL_CA_BUNDLE': certifi.where()}
    with rasterio.Env(**environment), rasterio.open(temporary, 'w', **settings) as destination:
        for tile in ('N15E105', 'N18E105'):
            name = f'ESA_WorldCover_10m_2021_v200_{tile}_Map.tif'
            url = S3 + name
            local = RAW / name
            source_path = str(local) if local.exists() and tile == 'N15E105' else '/vsicurl/' + url
            with httpx.Client(timeout=45, follow_redirects=True) as client:
                response = client.head(url)
                response.raise_for_status()
                provider = {'url': url, 'contentLength': response.headers.get('Content-Length'),
                            'etag': response.headers.get('ETag'), 'lastModified': response.headers.get('Last-Modified'),
                            'checkedAt': datetime.now(timezone.utc).isoformat()}
            print(f'Reading native WorldCover window from {tile}', flush=True)
            with rasterio.open(source_path) as source:
                if source.crs.to_epsg() != 4326 or source.count != 1 or source.dtypes != ('uint8',):
                    raise ValueError('Unexpected native WorldCover tile schema.')
                if not np.allclose(source.res, (resolution, resolution), rtol=0, atol=1e-12):
                    raise ValueError('The WorldCover source resolution changed.')
                x0 = max(target_bounds[0], source.bounds.left)
                y0 = max(target_bounds[1], source.bounds.bottom)
                x1 = min(target_bounds[2], source.bounds.right)
                y1 = min(target_bounds[3], source.bounds.top)
                source_window = window_from_bounds(x0, y0, x1, y1, source.transform).round_offsets().round_lengths()
                destination_column = round((x0 - left) / resolution)
                destination_row = round((top - y1) / resolution)
                for row in range(0, int(source_window.height), 1024):
                    rows = min(1024, int(source_window.height) - row)
                    read_window = Window(source_window.col_off, source_window.row_off + row, source_window.width, rows)
                    values = source.read(1, window=read_window)
                    destination.write(values, 1, window=Window(destination_column, destination_row + row, values.shape[1], values.shape[0]))
                provider.update({'sourceWindow': [int(source_window.col_off), int(source_window.row_off), int(source_window.width), int(source_window.height)],
                                 'sourceCrs': source.crs.to_string(), 'sourceResolution': list(source.res),
                                 'acquisition': 'Original categorical pixels read in native aligned windows; no source resampling.',
                                 'wholeTileChecksumVerified': False})
                receipts.append(provider)
    temporary.replace(POST_RASTER)
    project = Transformer.from_crs(4326, 3857, always_xy=True)
    inverse = Transformer.from_crs(3857, 4326, always_xy=True)
    projected = transform(project.transform, province)
    x0, y0, x1, y1 = projected.bounds
    scale = 2400 / max(x1 - x0, y1 - y0)
    image_width = max(1, round((x1 - x0) * scale))
    image_height = max(1, round((y1 - y0) * scale))
    image_grid = from_bounds(x0, y0, x1, y1, image_width, image_height)
    labels = np.zeros((image_height, image_width), dtype='uint8')
    with rasterio.open(POST_RASTER) as source:
        reproject(rasterio.band(source, 1), labels, src_transform=source.transform,
                  src_crs=source.crs, dst_transform=image_grid, dst_crs='EPSG:3857',
                  src_nodata=0, dst_nodata=0, resampling=Resampling.nearest)
    inside = geometry_mask([mapping(projected)], out_shape=labels.shape, transform=image_grid, invert=True)
    manifest = json.loads((DATA / 'manifest.json').read_text())
    classes = next(layer['classes'] for layer in manifest['layers'] if layer['id'] == 'esa-worldcover')
    rgba = np.zeros((*labels.shape, 4), dtype='uint8')
    for category in classes:
        color = category['color'].lstrip('#')
        rgba[labels == category['value'], :3] = [int(color[i:i+2], 16) for i in (0, 2, 4)]
    valid = inside & np.isin(labels, [category['value'] for category in classes])
    rgba[valid, 3] = 255
    POST_IMAGE.parent.mkdir(parents=True, exist_ok=True)
    image_temp = POST_IMAGE.with_name(POST_IMAGE.name + '.tmp')
    Image.fromarray(rgba).save(image_temp, format='PNG', optimize=True)
    image_temp.replace(POST_IMAGE)
    corners = [inverse.transform(x0, y1), inverse.transform(x1, y1), inverse.transform(x1, y0), inverse.transform(x0, y0)]
    result = {'preparedAt': datetime.now(timezone.utc).isoformat(), 'boundarySHA256': state['boundarySHA256'],
              'sourceTiles': receipts, 'analyticalPath': relative(POST_RASTER),
              'analyticalSHA256': checksum(POST_RASTER), 'analyticalShape': [height, width],
              'analyticalTransform': list(analytical_grid), 'analyticalBounds': list(target_bounds),
              'analyticalCrs': 'EPSG:4326', 'nominalResolution': '10 m', 'resampling': 'none for analytical pixels; nearest for display',
              'displayPath': relative(POST_IMAGE), 'displaySHA256': checksum(POST_IMAGE),
              'displayShape': [image_height, image_width], 'displayTransform': list(image_grid),
              'displayCrs': 'EPSG:3857', 'imageCoordinates': corners,
              'bounds': [corners[0][0], corners[2][1], corners[2][0], corners[0][1]],
              'outsideProvincePixels': int((~inside).sum()), 'validInsideProvincePixels': int(valid.sum()),
              'missingInsideProvincePixels': int((inside & ~valid).sum()),
              'license': 'CC BY 4.0', 'sourceUrl': 'https://esa-worldcover.org/en/data-access'}
    if np.any(rgba[~inside, 3]):
        raise ValueError('Display pixels outside the selected province are not transparent.')
    dump(COVER_STATE, result)
    return result


def apply_manifest(boundary_state, cover_state=None):
    path = DATA / 'manifest.json'
    manifest = json.loads(path.read_text())
    old = manifest['provinceBoundary']
    profiles = [
        {'id': 'pre2025', 'name': 'Quảng Trị · pre-2025', 'label': 'Pre-2025',
         'description': 'Former Quảng Trị province', 'boundaryUrl': old['geojsonUrl'],
         'boundaryPath': old['canonicalPath'], 'bounds': old['bounds'], 'attribution': old['attribution']},
        {'id': 'post2025', 'name': 'Quảng Trị · post-2025', 'label': 'Post-2025',
         'description': 'Former Quảng Trị + former Quảng Bình', 'effectiveDate': '2025-07-01',
         'boundaryUrl': '/api/data/' + BOUNDARY.name, 'boundaryPath': relative(BOUNDARY),
         'bounds': boundary_state['bounds'], 'attribution': ATTRIBUTION,
         'geometryYear': '2020', 'mergerResolutionUrl': MERGER_URL,
         'provenancePath': relative(BOUNDARY_STATE)},
    ]
    manifest['territories'] = profiles
    for layer in manifest['layers']:
        variants = layer.setdefault('territoryVariants', {})
        if layer['id'] == 'zenodo-crater-predictions':
            variants['post2025'] = {'territoryCoverage': {'status': 'limited', 'message': 'Historical crater detections cover the published study area in former Quảng Trị only. No crater dataset is available here for former Quảng Bình.'}}
        elif layer['id'] == 'quang-tri-districts-pre2025':
            variants['post2025'] = {
                'name': 'Former district boundaries · 2020', 'featureCount': 18,
                'description': 'The eighteen pre-merger district-level units of former Quảng Bình and Quảng Trị, shown as historical geographic references across the merged province.',
                'canonicalPath': relative(DISTRICTS), 'bounds': boundary_state['bounds'],
                'checksum': checksum(DISTRICTS), 'reference_url': 'https://gis.vn/ban-do-hanh-chinh-viet-nam-truoc-01-07',
                'render': {'type': 'administrative-boundary', 'url': '/api/data/' + DISTRICTS.name,
                           'lineUrl': '/api/data/quang-tri-post2025-former-district-lines.geojson',
                           'labelUrl': '/api/data/quang-tri-post2025-former-district-labels.geojson',
                           'labelField': 'nativeName', 'idField': 'record_id', 'color': '#e5e3d6'},
                'territoryCoverage': {'status': 'extended', 'message': 'Historical district boundaries are available for both former provinces. These are pre-reform districts.'},
                'limitations': ['These are historical 2020 district units across the merged territory. Current post-2025 administration uses commune-level units.',
                                'The original 2020 geometry and source attributes are preserved.']}
        elif layer['id'] == 'esa-worldcover' and cover_state:
            display_url = '/api/data/' + POST_IMAGE.name
            clip = {'status': 'ready', 'type': 'province-boundary', 'boundaryName': 'Quảng Trị province · post-2025',
                    'boundaryId': 'quang-tri-post2025-derived-2020', 'boundaryYear': '2020 geometry · 2025 merger',
                    'boundaryUrl': '/api/data/' + BOUNDARY.name, 'boundaryPath': relative(BOUNDARY),
                    'geometrySHA256': boundary_state['boundarySHA256'], 'attribution': ATTRIBUTION,
                    'displaySHA256': cover_state['displaySHA256']}
            variants['post2025'] = {
                'rasterPath': relative(POST_RASTER), 'inspectionRasterPath': relative(POST_RASTER),
                'imageUrl': display_url, 'imageCoordinates': cover_state['imageCoordinates'],
                'rasterCoordinates': cover_state['imageCoordinates'], 'bounds': cover_state['bounds'],
                'displayBounds': cover_state['bounds'], 'displayClip': clip,
                'display_boundary_url': clip['boundaryUrl'], 'checksum': cover_state['analyticalSHA256'],
                'render': {'type': 'image', 'url': display_url, 'coordinates': cover_state['imageCoordinates']},
                'territoryCoverage': {'status': 'extended', 'message': 'WorldCover 2021 is available across former Quảng Trị and former Quảng Bình.'},
                'limitations': ['WorldCover describes land cover in 2021. The post-2025 option changes the geographic extent, not the observation year.',
                                'The province reference joins original 2020 district geometry according to the 2025 merger.'],
                'provenancePath': relative(COVER_STATE)}
        elif layer['id'] == 'npa-us-bombing-quang-tri':
            npa_state = DATA / 'manifests/npa-bombing-post2025.json'
            if npa_state.exists():
                variants['post2025'] = json.loads(npa_state.read_text())['layerOverride']
    updates = {layer['id']: layer for layer in manifest['layers']}
    for source in manifest.get('sources', []):
        if source['id'] in updates and updates[source['id']].get('territoryVariants'):
            source['territoryVariants'] = updates[source['id']]['territoryVariants']
    manifest['generatedAt'] = datetime.now(timezone.utc).isoformat()
    dump(path, manifest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--boundaries-only', action='store_true')
    args = parser.parse_args()
    province, state = prepare_boundaries()
    apply_manifest(state)
    print(json.dumps({'boundaryReady': True, 'bounds': state['bounds'], 'formerDistricts': 18}), flush=True)
    if not args.boundaries_only:
        cover = prepare_worldcover(province, state)
        apply_manifest(state, cover)
        print(json.dumps({'worldCoverReady': True, 'analyticalShape': cover['analyticalShape'], 'displayShape': cover['displayShape']}), flush=True)


if __name__ == '__main__':
    main()
