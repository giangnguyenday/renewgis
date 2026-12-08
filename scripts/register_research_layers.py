#!/usr/bin/env python3
"""Register verified JRC water/forest preparations without touching native data."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
RESEARCH_IDS = {'npa-us-bombing-quang-tri', 'zenodo-crater-predictions',
                'historical-landuse-zenodo', 'esa-worldcover', 'jrc-water-occurrence',
                'jrc-water-transitions', 'jrc-tropical-moist-forest'}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def local(value):
    path = (ROOT / value).resolve()
    if not path.is_relative_to(DATA.resolve()) or not path.is_file():
        raise ValueError('A verified local data asset is required: ' + str(value))
    return path


def write(path, value):
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':')))
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--available', action='store_true', help='Register only preparations currently available.')
    args = parser.parse_args()
    manifest_path = DATA / 'manifest.json'
    manifest = json.loads(manifest_path.read_text())
    profiles = {profile['id']: profile for profile in manifest['territories']}
    incoming, receipts = [], []
    for filename, key in [('jrc-surface-water.json', 'layers'), ('jrc-tmf.json', 'layer')]:
        path = DATA / 'manifests' / filename
        if not path.exists() and args.available:
            continue
        content = json.loads(path.read_text())
        definitions = content[key] if key == 'layers' else [content[key]]
        incoming.extend(definitions)
        receipts.append({'path': str(path.relative_to(ROOT)), 'sha256': sha(path)})
    if not incoming:
        raise ValueError('No prepared research layers are available.')
    ids = [layer['id'] for layer in incoming]
    if len(set(ids)) != len(ids) or set(ids) - RESEARCH_IDS:
        raise ValueError('The preparation contains conflicting or unsupported layer IDs.')
    for layer in incoming:
        if layer.get('acquisition') != 'ready':
            raise ValueError('A preparation has not completed: ' + layer['id'])
        layer['canCompareAreas'] = True
        layer.setdefault('defaultVisible', False)
        for era in ('pre2025', 'post2025'):
            variant = {**layer, **layer.get('territoryVariants', {}).get(era, {})}
            raster = local(variant['rasterPath'])
            if not variant.get('checksum') or sha(raster) != variant['checksum']:
                raise ValueError('Native raster differs from its preparation checksum: ' + layer['id'])
            local(variant.get('inspectionRasterPath', variant['rasterPath']))
            clip = variant['displayClip']
            if clip['boundaryPath'] != profiles[era]['boundaryPath']:
                raise ValueError('The layer uses a different province boundary: ' + layer['id'])
            if clip['geometrySHA256'] != sha(local(clip['boundaryPath'])):
                raise ValueError('The layer mask predates the active province boundary: ' + layer['id'])
            url = variant.get('imageUrl') or variant['render']['url']
            if not url.startswith('/api/data/'):
                raise ValueError('A prepared local display image is required.')
            image = DATA / 'derived' / Path(url).name
            if not image.is_file() or sha(image) != clip['displaySHA256']:
                raise ValueError('Display image differs from its preparation checksum: ' + layer['id'])
    existing = [layer for layer in manifest['layers'] if layer['id'] not in ids]
    position = next((index for index, layer in enumerate(existing)
                     if layer['id'] == 'quang-tri-districts-pre2025'), len(existing))
    manifest['layers'] = existing[:position] + incoming + existing[position:]
    manifest['sources'] = [source for source in manifest.get('sources', []) if source['id'] not in ids] + incoming
    if {'jrc-water-occurrence', 'jrc-water-transitions'}.issubset(ids):
        parent = {'id': 'jrc-global-surface-water', 'name': 'JRC · Global Surface Water collection',
                  'cluster': 'Water', 'importance': 2, 'access': 'public', 'acquisition': 'ready',
                  'capabilities': {'canRender': False, 'canInspect': False, 'canAnalyze': False},
                  'suggested_resource_kind': 'document', 'dataNature': 'document',
                  'source_url': 'https://global-surface-water.appspot.com/download',
                  'publisher': 'European Commission JRC / Google', 'observation_period': '1984–2024',
                  'release_version': 'GSW v1.5 · 2024',
                  'license': 'Copernicus data, free use with required attribution to EC JRC/Google',
                  'linkedLayerIds': ['jrc-water-occurrence', 'jrc-water-transitions'],
                  'description': 'The water-frequency and water-change layers from this collection are prepared for the map, inspection and administrative-area comparison.',
                  'access_result': 'Both linked native raster layers are prepared locally.',
                  'provenancePath': 'data/manifests/jrc-surface-water.json'}
        manifest['sources'] = [source for source in manifest['sources'] if source['id'] != parent['id']] + [parent]
    for row in [*manifest['layers'], *manifest['sources']]:
        if row['id'] in RESEARCH_IDS and (row.get('rasterPath') or row['id'] in ('npa-us-bombing-quang-tri', 'zenodo-crater-predictions')):
            row['canCompareAreas'] = True
    prepared_at = datetime.now(timezone.utc).isoformat()
    manifest['generatedAt'] = prepared_at
    write(manifest_path, manifest)
    write(DATA / 'manifests/research-layer-registration.json',
          {'registeredAt': prepared_at, 'sourceManifests': receipts, 'registeredLayerIds': ids})
    print(json.dumps({'registeredLayerIds': ids, 'readyLayerCount': sum(layer.get('acquisition') == 'ready' and layer.get('capabilities', {}).get('canRender', False) for layer in manifest['layers'])}))


if __name__ == '__main__':
    main()
