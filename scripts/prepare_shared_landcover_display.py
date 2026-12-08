#!/usr/bin/env python3
"""Give historical land use and WorldCover a shared, display-only broad legend.

Native raster labels, source legends, observation dates, analytical versions and
checksums are retained. Separate PNGs use categorical nearest-neighbour sampling
and the registered province mask. The crosswalk is a visual aid, not a land-use
change classification or a claim that the original classes are equivalent.
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path

import numpy as np
from PIL import Image
from pyproj import Transformer
import rasterio
from rasterio.features import geometry_mask
from rasterio.transform import from_bounds
from rasterio.warp import reproject, Resampling
from shapely.geometry import mapping, shape
from shapely.ops import transform

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
MANIFEST = DATA / 'manifest.json'
STATE = DATA / 'manifests/shared-landcover-display.json'
VERSION = 'land-cover-comparison-v1'
NOTE = ('Shared broad display groups. Original classes and dates differ; '
        'this is not a land-use change map.')
LEGEND = [
    {'value': 'woody', 'label': 'Woody vegetation', 'color': '#006400',
     'description': 'Trees, shrubs or brushwood'},
    {'value': 'crops', 'label': 'Cropland / rice', 'color': '#ffff4c',
     'description': 'Historical rice mapping; broader WorldCover cropland'},
    {'value': 'built', 'label': 'Built-up', 'color': '#fa0000'},
    {'value': 'wet', 'label': 'Wet / flooded land', 'color': '#f096ff',
     'description': 'Historical swamp or flooding; modern herbaceous wetland'},
    {'value': 'mangrove', 'label': 'Mangroves', 'color': '#0096a0'},
    {'value': 'water', 'label': 'Water', 'color': '#0064c8'},
    {'value': 'open', 'label': 'Open land', 'color': '#d6c7a3',
     'description': 'Grassland, bare ground or sand'},
    {'value': 'plantation', 'label': 'Plantations', 'color': '#aa7953',
     'sourceOnly': 'historical',
     'description': 'Mapped separately in the historical source only; WorldCover does not distinguish plantations'},
    {'value': 'snow', 'label': 'Snow / ice', 'color': '#f0f0f0',
     'sourceOnly': 'worldcover',
     'description': 'A separate WorldCover class; not separately mapped in the historical legend'},
    {'value': 'moss', 'label': 'Moss / lichen', 'color': '#c3d88b',
     'sourceOnly': 'worldcover',
     'description': 'A separate WorldCover class; not separately mapped in the historical legend'},
]
GROUPS = {item['value']: item for item in LEGEND}
CONFIG = {
    'historical-landuse-zenodo': {
        'short': 'historical',
        'groups': {1: 'built', 5: 'crops', 6: 'woody', 8: 'plantation',
                   9: 'wet', 10: 'wet', 11: 'mangrove', 12: 'water',
                   13: 'open', 14: 'open'},
    },
    'esa-worldcover': {
        'short': 'worldcover',
        'groups': {10: 'woody', 20: 'woody', 30: 'open', 40: 'crops',
                   50: 'built', 60: 'open', 70: 'snow', 80: 'water',
                   90: 'wet', 95: 'mangrove', 100: 'moss'},
    },
}
DISPLAY_FIELDS = {'imageUrl', 'imageCoordinates', 'rasterCoordinates', 'bounds',
                  'displayBounds', 'render', 'displayClip', 'displayMetadata',
                  'displayProvenancePath', 'displayProcessingSteps', 'displayLegend',
                  'displayClassGroups', 'displayLegendVersion', 'displayLegendNote', 'defaultOpacity'}


def relative(path):
    return str(Path(path).relative_to(ROOT))


def checksum(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    if isinstance(value, bytes):
        temporary.write_bytes(value)
    else:
        temporary.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':')))
    temporary.replace(path)


def local(value):
    path = (ROOT / value).resolve()
    if not path.is_relative_to(DATA.resolve()):
        raise ValueError('Source and boundary paths must remain within data/.')
    return path


def variant(row, era):
    result = {**row, **row.get('territoryVariants', {}).get('pre2025', {})}
    if era != 'pre2025':
        result.update(row.get('territoryVariants', {}).get(era, {}))
    return result


def analytical_signature(row):
    """Prove that registration changes only explicitly enumerated display keys."""
    return {key: ({era: analytical_signature(value) for era, value in item.items()}
                  if key == 'territoryVariants' else item)
            for key, item in row.items() if key not in DISPLAY_FIELDS}


def prepare(profile, layer, spec, original_reference):
    source_path = local(layer.get('inspectionRasterPath') or layer['rasterPath'])
    boundary_path = local(profile['boundaryPath'])
    collection = json.loads(boundary_path.read_text())
    if collection.get('type') != 'FeatureCollection' or len(collection.get('features', [])) != 1:
        raise ValueError('Expected one registered province feature.')
    province = shape(collection['features'][0]['geometry'])
    if province.is_empty or not province.is_valid:
        raise ValueError('The selected province geometry is invalid.')
    native_classes = layer.get('classes', [])
    defined_codes = {int(item['value']) for item in native_classes}
    if defined_codes != set(spec['groups']):
        raise ValueError('The display crosswalk does not cover exactly the registered native classes.')
    project = Transformer.from_crs(4326, 3857, always_xy=True)
    inverse = Transformer.from_crs(3857, 4326, always_xy=True)
    projected = transform(project.transform, province)
    left, bottom, right, top = projected.bounds
    scale = 2400 / max(right - left, top - bottom)
    width = max(1, round((right - left) * scale))
    height = max(1, round((top - bottom) * scale))
    grid = from_bounds(left, bottom, right, top, width, height)
    labels = np.zeros((height, width), dtype='uint8')
    with rasterio.open(source_path) as source:
        if source.count != 1 or source.dtypes != ('uint8',) or source.nodata != 0 or not source.crs:
            raise ValueError('Expected native one-band categorical labels with nodata=0.')
        reproject(rasterio.band(source, 1), labels,
                  src_transform=source.transform, src_crs=source.crs,
                  dst_transform=grid, dst_crs='EPSG:3857',
                  src_nodata=0, dst_nodata=0, resampling=Resampling.nearest)
        source_metadata = {'path': relative(source_path), 'sha256': checksum(source_path),
                           'crs': source.crs.to_string(), 'bounds': list(source.bounds),
                           'shape': list(source.shape), 'nodata': source.nodata}
    inside = geometry_mask([mapping(projected)], labels.shape, grid, invert=True, all_touched=False)
    observed = {int(value) for value in np.unique(labels[inside])}
    if observed - {0, *spec['groups']}:
        raise ValueError('An observed native code has no common display group.')
    rgba = np.zeros((*labels.shape, 4), dtype='uint8')
    for code, group_id in spec['groups'].items():
        color = GROUPS[group_id]['color']
        rgba[inside & (labels == code)] = [*(int(color[index:index + 2], 16) for index in (1, 3, 5)), 255]
    valid = inside & np.isin(labels, list(spec['groups']))
    if not valid.any() or np.any(rgba[~inside, 3]) or np.any(rgba[inside & (labels == 0), 3]):
        raise ValueError('Outside-province or source nodata pixels are not transparent.')
    for code in observed - {0}:
        expected = [*(int(GROUPS[spec['groups'][code]]['color'][index:index + 2], 16) for index in (1, 3, 5)), 255]
        if not np.all(rgba[inside & (labels == code)] == expected):
            raise ValueError('A native code did not receive its exact shared-legend colour.')
    buffer = io.BytesIO()
    Image.fromarray(rgba).save(buffer, format='PNG', optimize=True)
    payload = buffer.getvalue()
    output = DATA / f"derived/shared-landcover-{spec['short']}-{profile['id']}.png"
    coordinates = [list(inverse.transform(left, top)), list(inverse.transform(right, top)),
                   list(inverse.transform(right, bottom)), list(inverse.transform(left, bottom))]
    bounds = [coordinates[0][0], coordinates[2][1], coordinates[2][0], coordinates[0][1]]
    display_hash = hashlib.sha256(payload).hexdigest()
    original_url = original_reference.get('imageUrl')
    if not original_url or not original_url.startswith('/api/data/'):
        raise ValueError('The original local display image reference is unavailable.')
    original_path = DATA / 'derived' / original_url.removeprefix('/api/data/')
    original_rgba = np.asarray(Image.open(original_path).convert('RGBA'))
    if original_rgba.shape != rgba.shape or not np.array_equal(original_rgba[..., 3], rgba[..., 3]):
        raise ValueError('The shared legend changed the original display alpha/nodata mask.')
    metadata = {**layer.get('displayMetadata', {}),
                'displayCRS': 'EPSG:3857', 'displayTransform': list(grid)[:6],
                'displayShape': [height, width], 'displayResampling': 'nearest',
                'displaySHA256': display_hash, 'paletteVersion': VERSION,
                'classificationPurpose': 'Display-only broad groups; native classifications retained',
                'nativeCodeGroups': {str(code): group for code, group in spec['groups'].items()},
                'maskPolicy': {'geometry': profile['boundaryPath'], 'allTouched': False,
                               'outsideProvinceAlpha': 0, 'nodataAlpha': 0,
                               'pixelRule': 'Valid native pixel centre inside selected province'}}
    clip = {**layer.get('displayClip', {}), 'displaySHA256': display_hash,
            'paletteVersion': VERSION, 'displayCRS': 'EPSG:3857', 'resampling': 'nearest',
            'boundaryPath': profile['boundaryPath'], 'boundaryUrl': profile['boundaryUrl'],
            'geometrySHA256': checksum(boundary_path)}
    override = {'imageUrl': '/api/data/' + output.name, 'imageCoordinates': coordinates, 'defaultOpacity': 1.0,
                'rasterCoordinates': coordinates, 'bounds': bounds, 'displayBounds': bounds,
                'render': {'type': 'image', 'url': '/api/data/' + output.name, 'coordinates': coordinates},
                'displayClip': clip, 'displayMetadata': metadata, 'displayProvenancePath': relative(STATE),
                'displayLegend': LEGEND, 'displayClassGroups': metadata['nativeCodeGroups'],
                'displayLegendVersion': VERSION, 'displayLegendNote': NOTE,
                'displayProcessingSteps': [
                    'Read the existing native categorical source without changing its labels or source legend.',
                    'Sampled native classes with nearest-neighbour reprojection into the shared province display grid.',
                    'Applied the explicit common broad display crosswalk; no historical-to-modern change was calculated.',
                    'Made source nodata and every pixel outside the selected province transparent.',
                ]}
    record = {'territory': profile['id'], 'layerId': layer['id'], 'source': source_metadata,
              'boundaryPath': profile['boundaryPath'], 'boundarySHA256': checksum(boundary_path),
              'displayPath': relative(output), 'displayBounds': bounds, 'imageCoordinates': coordinates,
              **metadata, 'displayClip': clip,
              'observedNativeCodes': sorted(observed - {0}),
              'validInsideProvincePixels': int(valid.sum()),
              'missingInsideProvincePixels': int((inside & ~valid).sum()),
              'outsideProvincePixels': int((~inside).sum()),
              'originalDisplayPath': relative(original_path),
              'originalDisplaySHA256': checksum(original_path),
              'originalAlphaSHA256': hashlib.sha256(original_rgba[..., 3].tobytes()).hexdigest(),
              'checks': {'allRegisteredClassesMapped': True, 'allObservedClassesMapped': True,
                         'allRenderedPixelsMatchLegend': True, 'outsideFullyTransparent': True,
                         'sourceNodataTransparent': True, 'originalAlphaPreservedExactly': True}}
    return override, record, output, payload


def main():
    initial_hash = checksum(MANIFEST)
    manifest = json.loads(MANIFEST.read_text())
    before = copy.deepcopy(manifest)
    profiles = {profile['id']: profile for profile in manifest['territories']}
    layers = {row['id']: row for row in manifest['layers'] if row['id'] in CONFIG}
    if set(layers) != set(CONFIG) or not {'pre2025', 'post2025'}.issubset(profiles):
        raise ValueError('Both research layers and both territory profiles must be registered.')
    source_paths = {local(value) for row in layers.values()
                    for era in ('pre2025', 'post2025')
                    for key in ('rasterPath', 'inspectionRasterPath')
                    if (value := variant(row, era).get(key))}
    native_before = {relative(path): checksum(path) for path in source_paths}
    previous_state = json.loads(STATE.read_text()) if STATE.exists() else None
    original_references = (previous_state or {}).get('originalDisplayReferences') or {
        era: {identifier: {key: variant(row, era).get(key)
                           for key in ('imageUrl', 'imageCoordinates', 'displayClip', 'displayMetadata', 'displayProvenancePath')}
              for identifier, row in layers.items()}
        for era in ('pre2025', 'post2025')}
    prepared = {era: {identifier: prepare(profiles[era], variant(row, era), CONFIG[identifier], original_references[era][identifier])
                      for identifier, row in layers.items()}
                for era in ('pre2025', 'post2025')}
    for row in [*manifest['layers'], *manifest.get('sources', [])]:
        if row['id'] not in CONFIG:
            continue
        row.update(prepared['pre2025'][row['id']][0])
        variants = row.setdefault('territoryVariants', {})
        if 'pre2025' in variants:
            variants['pre2025'].update(prepared['pre2025'][row['id']][0])
        variants.setdefault('post2025', {}).update(prepared['post2025'][row['id']][0])
    for collection in ('layers', 'sources'):
        old_rows = {row['id']: row for row in before.get(collection, [])}
        for row in manifest.get(collection, []):
            if analytical_signature(row) != analytical_signature(old_rows[row['id']]):
                raise ValueError('Non-display metadata changed while applying the common legend.')
    native_after = {relative(path): checksum(path) for path in source_paths}
    if native_before != native_after:
        raise ValueError('A native raster changed during display preparation.')
    if checksum(MANIFEST) != initial_hash:
        raise ValueError('The manifest changed concurrently; rerun to preserve those changes.')
    previous_display = (previous_state or {}).get('originalDisplayReferences') or {
        era: {identifier: {key: variant(row, era).get(key)
                           for key in ('imageUrl', 'imageCoordinates', 'displayClip', 'displayMetadata', 'displayProvenancePath')}
              for identifier, row in layers.items()}
        for era in ('pre2025', 'post2025')}
    # References above must describe the source record before registration.
    if not previous_state:
        original_layers = {row['id']: row for row in before['layers'] if row['id'] in CONFIG}
        previous_display = {
            era: {identifier: {key: variant(row, era).get(key)
                               for key in ('imageUrl', 'imageCoordinates', 'displayClip', 'displayMetadata', 'displayProvenancePath')}
                  for identifier, row in original_layers.items()}
            for era in ('pre2025', 'post2025')}
    for modes in prepared.values():
        for _, _, output, payload in modes.values():
            save(output, payload)
    now = datetime.now(timezone.utc).isoformat()
    state = {'version': VERSION, 'preparedAt': now, 'purpose': 'Shared display legend only',
             'note': NOTE, 'displayLegend': LEGEND,
             'crosswalk': {identifier: {str(code): group for code, group in spec['groups'].items()}
                          for identifier, spec in CONFIG.items()},
             'sourceOnlyMeaning': 'Not separately mapped by the other source; not evidence of absence.',
             'nativeBefore': native_before, 'nativeAfter': native_after,
             'originalClassDefinitions': {row['id']: row['classes'] for row in before['layers'] if row['id'] in CONFIG},
             'originalDisplayReferences': previous_display,
             'territories': {era: {identifier: result[1] for identifier, result in modes.items()}
                             for era, modes in prepared.items()},
             'checks': {'nativeRastersUnchanged': True, 'nativeClassDefinitionsUnchanged': True,
                        'analyticalVersionsAndChecksumsUnchanged': True, 'sameLegendAcrossBothLayersAndEras': True}}
    save(STATE, state)
    manifest['generatedAt'] = now
    save(MANIFEST, manifest)
    print(json.dumps({'sharedLegendReady': True, 'version': VERSION,
                      'territories': {era: {identifier: record[1]['displaySHA256'] for identifier, record in modes.items()}
                                      for era, modes in prepared.items()}}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
