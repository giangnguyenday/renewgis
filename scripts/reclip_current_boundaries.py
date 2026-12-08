#!/usr/bin/env python3
"""Rebuild WorldCover displays against the registered pre/post-2025 outlines.

The ordinary offline step preserves canonical analytical rasters. The pre-2025 display
reads the original N15E105 tile; the post-2025 display reads the acquired,
unmasked rectangular WorldCover mosaic. Both source rectangles must cover every
province part. Use --check-only to report this before writing any output, or
--pre-source/--post-source to select an expanded, locally prepared source.
--refresh-native can first rebuild the post-2025 mosaic from original-grid
windows in the local N15E105 tile and the official N18E105 COG. --check-only
never refreshes sources or accesses the network, even with --refresh-native.

Run only after the chosen boundary sources have been registered in manifest.json.
Historical boundary/display provenance is retained in its existing manifests.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path

import numpy as np
from PIL import Image
from pyproj import CRS, Transformer
import rasterio
from rasterio.features import geometry_mask
from rasterio.transform import from_bounds
from rasterio.warp import reproject, Resampling
from shapely.geometry import mapping, shape
from shapely.ops import transform, unary_union


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
MANIFEST = DATA / 'manifest.json'
STATE = DATA / 'manifests/current-boundary-worldcover.json'
NATIVE_STATE = DATA / 'manifests/current-boundary-worldcover-native.json'
TERRITORIES = ('pre2025', 'post2025')
DEFAULT_SOURCES = {
    'pre2025': DATA / 'raw/ESA_WorldCover_10m_2021_v200_N15E105_Map.tif',
    'post2025': DATA / 'processed/worldcover-post2025.tif',
}
VERSION = 'registered-boundary-worldcover-display-v1'
WORLD_COVER_ATTRIBUTION = ('© ESA WorldCover project 2021 / Contains modified '
                           'Copernicus Sentinel data (2021) processed by ESA WorldCover consortium')


def relative(path):
    return str(Path(path).relative_to(ROOT))


def data_path(value):
    path = Path(value)
    path = (ROOT / path).resolve() if not path.is_absolute() else path.resolve()
    if not path.is_relative_to(DATA.resolve()):
        raise ValueError(f'The local source must remain inside data/: {path}')
    return path


def checksum(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def write_bytes(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_bytes(payload)
    temporary.replace(path)


def write_json(path, value):
    write_bytes(path, json.dumps(value, ensure_ascii=False, allow_nan=False,
                                separators=(',', ':')).encode('utf8'))


def boundary_year(profile):
    return (profile.get('geometryYear') or profile.get('sourceYear')
            or profile.get('effectiveDate') or profile.get('label') or profile['id'])


def prior_boundary_claim(note):
    text = note.casefold()
    return (any(word in text for word in ('boundary', 'boundaries', 'outline', 'province', 'district'))
            and any(word in text for word in ('ocha', 'government/ocha', '2020 district',
                                              '2020 geometry', '2020 government', 'joins original 2020')))


def selected_province(profile):
    boundary_path = data_path(profile['boundaryPath'])
    data = json.loads(boundary_path.read_text())
    crs = data.get('crs', {}).get('properties', {}).get('name', 'EPSG:4326')
    if not CRS.from_user_input(crs).equals(CRS.from_epsg(4326), ignore_axis_order=True):
        raise ValueError(f"{profile['id']}: the registered boundary must use WGS84.")
    records = data.get('features', []) if data.get('type') == 'FeatureCollection' else [data]
    if len(records) != 1:
        raise ValueError(f"{profile['id']}: expected one selected province feature, not a national collection.")
    geometries = [shape(record.get('geometry', record)) for record in records]
    if any(geometry.geom_type not in ('Polygon', 'MultiPolygon') or geometry.is_empty
           or not geometry.is_valid for geometry in geometries):
        raise ValueError(f"{profile['id']}: invalid registered province geometry.")
    province = unary_union(geometries)
    west, south, east, north = province.bounds
    if not np.isfinite(province.bounds).all() or not (105 <= west < east <= 108 and 16 <= south < north <= 18.5):
        raise ValueError(f"{profile['id']}: selected province is outside the expected Quảng Trị region: {province.bounds}")
    if profile.get('bounds') and not np.allclose(profile['bounds'], province.bounds, rtol=0, atol=1e-8):
        raise ValueError(f"{profile['id']}: registered bounds differ from boundary geometry: {province.bounds}")
    return province, boundary_path


def refresh_native(profile, source_path):
    """Reuse only native raster acquisition; never recreate/register boundaries."""
    if __package__:
        from .prepare_territories import prepare_worldcover
    else:
        from prepare_territories import prepare_worldcover

    province, boundary_path = selected_province(profile)
    source_path = data_path(source_path)
    # Imported acquisition code has no import-time writes. Temporarily redirect
    # its provenance and output; do not invoke its boundary or catalogue routines.
    acquisition_globals = prepare_worldcover.__globals__
    prior_state, prior_raster = acquisition_globals['COVER_STATE'], acquisition_globals['POST_RASTER']
    acquisition_globals['COVER_STATE'] = NATIVE_STATE
    acquisition_globals['POST_RASTER'] = source_path
    try:
        record = prepare_worldcover(province, {'boundarySHA256': checksum(boundary_path)})
    finally:
        acquisition_globals['COVER_STATE'] = prior_state
        acquisition_globals['POST_RASTER'] = prior_raster
    record = {**record, 'boundaryPath': profile['boundaryPath'],
              'boundaryUrl': profile['boundaryUrl'], 'boundaryYear': boundary_year(profile),
              'boundarySource': profile.get('attribution', ''),
              'territory': profile['id'], 'observationYear': 2021}
    write_json(NATIVE_STATE, record)
    return record


def preflight(profile, source_path):
    province, boundary_path = selected_province(profile)
    west, south, east, north = province.bounds
    source_path = data_path(source_path)
    with rasterio.open(source_path) as source:
        if (not source.crs or source.crs != rasterio.crs.CRS.from_epsg(4326)
                or source.count != 1 or source.dtypes != ('uint8',) or source.nodata != 0):
            raise ValueError(f"{profile['id']}: expected one-band uint8 WGS84 WorldCover labels with nodata=0.")
        source_bounds = list(source.bounds)
        if not (source.bounds.left <= west < east <= source.bounds.right
                and source.bounds.bottom <= south < north <= source.bounds.top):
            raise ValueError(f"{profile['id']}: source rectangle {source_bounds} does not cover "
                             f"the full selected province {list(province.bounds)}. Prepare an expanded "
                             'local WorldCover mosaic and pass --pre-source or --post-source, or use --refresh-native. '
                             'No reclip outputs or catalogue changes were written.')
        source_metadata = {'path': relative(source_path), 'bounds': source_bounds,
                           'crs': source.crs.to_string(), 'resolution': list(source.res),
                           'shape': list(source.shape), 'nodata': source.nodata}
    return province, boundary_path, source_path, source_metadata


def prepare_mode(profile, checked, classes, maximum_dimension):
    province, boundary_path, source_path, source_metadata = checked
    project = Transformer.from_crs(4326, 3857, always_xy=True)
    inverse = Transformer.from_crs(3857, 4326, always_xy=True)
    projected = transform(project.transform, province)
    left, bottom, right, top = projected.bounds
    scale = maximum_dimension / max(right - left, top - bottom)
    width = max(1, round((right - left) * scale))
    height = max(1, round((top - bottom) * scale))
    grid = from_bounds(left, bottom, right, top, width, height)
    labels = np.zeros((height, width), dtype='uint8')
    with rasterio.open(source_path) as source:
        reproject(rasterio.band(source, 1), labels,
                  src_transform=source.transform, src_crs=source.crs,
                  dst_transform=grid, dst_crs='EPSG:3857',
                  src_nodata=0, dst_nodata=0, resampling=Resampling.nearest)
    inside = geometry_mask([mapping(projected)], labels.shape, grid, invert=True, all_touched=False)
    class_values = {int(item['value']) for item in classes}
    observed = {int(value) for value in np.unique(labels[inside])}
    if observed - {0, *class_values}:
        raise ValueError(f"{profile['id']}: source contains undocumented WorldCover class codes.")
    valid = inside & np.isin(labels, list(class_values))
    rgba = np.zeros((*labels.shape, 4), dtype='uint8')
    for item in classes:
        colour = [int(item['color'][index:index + 2], 16) for index in (1, 3, 5)]
        rgba[inside & (labels == int(item['value']))] = [*colour, 255]
    if not valid.any() or np.any(rgba[~inside, 3]):
        raise ValueError(f"{profile['id']}: invalid province display mask.")
    image = io.BytesIO()
    Image.fromarray(rgba).save(image, format='PNG', optimize=True)
    payload = image.getvalue()
    output = DATA / f"derived/worldcover-quang-tri-{profile['id']}.png"
    coordinates = [list(inverse.transform(left, top)), list(inverse.transform(right, top)),
                   list(inverse.transform(right, bottom)), list(inverse.transform(left, bottom))]
    bounds = [coordinates[0][0], coordinates[2][1], coordinates[2][0], coordinates[0][1]]
    source_metadata = {**source_metadata, 'sha256': checksum(source_path)}
    clip = {'status': 'ready', 'type': 'province-boundary', 'boundaryName': profile['name'],
            'boundaryId': profile.get('boundaryId', profile['id']), 'boundaryYear': boundary_year(profile),
            'boundaryPath': profile['boundaryPath'], 'boundaryUrl': profile['boundaryUrl'],
            'geometrySHA256': checksum(boundary_path), 'attribution': profile.get('attribution', ''),
            'rawSourceSHA256': source_metadata['sha256'], 'displaySHA256': hashlib.sha256(payload).hexdigest(),
            'displayCRS': 'EPSG:3857', 'resampling': 'nearest',
            'description': 'Display cropped to the selected, era-specific registered province boundary. WorldCover still describes 2021.'}
    mask_policy = {'geometry': profile['boundaryPath'], 'allTouched': False,
                   'pixelRule': 'Pixel centre inside selected registered province and valid WorldCover class',
                   'outsideProvinceAlpha': 0, 'nodataAlpha': 0}
    display_metadata = {'displayCRS': 'EPSG:3857', 'displayTransform': list(grid)[:6],
                        'displayShape': [height, width], 'displayResampling': 'nearest',
                        'displaySHA256': clip['displaySHA256'], 'maskPolicy': mask_policy}
    state = {'territory': profile['id'], 'boundaryPath': profile['boundaryPath'],
             'boundarySHA256': clip['geometrySHA256'], 'boundaryYear': boundary_year(profile),
             'boundaryBounds': list(province.bounds), 'source': source_metadata,
             'displayPath': relative(output), 'displayBounds': bounds, 'imageCoordinates': coordinates,
             **display_metadata, 'displayClip': clip,
             'validInsideProvincePixels': int(valid.sum()), 'missingInsideProvincePixels': int((inside & ~valid).sum()),
             'outsideProvincePixels': int((~inside).sum()),
             'checks': {'sourceRectangleCoversSelectedProvince': True, 'exteriorFullyTransparent': True,
                        'documentedClassesOnly': True, 'canonicalAnalyticalRastersUnchanged': True}}
    url = '/api/data/' + output.name
    override = {'imageUrl': url, 'imageCoordinates': coordinates, 'rasterCoordinates': coordinates,
                'bounds': bounds, 'displayBounds': bounds, 'displayClip': clip,
                'display_boundary_url': profile['boundaryUrl'], 'displayMetadata': display_metadata,
                'displayProvenancePath': relative(STATE),
                'render': {'type': 'image', 'url': url, 'coordinates': coordinates},
                'inspectionRasterPath': relative(source_path),
                'displayProcessingSteps': [
                    'Reprojected original WorldCover 2021 categorical labels to Web Mercator using nearest-neighbour sampling.',
                    'Masked valid labels to the registered boundary for the selected administrative era; no smoothing or guessed border segments.',
                    'Made every pixel outside that province and every source nodata pixel transparent.',
                ],
                'attribution': WORLD_COVER_ATTRIBUTION + '; boundary: ' + profile.get('attribution', '')}
    return state, override, output, payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check-only', action='store_true', help='Check geometry and source rectangles without writing output.')
    parser.add_argument('--refresh-native', action='store_true',
                        help='First rebuild the post-2025 original-grid mosaic from official COG windows; ignored by --check-only.')
    parser.add_argument('--pre-source', type=Path, default=DEFAULT_SOURCES['pre2025'])
    parser.add_argument('--post-source', type=Path, default=DEFAULT_SOURCES['post2025'])
    parser.add_argument('--maximum-dimension', type=int, default=2400)
    args = parser.parse_args()
    if not 256 <= args.maximum_dimension <= 6000:
        parser.error('--maximum-dimension must be between 256 and 6000 pixels.')
    manifest = json.loads(MANIFEST.read_text())
    profiles = {row['id']: row for row in manifest['territories']}
    sources = {'pre2025': args.pre_source, 'post2025': args.post_source}
    native_record = None
    if args.refresh_native and not args.check_only:
        native_record = refresh_native(profiles['post2025'], sources['post2025'])
    # Check both modes before preparing or replacing any image or metadata.
    checked = {mode: preflight(profiles[mode], sources[mode]) for mode in TERRITORIES}
    if args.check_only:
        print(json.dumps({mode: {'boundaryBounds': list(checked[mode][0].bounds),
                                  'source': checked[mode][3]} for mode in TERRITORIES}, ensure_ascii=False, indent=2))
        return
    layer = next(row for row in manifest['layers'] if row['id'] == 'esa-worldcover')
    prepared = {mode: prepare_mode(profiles[mode], checked[mode], layer['classes'], args.maximum_dimension)
                for mode in TERRITORIES}
    if native_record:
        source_hash = prepared['post2025'][0]['source']['sha256']
        if source_hash != native_record['analyticalSHA256']:
            raise ValueError('The refreshed native mosaic differs from its acquisition checksum.')
        prepared['post2025'][0]['checks']['canonicalAnalyticalRastersUnchanged'] = False
        prepared['post2025'][0]['nativeProvenancePath'] = relative(NATIVE_STATE)
        prepared['post2025'][1].update({
            'rasterPath': relative(data_path(sources['post2025'])),
            'checksum': source_hash, 'version': 'worldcover-2021-v200-' + source_hash[:12],
            'nativeProvenancePath': relative(NATIVE_STATE), 'provenancePath': relative(NATIVE_STATE),
        })
    # The prior manifests remain untouched; save the replaced active metadata here.
    previous = {'base': {key: layer.get(key) for key in ('displayClip', 'displayMetadata', 'imageUrl', 'inspectionRasterPath')},
                'territoryVariants': {mode: {key: variant.get(key) for key in ('displayClip', 'displayMetadata', 'imageUrl', 'inspectionRasterPath')}
                                      for mode, variant in layer.get('territoryVariants', {}).items()}}
    pre_analytical_note = ('The pre-2025 analytical raster retains the original study-area crop. '
                           'Map display and pixel inspection use the full original WorldCover tile.')
    limitations = [note for note in layer.get('limitations', [])
                   if not prior_boundary_claim(note) and note != pre_analytical_note]
    boundary_note = 'The selected province boundary changes map display extent. WorldCover remains a 2021 classification.'
    if boundary_note not in limitations:
        limitations.append(boundary_note)
    pre_limitations = [*limitations, pre_analytical_note]
    pre_processing = [note for note in layer.get('processing_steps', []) if not prior_boundary_claim(note)]
    for note in prepared['pre2025'][1]['displayProcessingSteps']:
        if note not in pre_processing:
            pre_processing.append(note)
    post_processing = ['Retained WorldCover 2021 categorical pixels on the original WGS84 grid in a rectangle covering the selected post-2025 province.',
                       *prepared['post2025'][1]['displayProcessingSteps']]
    for row in [*manifest['layers'], *manifest.get('sources', [])]:
        if row['id'] != 'esa-worldcover':
            continue
        row.update(prepared['pre2025'][1])
        row['limitations'] = pre_limitations
        row['processing_steps'] = pre_processing
        variants = row.setdefault('territoryVariants', {})
        if 'pre2025' in variants:
            variants['pre2025'].update(prepared['pre2025'][1])
            variants['pre2025']['limitations'] = pre_limitations
            variants['pre2025']['processing_steps'] = pre_processing
        variants.setdefault('post2025', {}).update(prepared['post2025'][1])
        variants['post2025']['limitations'] = limitations
        variants['post2025']['processing_steps'] = post_processing
    for mode in TERRITORIES:
        write_bytes(prepared[mode][2], prepared[mode][3])
    if native_record:
        # The ordinary reclip may normalize transparent RGB or change display
        # size. Keep the native receipt's display references consistent so its
        # checksum cache can safely reuse unchanged original-grid pixels.
        displayed = prepared['post2025'][0]
        native_record.update({
            'displayPath': displayed['displayPath'], 'displaySHA256': displayed['displaySHA256'],
            'displayShape': displayed['displayShape'], 'displayTransform': displayed['displayTransform'],
            'imageCoordinates': displayed['imageCoordinates'], 'bounds': displayed['displayBounds'],
            'outsideProvincePixels': displayed['outsideProvincePixels'],
            'validInsideProvincePixels': displayed['validInsideProvincePixels'],
            'missingInsideProvincePixels': displayed['missingInsideProvincePixels'],
            'displayPreparation': VERSION,
        })
        write_json(NATIVE_STATE, native_record)
    prepared_at = datetime.now(timezone.utc).isoformat()
    write_json(STATE, {'processingVersion': VERSION, 'preparedAt': prepared_at,
                       'priorActiveDisplayMetadata': previous,
                       'territories': {mode: prepared[mode][0] for mode in TERRITORIES}})
    manifest['generatedAt'] = prepared_at
    write_json(MANIFEST, manifest)
    print(json.dumps({'worldCoverDisplaysReady': True, 'provenancePath': relative(STATE),
                      'territories': {mode: {'displayUrl': prepared[mode][1]['imageUrl'],
                                             'boundarySHA256': prepared[mode][0]['boundarySHA256']}
                                      for mode in TERRITORIES}}, ensure_ascii=False))


if __name__ == '__main__':
    main()
