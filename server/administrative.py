"""Canonical administrative-area summaries compared with their selected province.

These calculations use original point indexes and native raster pixels,
never display images or rendered map features. Each dataset keeps its own date,
coverage and denominator; different historical/modern legends are not subtracted.
"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import numpy as np
from shapely import intersects_xy
from shapely.geometry import mapping, shape
from shapely.ops import transform, unary_union

from . import analysis
from .catalog import RESULTS, TERRITORY_IDS, catalog, local_path
from .points import bbox_indices, index as point_index

METHOD_VERSION = 'renew-administrative-comparison-v1.1.0'
ADMIN_LAYER_ID = 'quang-tri-districts-pre2025'
RESEARCH_IDS = ('npa-us-bombing-quang-tri', 'zenodo-crater-predictions',
                'historical-landuse-zenodo', 'esa-worldcover',
                'jrc-water-occurrence', 'jrc-water-transitions', 'jrc-tropical-moist-forest')


def fingerprint(path):
    path = Path(path)
    stat = path.stat()
    return analysis.file_fingerprint(str(path), stat.st_mtime_ns, stat.st_size)


def polygon_area(geometry):
    return transform(analysis.PROJECT, geometry).area / 1e6


def _canonical_unit(layer, unit_id):
    path = local_path(layer.get('canonicalPath'))
    if not path or not path.is_file():
        raise analysis.AnalysisError('The administrative source is unavailable.', 'unavailable_input')
    collection = json.loads(path.read_text())
    source_crs = collection.get('crs', {}).get('properties', {}).get('name', 'EPSG:4326')
    if not analysis.CRS.from_user_input(source_crs).equals(analysis.CRS.from_epsg(4326), ignore_axis_order=True):
        raise analysis.AnalysisError('The administrative source must use WGS84.', 'invalid_crs')
    matches = [feature for feature in collection.get('features', [])
               if str(feature.get('id', feature.get('properties', {}).get('record_id', ''))) == unit_id]
    if len(matches) != 1:
        raise analysis.AnalysisError('Choose an administrative unit from the selected territory.', 'unknown_administrative_unit')
    feature = matches[0]
    geometry = analysis.parse_aoi(feature['geometry'])
    return feature, geometry, path


def _input(layer, raster=False):
    paths = {}
    keys = ('indexPath', 'canonicalPath') if not raster else ('rasterPath',)
    for key in keys:
        value = layer.get(key)
        path = local_path(value)
        if path and path.is_file():
            paths[key] = fingerprint(path)
    if not paths:
        raise analysis.AnalysisError('A selected source has no validated local analytical asset.', 'unavailable_input')
    result = {'id': layer['id'], 'version': layer.get('version', layer.get('release_version')),
            'checksum': layer.get('checksum'), 'observationPeriod': layer.get('observation_period'),
            'artifactSha256': paths, 'summaryRasterPath': layer.get('rasterPath') if raster else None,
            'territoryCoverage': layer.get('territoryCoverage')}
    if raster:
        result['measurement'] = {key: layer.get(key) for key in ('rasterKind', 'unit', 'validRange', 'valueRange',
                                                               'valueScale', 'valueOffset', 'nodata', 'classes')}
    return result


def _point_count(layer, geometry):
    arrays = point_index(layer)
    if arrays is not None:
        candidates = bbox_indices(arrays, geometry.bounds)
        included = intersects_xy(geometry, arrays['longitude'][candidates], arrays['latitude'][candidates])
        return int(np.count_nonzero(included))
    features, _ = analysis.canonical_features(layer)
    coordinates = np.asarray([feature['geometry']['coordinates'] for feature in features], dtype=float)
    return int(np.count_nonzero(intersects_xy(geometry, coordinates[:, 0], coordinates[:, 1]))) if len(coordinates) else 0


def _study_geometry(context):
    coverage = context.get('studyCoverage')
    if not coverage or not coverage.get('verified'):
        return None
    value = coverage.get('geometry')
    if value is None and coverage.get('path'):
        value = json.loads(local_path(coverage['path']).read_text())
    return analysis.parse_aoi(value, apply_area_limit=False) if value else None


def _point_summary(layer, geometry, context):
    count = _point_count(layer, geometry)
    result = {'count': count, 'coveragePercent': None, 'status': 'partial',
              'notes': ['Counts are source records inside this area. Source completeness is not established.']}
    if layer['id'] == 'zenodo-crater-predictions':
        footprint = _study_geometry(context)
        if footprint is None:
            result['notes'] = ['Verified historical imagery coverage is unavailable. A count does not establish detection completeness.']
        else:
            shared = geometry.intersection(footprint)
            shared_area = polygon_area(shared) if not shared.is_empty else 0.0
            percent = min(100.0, 100 * shared_area / polygon_area(geometry))
            result.update({'coveragePercent': percent, 'coveredAreaKm2': shared_area,
                           'status': 'available' if percent >= 99.999 else 'partial' if shared_area else 'unavailable'})
            result['notes'] = ['Coverage means the part of this area intersecting the verified historical imagery footprint; detection completeness is not known.']
            if not shared_area:
                result.update({'count': None, 'observedRecordCount': count})
                result['notes'].append('This area is outside verified imagery coverage. Missing crater data is not a measured zero.')
            elif percent < 99.999:
                result['notes'].append('Only part of this area has verified imagery coverage; do not read this count as a complete district or province inventory.')
    else:
        result['notes'].append('A source entry is not a count of individual bombs or a unique bombing event. A zero count does not establish that bombing never occurred.')
    return result


def _raster_summary(layer, geometry):
    try:
        composition = analysis.raster_composition(layer, geometry)
    except analysis.AnalysisError as exc:
        if exc.code != 'no_coverage':
            raise
        composition = None
    if not composition or not composition['validPixels'] or not composition['validAreaM2']:
        return {'areaKm2': None, 'coveragePercent': 0.0, 'validPixels': 0, 'classes': [],
                'status': 'unavailable', 'notes': ['No usable categorical pixels cover this area. Missing data is not a land-cover class or a measured zero.']}
    valid_area = composition['validAreaM2']
    coverage = min(100.0, 100 * valid_area / composition['requestedAreaM2'])
    classes = []
    for value, definition in sorted(analysis._class_map(layer).items()):
        area = composition['areaByClassM2'].get(value, 0.0)
        classes.append({'value': value, 'label': definition.get('label', str(value)),
                        'color': definition.get('color'), 'areaKm2': area / 1e6,
                        'sharePercent': 100 * area / valid_area,
                        'pixels': composition['pixelsByClass'].get(value, 0)})
    return {'areaKm2': valid_area / 1e6, 'coveragePercent': coverage,
            'validPixels': composition['validPixels'], 'nodataPixels': composition['nodataPixels'],
            'unknownClassPixels': composition['unknownClassPixels'], 'classes': classes,
            'status': 'available' if coverage >= 99.9 else 'partial',
            'notes': ['Class shares use only the area with valid labels in this same source.',
                      'Coverage uses valid native pixel area divided by the selected polygon area; border pixels use their centres.']}


def _continuous_summary(layer, geometry):
    try:
        summary = analysis.raster_statistics(layer, geometry)
    except analysis.AnalysisError as exc:
        if exc.code != 'no_coverage':
            raise
        summary = None
    notes = [
        'The mean is weighted by the native pixel area and includes valid zero values.',
        'Coverage is the geometric source overlap times the native valid-pixel fraction. Nodata and out-of-range values are excluded.',
    ]
    if layer['id'] == 'jrc-water-occurrence':
        notes.append('Water occurrence describes detection frequency across the source time series, not a current water level or the share of this area covered by water on a particular date. Valid pixels where water was never detected remain in the mean.')
    if layer.get('valueMeaning'):
        notes.insert(0, layer['valueMeaning'])
    if not summary or not summary['validPixels'] or not summary['validAreaM2']:
        return {'mean': None, 'min': None, 'max': None, 'unit': layer.get('unit', 'source units'),
                'areaKm2': None, 'validAreaKm2': None, 'coveragePercent': 0.0, 'validPixels': 0,
                'nodataPixels': summary.get('nodataPixels', 0) if summary else 0,
                'invalidValuePixels': summary.get('invalidValuePixels', 0) if summary else 0,
                'status': 'unavailable', 'notes': [*notes, 'No usable native source values cover this area. Unavailable observations do not establish absence.']}
    coverage = summary['coveragePercent']
    return {key: summary[key] for key in ('mean', 'min', 'max', 'unit', 'coveragePercent', 'validPixels', 'nodataPixels', 'invalidValuePixels')} | {
        'areaKm2': summary['validAreaM2'] / 1e6, 'validAreaKm2': summary['validAreaM2'] / 1e6,
        'status': 'available' if coverage >= 99.9 else 'partial', 'notes': notes}


def _summary(layer, geometry, context):
    if analysis.is_continuous_raster(layer):
        return _continuous_summary(layer, geometry)
    return _raster_summary(layer, geometry) if layer.get('rasterPath') else _point_summary(layer, geometry, context)


def _save_json(path, value):
    analysis.atomic_text(path, json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':')))


def analyze_administrative(unit_id, layer_ids=None, territory='pre2025'):
    if territory not in TERRITORY_IDS:
        raise analysis.AnalysisError('Choose a supported province territory.', 'unknown_territory')
    if not isinstance(unit_id, str) or not unit_id:
        raise analysis.AnalysisError('Choose an administrative area on the map.', 'unknown_administrative_unit')
    context = catalog() if territory == 'pre2025' else catalog(territory)
    by_id = {layer['id']: layer for layer in context['layers']}
    admin = by_id.get(ADMIN_LAYER_ID)
    if not admin or admin.get('acquisition') != 'ready':
        raise analysis.AnalysisError('The administrative boundary layer is unavailable.', 'unavailable_input')
    selected_ids = list(layer_ids) if layer_ids is not None else [identifier for identifier in RESEARCH_IDS
                                                               if identifier in by_id and by_id[identifier].get('acquisition') == 'ready']
    if not selected_ids:
        raise analysis.AnalysisError('Choose at least one research layer for this area.', 'no_layers')
    if len(selected_ids) != len(set(selected_ids)):
        raise analysis.AnalysisError('Choose each research layer once.', 'duplicate_layers')
    if any(identifier not in RESEARCH_IDS or identifier not in by_id for identifier in selected_ids):
        raise analysis.AnalysisError('This layer is not supported for administrative comparison.', 'unknown_layer')
    layers = []
    for identifier in sorted(selected_ids):
        layer = by_id[identifier]
        if layer.get('acquisition') != 'ready':
            raise analysis.AnalysisError('A selected source is unavailable.', 'unavailable_input')
        # Province and unit summaries use the same acquired full native raster.
        # In particular pre-2025 WorldCover does not use the old study-area crop.
        if layer.get('rasterPath'):
            layer = {**layer, 'rasterPath': layer.get('inspectionRasterPath') or layer['rasterPath']}
        layers.append(layer)
    feature, source_unit, admin_path = _canonical_unit(admin, unit_id)
    profile = {**context.get('territory', {}), 'id': territory}
    boundary_path = local_path(profile.get('boundaryPath'))
    if not boundary_path or not boundary_path.is_file():
        raise analysis.AnalysisError('The selected province boundary is unavailable.', 'unavailable_territory_boundary')
    province = analysis.territory_boundary(str(boundary_path), boundary_path.stat().st_mtime_ns)
    unit_geometry = source_unit.intersection(province)
    if unit_geometry.geom_type == 'GeometryCollection':
        unit_geometry = unary_union([part for part in unit_geometry.geoms if part.geom_type in ('Polygon', 'MultiPolygon')])
    unit_geometry = analysis.parse_aoi(mapping(unit_geometry))
    profile['boundarySha256'] = fingerprint(boundary_path)
    properties = feature.get('properties', {})
    unit = {'id': unit_id, 'unitId': unit_id,
            'name': properties.get('nativeName') or properties.get('ten_huyen') or properties.get('ten_xa') or unit_id,
            'type': properties.get('loai') or properties.get('officialUnitType') or 'Administrative unit',
            'areaKm2': polygon_area(unit_geometry), 'territoryId': territory,
            'sourceAreaKm2': properties.get('dtich_km2'), 'sourceProperties': properties}
    province_info = {'id': territory, 'name': profile.get('name', 'Quảng Trị'),
                     'areaKm2': polygon_area(province), 'territoryId': territory}
    versions = [_input(layer, bool(layer.get('rasterPath'))) for layer in layers]
    admin_version = _input(admin)
    versions.append(admin_version)
    base_key = {'method': METHOD_VERSION, 'territory': profile, 'studyCoverage': context.get('studyCoverage')}
    input_hash = analysis.digest({**base_key, 'inputs': versions, 'unitId': unit_id, 'aoi': mapping(unit_geometry)})
    analysis_id = 'analysis-' + input_hash[:24]
    RESULTS.mkdir(parents=True, exist_ok=True)
    result_path = RESULTS / (analysis_id + '.json')
    if result_path.is_file():
        result = json.loads(result_path.read_text())
        result['cached'] = True
        return result
    rows, metrics = [], []
    canonical_url = f'/api/analysis/{analysis_id}/aoi'
    province_url = f'/api/analysis/{analysis_id}/province-aoi'

    def add_metric(identifier, label, value, units, source_ids, level='unit', **extra):
        if value is None:
            return
        metrics.append(analysis.metric(identifier, label, value, units, source_ids,
                       comparisonLevel=level, supportingFeatureIds=[], supportingGridIds=[],
                       supportingSelection={'scope': 'administrative', 'unitId': unit_id,
                                            'comparisonLevel': level,
                                            'canonicalAoiUrl': province_url if level == 'province' else canonical_url}, **extra))

    add_metric('administrative-unit-area', unit['name'] + ' selected area', unit['areaKm2'], 'km²', [ADMIN_LAYER_ID])
    add_metric('administrative-province-area', province_info['name'] + ' province area', province_info['areaKm2'], 'km²', [ADMIN_LAYER_ID], level='province')
    for layer, version in zip(layers, versions):
        province_key = analysis.digest({**base_key, 'input': version})
        baseline_path = RESULTS / ('administrative-province-' + province_key + '.json')
        if baseline_path.is_file():
            province_result = json.loads(baseline_path.read_text())
        else:
            province_result = _summary(layer, province, context)
            _save_json(baseline_path, province_result)
        unit_result = _summary(layer, unit_geometry, context)
        raster = bool(layer.get('rasterPath'))
        continuous = analysis.is_continuous_raster(layer)
        quantity = 'areaKm2' if raster else 'count'
        numerator, denominator = unit_result.get(quantity), province_result.get(quantity)
        share = None if continuous else 100 * numerator / denominator if numerator is not None and denominator else None
        row_notes = list(dict.fromkeys([*unit_result.get('notes', []), *province_result.get('notes', [])]))
        if raster and layer['id'] == 'historical-landuse-zenodo':
            row_notes.append('Historical classes differ from WorldCover. This comparison is within the historical source only; it does not measure land-use change.')
        status = unit_result['status']
        rows.append({'id': layer['id'], 'name': layer['name'], 'period': layer.get('observation_period'),
                     'kind': 'continuous' if continuous else 'raster' if raster else 'points', 'unit': unit_result, 'province': province_result,
                     'sharePercent': share, 'status': status, 'notes': row_notes})
        for level, summary in [('unit', unit_result), ('province', province_result)]:
            label = unit['name'] if level == 'unit' else province_info['name']
            source_ids = [layer['id'], ADMIN_LAYER_ID]
            if continuous:
                for statistic, caption in [('mean', 'Mean'), ('min', 'Minimum'), ('max', 'Maximum')]:
                    add_metric(f'{layer["id"]}-{level}-{statistic}', label + ' · ' + caption + ' ' + layer['name'],
                               summary.get(statistic), summary.get('unit', layer.get('unit', 'source units')), source_ids,
                               level=level, coveragePercent=summary.get('coveragePercent'), status=summary['status'],
                               weighting='Native pixel-area weighted' if statistic == 'mean' else 'Native source values')
                add_metric(f'{layer["id"]}-{level}-valid-area', label + ' · Valid source coverage area',
                           summary.get('areaKm2'), 'km²', source_ids, level=level,
                           coveragePercent=summary.get('coveragePercent'), status=summary['status'])
                continue
            add_metric(f'{layer["id"]}-{level}-{quantity}', label + ' · ' + layer['name'],
                       summary.get(quantity), 'km²' if raster else 'records', source_ids, level=level,
                       coveragePercent=summary.get('coveragePercent'), status=summary['status'],
                       denominatorLabel='Area with valid categorical labels' if raster else 'Source entries inside this polygon')
            if raster:
                for category in summary.get('classes', []):
                    add_metric(f'{layer["id"]}-{level}-class-{category["value"]}', label + ' · ' + category['label'],
                               category['areaKm2'], 'km²', source_ids, level=level, classValue=category['value'],
                               numerator=category['areaKm2'], denominator=summary['areaKm2'], denominatorUnit='km²',
                               sharePercent=category['sharePercent'], coveragePercent=summary['coveragePercent'], status=summary['status'])
        add_metric(layer['id'] + '-province-share', unit['name'] + ' share of mapped province ' + ('area' if raster else 'records'),
                   share, '%', [layer['id'], ADMIN_LAYER_ID], numerator=numerator, denominator=denominator,
                   status=status, denominatorLabel='Province valid-label area from this source' if raster else 'Province source entries')
    caveats = [
        'Each research layer keeps its own observation period and classification. These side-by-side summaries do not measure historical-to-modern land-use change.',
        'Administrative source shapes are simplified public map references. The selected unit is intersected with the selected era province; border pixels and border points follow explicit inclusion rules.',
        'Historical crater detections and bombing records do not establish current UXO locations, clearance, land safety or causation.',
        'Unknown or missing coverage is not zero. Point-record completeness is not established; categorical raster shares exclude nodata and undocumented classes. Continuous summaries retain valid zero values and exclude nodata, nonfinite and out-of-range values.',
    ]
    caveats.extend(note for row in rows for note in row['notes'])
    canonical_aoi = mapping(unit_geometry)
    canonical_aoi_json = json.dumps(canonical_aoi, ensure_ascii=False, separators=(',', ':'))
    simplified = len(canonical_aoi_json) > 100_000
    display_aoi = mapping(transform(analysis.UNPROJECT, transform(analysis.PROJECT, unit_geometry).simplify(10, preserve_topology=True))) if simplified else canonical_aoi
    result = {'id': analysis_id, 'analysisId': analysis_id, 'version': '1.0', 'createdAt': datetime.now(timezone.utc).isoformat(),
              'inputHash': input_hash, 'inputs': versions, 'layerIds': [*sorted(selected_ids), ADMIN_LAYER_ID],
              'scope': 'administrative', 'unitId': unit_id, 'unit': unit, 'territory': profile,
              'comparison': {'unit': unit, 'province': province_info, 'layers': rows},
              'aoi': display_aoi, 'aoiDisplaySimplified': simplified,
              'canonicalAoi': {'url': canonical_url, 'sha256': hashlib.sha256(canonical_aoi_json.encode()).hexdigest(), 'precision': 'Canonical selected unit intersected with selected province'},
              'provinceAoi': {'url': province_url, 'sha256': hashlib.sha256(json.dumps(mapping(province), separators=(',', ':')).encode()).hexdigest()},
              'filters': {'territory': territory, 'unitId': unit_id},
              'method': {'id': METHOD_VERSION, 'description': 'Canonical source point centres covered by each polygon; native categorical raster composition and continuous pixel-area-weighted statistics using pixel-centre inclusion and ellipsoidal cell-area weights. Each unit is compared with its selected-era province using identical input files and methods. Different source legends and years remain separate.',
                         'areaCrs': analysis.AREA_CRS, 'resampling': 'Native raster labels and source values; no interpolation'},
              'codeVersion': METHOD_VERSION, 'years': {layer['id']: layer.get('observation_period') for layer in layers},
              'metrics': metrics, 'coverage': {'selectedAreaKm2': unit['areaKm2'], 'provinceAreaKm2': province_info['areaKm2'],
                                              'provinceBoundaryApplied': True, 'territoryId': territory,
                                              'byLayer': {row['id']: {'unit': row['unit'].get('coveragePercent'), 'province': row['province'].get('coveragePercent'), 'status': row['status']} for row in rows}},
              'territoryCoverage': {layer['id']: layer['territoryCoverage'] for layer in layers if layer.get('territoryCoverage')},
              'caveats': list(dict.fromkeys(caveats)), 'supportingFeatureIds': [unit_id], 'supportingFeatureCount': 1,
              'support': {'featuresUrl': f'/api/analysis/{analysis_id}/features', 'gridUrl': f'/api/analysis/{analysis_id}/grid',
                          'representation': 'Administrative comparison polygons; not a point-record export'},
              'exports': {fmt: f'/api/analysis/{analysis_id}/export?format={fmt}' for fmt in ('json', 'csv', 'geojson')}, 'cached': False}
    boundary_features = [
        {'type': 'Feature', 'id': unit_id, 'geometry': canonical_aoi, 'properties': {'name': unit['name'], 'comparisonLevel': 'unit', 'unitId': unit_id, 'territory': territory}},
        {'type': 'Feature', 'id': territory, 'geometry': mapping(province), 'properties': {'name': province_info['name'], 'comparisonLevel': 'province', 'territory': territory}},
    ]
    _save_json(RESULTS / f'{analysis_id}.aoi.geojson', canonical_aoi)
    _save_json(RESULTS / f'{analysis_id}.province-aoi.geojson', mapping(province))
    _save_json(RESULTS / f'{analysis_id}.features.geojson', {'type': 'FeatureCollection', 'features': boundary_features})
    _save_json(RESULTS / f'{analysis_id}.grid.geojson', {'type': 'FeatureCollection', 'features': boundary_features[:1]})
    _save_json(result_path, result)
    return result
