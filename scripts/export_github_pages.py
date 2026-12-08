#!/usr/bin/env python3
"""Publish a bounded, native-backed research snapshot for a static web host.

This reads only acquired local data. It never calls AI or downloads a source.
The publication includes rendered maps, original native pixel-value tiles and
fixed administrative comparisons, rather than the large raw archives/results.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import copy
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
import math
from pathlib import Path
import re
import shutil
import sys
from urllib.parse import urlparse

import numpy as np
from PIL import Image
from pyproj import CRS
import rasterio
from rasterio.features import geometry_mask
from rasterio.windows import Window, from_bounds
from shapely import intersects_xy
from shapely.geometry import box, mapping, shape
from shapely.ops import transform as transform_geometry, unary_union

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from server.catalog import DATA, DERIVED, RESULTS, catalog, local_path  # noqa: E402
from server.administrative import ADMIN_LAYER_ID, RESEARCH_IDS, analyze_administrative  # noqa: E402
from server.analysis import PROJECT, UNPROJECT  # noqa: E402
from server.points import index as point_index  # noqa: E402

VERSION = 'renew-static-publication-v1'
ERAS = ('pre2025', 'post2025')
TILE_SIZE = 512
PUBLIC_ADMIN_FIELDS = {'record_id', 'nativeName', 'name', 'label', 'ten_huyen', 'ten_xa',
                       'ten_tinh', 'loai', 'officialUnitType', 'unitId', 'source_id',
                       'administrativeLevel', 'territoryId', 'provinceCode', 'unitCode',
                       'geometryYear', 'datasetNationalProvinceCount', 'source'}
PRIVATE_KEYS = {'sourceProperties', 'canonicalPath', 'indexPath', 'inspectionRasterPath',
                'boundaryPath', 'provenancePath', 'territoryVariants', 'summaryRasterPath',
                'nativePath', 'rawPath', 'rawRegionalPath', 'archivePath', 'metadataPath'}


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False,
                                    separators=(',', ':')))
    temporary.replace(path)


def public_value(value):
    """Exclude local file locations and unused raw administrative attributes."""
    if isinstance(value, dict):
        return {key: copy.deepcopy(item) if key == 'artifactSha256' else public_value(item)
                for key, item in value.items() if key not in PRIVATE_KEYS and key != 'rasterPath'}
    if isinstance(value, list):
        return [public_value(item) for item in value]
    if isinstance(value, str) and ('/Users/' in value or '\\Users\\' in value):
        return 'Local workspace path is not part of this public snapshot.'
    return value


def geometry(value):
    if value.get('type') == 'FeatureCollection':
        return unary_union([shape(feature['geometry']) for feature in value['features']])
    return shape(value.get('geometry', value))


def public_geojson(value):
    if value.get('type') == 'FeatureCollection':
        return {**value, 'features': [public_geojson(feature) for feature in value['features']]}
    if value.get('type') == 'Feature':
        properties = value.get('properties') or {}
        return {**value, 'properties': {key: item for key, item in properties.items()
                                       if key in PUBLIC_ADMIN_FIELDS or key in {
                                           'count', 'cell_id', 'id', 'grid_id', 'grid_size_m',
                                           'gridSizeM', 'area_km2', 'detection_count', 'record_count',
                                           'comparisonLevel', 'territory', 'unitId'}}}
    return value


def data_urls(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from data_urls(item)
    elif isinstance(value, list):
        for item in value:
            yield from data_urls(item)
    elif isinstance(value, str) and value.startswith('/api/data/'):
        yield value


def copy_data_asset(url, output, receipts):
    name = Path(urlparse(url).path).name
    if name != urlparse(url).path.removeprefix('/api/data/'):
        raise ValueError('Only registered flat data URLs can be published: ' + url)
    source = next((directory / name for directory in (DERIVED, DATA / 'processed')
                   if (directory / name).is_file()), None)
    if source is None:
        raise FileNotFoundError('Registered display asset is missing: ' + name)
    target = output / 'data' / name
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.suffix.lower() in ('.geojson', '.json'):
        value = json.loads(source.read_text())
        # Boundary properties can contain raw office/contact fields. Only the
        # geometry, stable map ID and public map label are needed on Pages.
        write_json(target, public_geojson(value))
    else:
        shutil.copyfile(source, target)
    receipts[str(target.relative_to(output))] = {
        'source': str(source.relative_to(ROOT)), 'sourceSHA256': sha(source),
        'publishedSHA256': sha(target), 'bytes': target.stat().st_size,
    }


def native_tiles(layer, era, province, output):
    source = local_path(layer.get('inspectionRasterPath') or layer['rasterPath'])
    source_hash = sha(source)
    # Local pre-2025 WorldCover inspection reads the original full source tile
    # after testing the actual click against the province. Preserve edge cells
    # touched by that polygon, even if their centres lie just outside it.
    touched_cells = layer['id'] == 'esa-worldcover' and era == 'pre2025'
    mask_rule = 'Native cells touched by province; exact click must be inside province.' if touched_cells else 'Native pixel centres in province; exact click must be inside province.'
    relative = Path('raster') / era / layer['id']
    destination = output / relative
    metadata_path = destination / 'native-grid.json'
    boundary_hash = hashlib.sha256(json.dumps(mapping(province), sort_keys=True).encode()).hexdigest()
    if metadata_path.is_file():
        previous = json.loads(metadata_path.read_text())
        if (previous.get('sourceSHA256') == source_hash and previous.get('boundarySHA256') == boundary_hash
                and previous.get('tileSize') == TILE_SIZE
                and previous.get('inspectionMaskRule', 'Native pixel centres in province; exact click must be inside province.') == mask_rule
                and all((destination / f'{tile}.png').is_file()
                        and sha(destination / f'{tile}.png') == previous.get('tileSHA256', {}).get(tile)
                        for tile in previous['availableTiles'])):
            return previous
    destination.mkdir(parents=True, exist_ok=True)
    with rasterio.open(source) as raster:
        if not CRS.from_user_input(raster.crs).equals(CRS.from_epsg(4326), ignore_axis_order=True):
            raise ValueError('Static native inspection requires the original WGS84 grid: ' + layer['id'])
        if raster.count != 1 or raster.transform.b or raster.transform.d:
            raise ValueError('Static pixel export requires one original north-up raster band.')
        wanted = from_bounds(*province.bounds, transform=raster.transform)
        left = max(0, math.floor(wanted.col_off))
        top = max(0, math.floor(wanted.row_off))
        right = min(raster.width, math.ceil(wanted.col_off + wanted.width))
        bottom = min(raster.height, math.ceil(wanted.row_off + wanted.height))
        width, height = right - left, bottom - top
        if width <= 0 or height <= 0:
            raise ValueError('No source overlap for ' + layer['id'])
        nodata = layer.get('nodata', raster.nodata)
        if nodata is None or not 0 <= nodata <= 255:
            raise ValueError('A documented byte-valued nodata is required for static inspection.')
        window = Window(left, top, width, height)
        transform = raster.window_transform(window)
        available, hashes, verified_pixels = [], {}, 0
        for row_index, row in enumerate(range(0, height, TILE_SIZE)):
            for column_index, column in enumerate(range(0, width, TILE_SIZE)):
                tile_window = Window(left + column, top + row,
                                     min(TILE_SIZE, width - column), min(TILE_SIZE, height - row))
                original = raster.read(1, window=tile_window)
                if original.dtype != np.uint8:
                    raise ValueError('Do not quantize source native values for static inspection.')
                inside = geometry_mask([mapping(province)], out_shape=original.shape,
                                       transform=raster.window_transform(tile_window), invert=True,
                                       all_touched=touched_cells)
                array = original.copy()
                array[~inside] = int(nodata)
                tile = f'{row_index}-{column_index}'
                target = destination / f'{tile}.png'
                if not np.any(array != nodata):
                    if target.exists():
                        target.unlink()
                    continue
                Image.fromarray(array).save(target, format='PNG', compress_level=6)
                restored = np.asarray(Image.open(target))
                if not np.array_equal(restored, array):
                    raise ValueError('Published PNG changed a native source value.')
                verified_pixels += int(inside.sum())
                available.append(tile)
                hashes[tile] = sha(target)
    result = {'urlTemplate': 'research/' + str(relative) + '/{row}-{col}.png',
              'width': width, 'height': height, 'transform': list(transform)[:6],
              'nodata': int(nodata), 'tileSize': TILE_SIZE, 'availableTiles': available,
              'encoding': 'Grayscale PNG. R=G=B=original native source byte; no interpolation.',
              'inspectionMaskRule': mask_rule,
              'crs': 'EPSG:4326', 'sourceSHA256': source_hash, 'boundarySHA256': boundary_hash,
              'sourceResolution': list(raster.res), 'sourceWindow': [left, top, width, height],
              'checks': {'everyPublishedPixelRoundTripsExactly': True,
                         'whollyExteriorNativeCellsAreNoData': True, 'nativeProvincePixelsChecked': verified_pixels},
              'tileSHA256': hashes}
    write_json(metadata_path, result)
    print(f'{era} {layer["id"]}: {len(available)} native inspection tiles', flush=True)
    return result


def point_grid(layer, era, province, output, receipts):
    """Count original record centres in the province, then clip 1 km cells.

    Older display grids can include records from the source bounding rectangle.
    A public territory map must use its actual province polygon instead.
    """
    arrays = point_index(layer)
    if arrays is None:
        raise ValueError('The public grid requires the canonical source index.')
    included = intersects_xy(province, arrays['longitude'], arrays['latitude'])
    longitudes, latitudes = arrays['longitude'][included], arrays['latitude'][included]
    x, y = PROJECT(longitudes, latitudes)
    cells = np.column_stack((np.floor(np.asarray(x) / 1000).astype(np.int64),
                             np.floor(np.asarray(y) / 1000).astype(np.int64)))
    cells, counts = np.unique(cells, axis=0, return_counts=True)
    province_projected = transform_geometry(PROJECT, province)
    features = []
    for (column, row), count in zip(cells, counts):
        identifier = f'{era}:{layer["id"]}:g:{column}:{row}'
        clipped = box(column * 1000, row * 1000, (column + 1) * 1000,
                      (row + 1) * 1000).intersection(province_projected)
        if clipped.is_empty or clipped.area == 0:
            raise ValueError('A counted record has no display cell in its province.')
        if clipped.geom_type == 'GeometryCollection':
            clipped = unary_union([part for part in clipped.geoms
                                   if part.geom_type in ('Polygon', 'MultiPolygon')])
        features.append({'type': 'Feature', 'id': identifier,
                         'geometry': mapping(transform_geometry(UNPROJECT, clipped)),
                         'properties': {'grid_id': identifier, 'count': int(count),
                                        'cellSizeM': 1000, 'sourceId': layer['id'],
                                        'observationPeriod': layer.get('observation_period'),
                                        'representation': 'Published 1 km count grid; not an individual record.'}})
    name = f'static-{layer["id"]}-{era}-grid.geojson'
    target = output / 'data' / name
    value = {'type': 'FeatureCollection', 'features': features,
             'metadata': {'gridSizeM': 1000, 'recordCount': int(included.sum()),
                          'provinceBoundaryApplied': True, 'territory': era,
                          'countMethod': 'Original source centres covered by the selected province polygon. Cells are cropped to that same province.',
                          'sourceCompleteness': 'Unknown; a count is not evidence of current UXO or safety.'}}
    write_json(target, value)
    receipts[str(target.relative_to(output))] = {'source': layer.get('indexPath'),
                                               'sourceSHA256': sha(local_path(layer['indexPath'])),
                                               'publishedSHA256': sha(target), 'bytes': target.stat().st_size,
                                               'provinceRecordCount': int(included.sum())}
    print(f'{era} {layer["id"]}: {int(included.sum())} records in {len(features)} clipped count cells', flush=True)
    return '/api/data/' + name


def public_catalog(context, era, output, receipts, tile_metadata):
    result = public_value(context)
    result.pop('report', None)
    result['staticPublication'] = {'version': VERSION, 'mode': 'github-pages',
                                 'available': ['map', 'sources', 'native-pixel-inspection', 'administrative-comparisons'],
                                 'serverRequired': ['ai-insights', 'drawn-area-analysis', 'viewport-analysis', 'individual-point-records'],
                                 'pointDisplay': 'Published 1 km count grids. Individual records remain available in the local app.'}
    originals = {layer['id']: layer for layer in context['layers']}
    updated = {}
    for layer in result['layers']:
        original = originals[layer['id']]
        if original.get('rasterPath'):
            layer['rasterPath'] = 'published-native-grid'
            meta = copy.deepcopy(tile_metadata[layer['id']])
            meta.pop('tileSHA256', None)
            layer['staticRaster'] = meta
        if layer.get('render', {}).get('type') in ('point-index', 'crater-index'):
            layer['render']['staticGridOnly'] = True
            layer['render'].pop('pointsUrl', None)
            layer['staticDisplayNote'] = 'Published 1 km count grid. Individual records are available in the local app.'
            layer['description'] = (
                'Historical U.S. bombing records shared through the NPA Quảng Trị map, grouped into 1 km count cells. Select a cell to see its record count. Individual dates, aircraft, ordnance and target details are available in the local app.'
                if layer['id'] == 'npa-us-bombing-quang-tri' else
                'Historical crater centres detected in satellite images taken on 20 March 1973, grouped into 1 km count cells. Select a cell to see its detection count. Individual detections are available in the local app.'
            )
        if layer.get('capabilities'):
            layer['capabilities']['canAnalyze'] = False
            layer['canAnalyze'] = False
        updated[layer['id']] = layer
    result['sources'] = [copy.deepcopy(updated.get(source['id'], source)) for source in result['sources']]
    for url in sorted(set(data_urls(result))):
        if str(Path('data') / Path(urlparse(url).path).name) not in receipts:
            copy_data_asset(url, output, receipts)
    write_json(output / f'catalog-{era}.json', result)
    return result


def snapshot_exports(result, era, output):
    value = public_value(result)
    value['publication'] = {'mode': 'precomputed', 'version': VERSION,
                            'note': 'Fixed native-source calculation for the published administrative boundary. It does not run a server or AI in the browser.'}
    analysis_id = value['analysisId']
    relative = output / 'analyses' / analysis_id
    write_json(relative.with_suffix('.json'), value)
    filename = re.sub(r'[^A-Za-z0-9_-]', '_', value['unitId']) + '.json'
    write_json(output / 'administrative' / era / filename, value)
    for suffix in ('aoi.geojson', 'province-aoi.geojson', 'features.geojson', 'grid.geojson'):
        source = RESULTS / f'{analysis_id}.{suffix}'
        if not source.is_file():
            raise FileNotFoundError('A completed administrative snapshot lacks its polygon export.')
        write_json(Path(str(relative) + '.' + suffix), public_geojson(json.loads(source.read_text())))
    write_json(relative.with_suffix('.geojson'), public_geojson(json.loads((RESULTS / f'{analysis_id}.features.geojson').read_text())))
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(['analysis_id', 'metric_id', 'label', 'value', 'unit', 'numerator', 'denominator',
                     'share_percent', 'source_ids', 'method', 'years', 'valid_coverage_percent'])
    for metric in value['metrics']:
        writer.writerow([analysis_id, metric['id'], metric['label'], metric['value'], metric['unit'],
                         metric.get('numerator'), metric.get('denominator'), metric.get('sharePercent'),
                         ';'.join(metric['sourceIds']), value['method']['id'], json.dumps(value['years']),
                         metric.get('coveragePercent')])
    relative.with_suffix('.csv').write_text(stream.getvalue())
    return {'unitId': value['unitId'], 'name': value['unit']['name'], 'analysisId': analysis_id,
            'researchLayerCount': len(value['comparison']['layers'])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'public/research')
    parser.add_argument('--skip-comparisons', action='store_true')
    parser.add_argument('--workers', type=int, default=2)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    receipts, counts = {}, {}
    contexts = {era: catalog(era) for era in ERAS}
    tasks = []
    for era, context in contexts.items():
        ready = [layer for layer in context['layers'] if layer.get('capabilities', {}).get('canRender')]
        if len(ready) != 8:
            raise ValueError('Publish only a complete, validated eight-layer research catalogue.')
        province = geometry(json.loads(local_path(context['territory']['boundaryPath']).read_text()))
        tile_metadata = {}
        for layer in ready:
            if layer.get('rasterPath'):
                tile_metadata[layer['id']] = native_tiles(layer, era, province, output)
            elif layer.get('render', {}).get('type') in ('point-index', 'crater-index'):
                # Only this in-memory publication context changes; the local
                # service and its acquisition manifest remain untouched.
                layer['render'] = {**layer['render'], 'gridUrl': point_grid(layer, era, province, output, receipts)}
        published = public_catalog(context, era, output, receipts, tile_metadata)
        admin = next(layer for layer in context['layers'] if layer['id'] == ADMIN_LAYER_ID)
        units = json.loads(local_path(admin['canonicalPath']).read_text())['features']
        for feature in units:
            unit_id = str(feature.get('id', feature.get('properties', {}).get('record_id', '')))
            if not unit_id:
                raise ValueError('Every administrative unit needs a canonical ID.')
            tasks.append((era, unit_id))
        counts[era] = {'sourceCount': len(published['sources']), 'readyMapLayers': len(ready),
                       'administrativeUnits': len(units), 'nativeRasterLayers': len(tile_metadata)}
    # Older drafts copied bounding-rectangle point grids. Their replacements
    # contain only records in the active province and crop the cell geometry.
    for filename in ('npa-bombing-grid.geojson', 'npa-bombing-post2025-grid.geojson', 'crater-grid.geojson'):
        stale = output / 'data' / filename
        if stale.is_file() and str(stale.relative_to(output)) not in receipts:
            stale.unlink()
    completed = {era: [] for era in ERAS}
    if not args.skip_comparisons:
        def calculate(task):
            era, identifier = task
            result = analyze_administrative(identifier, list(RESEARCH_IDS), era)
            item = snapshot_exports(result, era, output)
            print(f'{era} {item["name"]}: seven-source comparison ready', flush=True)
            return era, item
        with ThreadPoolExecutor(max_workers=max(1, min(args.workers, 4))) as pool:
            futures = [pool.submit(calculate, task) for task in tasks]
            for future in as_completed(futures):
                era, item = future.result()
                completed[era].append(item)
        for era in ERAS:
            write_json(output / 'administrative' / f'{era}-index.json', completed[era])
            # Only generated draft aliases are removed. Stable underscore names
            # avoid percent-escape decoding differences on static hosts.
            for draft in (output / 'administrative' / era).glob('*%3A*.json'):
                draft.unlink()
    write_json(output / 'health.json', {'status': 'ok', 'aiConfigured': False,
                                     'aiStatus': 'AI requires the local Python service',
                                     'codeVersion': VERSION,
                                     'readyLayers': [layer['id'] for layer in contexts['pre2025']['layers']
                                                     if layer.get('capabilities', {}).get('canRender')]})
    write_json(output / 'access-report.json', public_value(contexts['pre2025'].get('report', {})))
    manifest_path = output / 'export-manifest.json'
    files = [path for path in output.rglob('*') if path.is_file() and path != manifest_path]
    result = {'version': VERSION, 'generatedAt': datetime.now(timezone.utc).isoformat(),
              'territories': counts, 'administrativeComparisonCount': sum(map(len, completed.values())),
              'pointRecordsPublished': False, 'pointDisplay': 'Existing acquired 1 km grids only',
              'nativeValuesResampled': False, 'sourceAssets': receipts,
              'catalogSHA256': {era: sha(output / f'catalog-{era}.json') for era in ERAS},
              'publishedFileCount': len(files) + 1, 'publishedBytes': 0}
    asset_bytes = sum(path.stat().st_size for path in files)
    for _ in range(4):
        result['publishedBytes'] = asset_bytes + len(json.dumps(result, ensure_ascii=False, allow_nan=False,
                                                              separators=(',', ':')).encode())
    write_json(manifest_path, result)
    print(json.dumps({key: result[key] for key in ['publishedFileCount', 'publishedBytes', 'administrativeComparisonCount']}), flush=True)


if __name__ == '__main__':
    main()
