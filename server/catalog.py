from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
DERIVED = DATA / 'derived'
RESULTS = DATA / 'results'
TERRITORY_IDS = ('pre2025', 'post2025')


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except FileNotFoundError:
        return default


def manifest():
    return read_json(DATA / 'manifest.json', {})


def local_path(value):
    if not value or not isinstance(value, str):
        return None
    path = (ROOT / value).resolve()
    if not path.is_relative_to(DATA.resolve()):
        raise ValueError('Dataset paths must remain inside data/.')
    return path


def territory_variant(layer, territory):
    variants = layer.get('territoryVariants', {})
    original = {**layer, **variants.get('pre2025', {})}
    if territory == 'pre2025':
        return original
    variant = variants.get(territory)
    if variant:
        candidate = {**original, **variant}
        paths = [variant[key] for key in ('canonicalPath', 'indexPath', 'rasterPath') if variant.get(key)]
        try:
            ready = candidate.get('acquisition') == 'ready' and all(local_path(path).is_file() for path in paths)
        except (OSError, ValueError):
            ready = False
        if ready:
            candidate.setdefault('territoryCoverage', {
                'status': 'limited', 'message': 'Coverage for the selected province boundary has not been verified.',
            })
            return candidate
    if original.get('capabilities', {}).get('canRender'):
        original['territoryCoverage'] = {
            'status': 'limited',
            'message': 'This layer retains its acquired pre-2025 coverage. Additional coverage for the expanded province is unavailable.',
        }
    return original


def catalog(territory='pre2025'):
    if territory not in TERRITORY_IDS:
        raise ValueError('Unknown province territory.')
    seed = read_json(ROOT / 'handoff/source_catalog.seed.json')
    runtime = manifest()
    territories = runtime.get('territories', [])
    selected_territory = next((row for row in territories if row['id'] == territory), {'id': territory, 'available': False})
    layers = runtime.get('layers', [])
    if isinstance(layers, dict):
        layers = [dict(value, id=key) for key, value in layers.items()]
    layers = [territory_variant(layer, territory) for layer in layers]
    by_id = {row['id']: row for row in layers}
    extra_sources = runtime.get('sources', [])
    if isinstance(extra_sources, dict):
        extra_sources = [dict(value, id=key) for key, value in extra_sources.items()]
    source_updates = {row['id']: row for row in extra_sources}
    catalogue_rows = {row['id']: row for row in seed['sources']}
    for row in [*extra_sources, *layers]:
        catalogue_rows.setdefault(row['id'], row)
    sources = []
    for source in catalogue_rows.values():
        access = source.get('catalogue_access', source.get('access', 'Unknown'))
        source = {**source, 'access': access.lower(), **source_updates.get(source['id'], {}), **by_id.get(source['id'], {})}
        source.setdefault('catalogue_access', source['access'].title())
        source.setdefault('suggested_resource_kind', 'dataset_candidate')
        source.setdefault('acquisition', 'not_attempted')
        source.setdefault('dataNature', 'document' if source['suggested_resource_kind'] in ('document', 'document_collection', 'code_repository', 'workflow', 'planned_fieldwork') else 'unknown')
        source.setdefault('description', 'Catalogue source awaiting asset-level validation.')
        source.setdefault('limitations', ['Source-access confidence is editorial metadata, not measurement uncertainty.'])
        source['capabilities'] = source.get('capabilities', {key: False for key in ('canRender', 'canInspect', 'canAnalyze')})
        if source['acquisition'] != 'ready':
            source['capabilities'] = {key: False for key in ('canRender', 'canInspect', 'canAnalyze')}
        source['canRender'] = source['capabilities']['canRender']
        source['canInspect'] = source['capabilities']['canInspect']
        source['canAnalyze'] = source['capabilities']['canAnalyze']
        sources.append(source)
    # Display-only supplemental geometry stays in its dedicated runtime fields.
    sources_by_id = {source['id']: source for source in sources}
    normal_layers = []
    for layer in layers:
        item = {**sources_by_id.get(layer['id'], {}), **layer}
        if item.get('geojsonUrl'):
            item.setdefault('render', {'type': 'geojson', 'url': item['geojsonUrl']})
        normal_layers.append(item)
    report = read_json(ROOT / 'DATA_ACCESS_REPORT.json', {})
    return {
        'sources': sources,
        'layers': normal_layers,
        'sourceCount': len(sources),
        'clusterOrder': seed['cluster_order'],
        'catalogueSnapshot': seed['snapshot_date'],
        'territories': territories,
        'territory': selected_territory,
        'studyCoverage': runtime.get('studyCoverage'),
        'provinceBoundary': selected_territory if selected_territory.get('boundaryPath') else runtime.get('provinceBoundary'),
        'initialBounds': selected_territory.get('bounds') or runtime.get('initialBounds') or runtime.get('bounds') or next((l.get('bounds') for l in normal_layers if l.get('bounds')), None),
        'notice': 'Historical evidence and research overlays — not a current UXO or safe-land map.',
        'report': report,
    }


def layer_by_id(layer_id, territory='pre2025'):
    return next((layer for layer in catalog(territory)['layers'] if layer['id'] == layer_id), None)
