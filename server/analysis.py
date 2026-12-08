"""Deterministic canonical centroid/raster analysis, independent of map tile state."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
import hashlib
import json
import math
import re
from uuid import uuid4

import numpy as np
from pyproj import CRS, Geod, Transformer
import rasterio
from rasterio.features import geometry_mask
from rasterio.windows import from_bounds, Window
from shapely.geometry import shape, mapping, box, Point
from shapely import intersects_xy
from shapely.prepared import prep
from shapely.ops import transform, unary_union

from .catalog import ROOT, DATA, RESULTS, TERRITORY_IDS, catalog, layer_by_id, local_path
from .points import selected_features

METHOD_VERSION = 'renew-centroid-worldcover-v1.1.0'
AREA_CRS = 'EPSG:32648'
PROJECT = Transformer.from_crs('EPSG:4326', AREA_CRS, always_xy=True).transform
UNPROJECT = Transformer.from_crs(AREA_CRS, 'EPSG:4326', always_xy=True).transform
MAX_CELLS = 120_000_000
MAX_RASTER_CELLS = 1_500_000_000
RASTER_CHUNK_SIZE = 2048
GEOD = Geod(ellps='WGS84')


class AnalysisError(ValueError):
    def __init__(self, message, code='invalid_input'):
        super().__init__(message)
        self.code = code


@lru_cache(maxsize=16)
def file_fingerprint(path, modified, size):
    checksum = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            checksum.update(block)
    return checksum.hexdigest()


def artifact_fingerprint(layer):
    result = {}
    for key in ('indexPath', 'rasterPath', 'canonicalPath'):
        path = local_path(layer.get(key))
        if path and path.exists():
            stat = path.stat()
            result[key] = file_fingerprint(str(path), stat.st_mtime_ns, stat.st_size)
    return result


def atomic_text(path, value):
    temporary = path.with_name('.' + path.name + '.' + uuid4().hex + '.tmp')
    temporary.write_text(value)
    temporary.replace(path)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


@lru_cache(maxsize=8)
def _load_features(path, modified):
    data = json.loads(Path(path).read_text())
    crs = data.get('crs', {}).get('properties', {}).get('name', 'EPSG:4326')
    if not CRS.from_user_input(crs).equals(CRS.from_epsg(4326), ignore_axis_order=True):
        raise AnalysisError('Canonical centroid data must be WGS84; reproject during acquisition.', 'invalid_crs')
    unique = {}
    duplicates = 0
    for feature in data['features']:
        props = feature.get('properties', {})
        stable_id = feature.get('id', props.get('id', props.get('source_id', props.get('ID'))))
        if stable_id is None:
            raise AnalysisError('Canonical crater features need original stable identifiers.', 'missing_ids')
        key = str(stable_id)
        if key in unique:
            if unique[key]['geometry'] != feature['geometry'] or unique[key].get('properties', {}) != props:
                raise AnalysisError('Conflicting geometries or attributes share one stable feature ID.', 'duplicate_conflict')
            duplicates += 1
            continue
        geom = shape(feature['geometry'])
        if geom.geom_type != 'Point' or not geom.is_valid:
            raise AnalysisError('The canonical analytical representation must contain valid centroids.', 'invalid_geometry')
        x, y = geom.x, geom.y
        if not (-180 <= x <= 180 and -90 <= y <= 90):
            raise AnalysisError('Coordinates fall outside WGS84 longitude/latitude bounds.', 'invalid_crs')
        unique[key] = {**feature, 'id': key}
    return list(unique.values()), duplicates


def canonical_features(layer):
    path = local_path(layer.get('canonicalPath'))
    if not path or not path.exists():
        raise AnalysisError('Canonical crater dataset is unavailable. Acquire and validate it first.', 'unavailable_input')
    return _load_features(str(path), path.stat().st_mtime_ns)


def parse_aoi(value, apply_area_limit=True):
    if value and value.get('type') == 'FeatureCollection':
        features = value.get('features', [])
        if len(features) != 1:
            raise AnalysisError('Coverage must contain one verified merged study geometry.', 'invalid_aoi')
        value = features[0]
    if value and value.get('type') == 'Feature':
        value = value.get('geometry')
    try:
        geom = shape(value)
    except Exception:
        raise AnalysisError('Draw an area or choose the current viewport.', 'missing_aoi')
    if geom.geom_type not in ('Polygon', 'MultiPolygon') or geom.is_empty or not geom.is_valid:
        raise AnalysisError('Analysis area must be a valid, nonempty polygon.', 'invalid_aoi')
    x1, y1, x2, y2 = geom.bounds
    if not (-180 <= x1 < x2 <= 180 and -90 <= y1 < y2 <= 90):
        raise AnalysisError('Analysis area must use WGS84 longitude/latitude.', 'invalid_crs')
    # This research service is scoped to central Vietnam and the verified regional inputs.
    if not box(102, 7, 110, 24).contains(geom):
        raise AnalysisError('Choose an analysis area within Vietnam.', 'outside_research_region')
    area = transform(PROJECT, geom).area
    if area <= 0 or apply_area_limit and area > 30_000 * 1e6:
        raise AnalysisError('Choose an area smaller than 30,000 km² for this local prototype.', 'aoi_too_large')
    return geom


@lru_cache(maxsize=4)
def territory_boundary(path, modified):
    data = json.loads(Path(path).read_text())
    crs = data.get('crs', {}).get('properties', {}).get('name', 'EPSG:4326')
    if not CRS.from_user_input(crs).equals(CRS.from_epsg(4326), ignore_axis_order=True):
        raise AnalysisError('Province boundary must use WGS84 coordinates.', 'invalid_crs')
    if data.get('type') == 'FeatureCollection':
        geometries = [shape(feature['geometry']) for feature in data['features']]
    else:
        geometries = [shape(data.get('geometry', data))]
    if not geometries or any(geometry.geom_type not in ('Polygon', 'MultiPolygon') or geometry.is_empty or not geometry.is_valid for geometry in geometries):
        raise AnalysisError('The selected province boundary is unavailable or invalid.', 'unavailable_territory_boundary')
    return parse_aoi(mapping(unary_union(geometries)))


def resolve_scope(scope, aoi, catalogue=None):
    context = catalogue if catalogue is not None else catalog()
    if scope == 'study':
        coverage = context.get('studyCoverage')
        if not coverage or not coverage.get('verified'):
            raise AnalysisError('Verified imagery study coverage is unavailable. Draw an area or use the viewport; a crater envelope is not a study boundary.', 'unverified_study_coverage')
        if coverage.get('geometry'):
            aoi = coverage['geometry']
        elif coverage.get('path'):
            aoi = json.loads(local_path(coverage['path']).read_text())
        else:
            raise AnalysisError('Verified study coverage geometry is unavailable.', 'unverified_study_coverage')
    boundary_path = local_path(context.get('territory', {}).get('boundaryPath'))
    geometry = parse_aoi(aoi, apply_area_limit=not bool(boundary_path))
    if boundary_path:
        if not boundary_path.is_file():
            raise AnalysisError('The selected province boundary is unavailable.', 'unavailable_territory_boundary')
        boundary = territory_boundary(str(boundary_path), boundary_path.stat().st_mtime_ns)
        geometry = geometry.intersection(boundary)
        if geometry.is_empty or geometry.area == 0:
            raise AnalysisError('The selected area lies outside the chosen province boundary.', 'outside_territory')
        if geometry.geom_type == 'GeometryCollection':
            geometry = unary_union([part for part in geometry.geoms if part.geom_type in ('Polygon', 'MultiPolygon')])
        geometry = parse_aoi(mapping(geometry))
    return geometry


def _raster_path(layer):
    path = local_path(layer.get('rasterPath') or layer.get('canonicalPath'))
    if not path or not path.exists():
        raise AnalysisError('Analytical raster unavailable. A display image cannot be measured.', 'unavailable_input')
    return path


def _class_map(layer):
    classes = layer.get('classes', layer.get('legend', []))
    if isinstance(classes, dict):
        return {int(k): v if isinstance(v, dict) else {'label': v} for k, v in classes.items()}
    return {int(c.get('value', c.get('code'))): c for c in classes if c.get('value', c.get('code')) is not None}


def is_continuous_raster(layer):
    return layer.get('rasterKind') == 'continuous'


def continuous_values(layer, values):
    """Apply documented source units; reject nonfinite or out-of-range values."""
    try:
        scale = float(layer.get('valueScale', 1))
        offset = float(layer.get('valueOffset', 0))
    except (TypeError, ValueError) as exc:
        raise AnalysisError('The continuous source has invalid unit scaling.', 'invalid_raster_metadata') from exc
    if not np.isfinite([scale, offset]).all() or scale == 0:
        raise AnalysisError('The continuous source has invalid unit scaling.', 'invalid_raster_metadata')
    physical = np.asarray(values, dtype=np.float64) * scale + offset
    valid = np.isfinite(physical)
    limits = layer.get('validRange', layer.get('valueRange'))
    if limits is not None:
        try:
            limits = np.asarray(limits, dtype=float)
        except (TypeError, ValueError) as exc:
            raise AnalysisError('The continuous source has an invalid value range.', 'invalid_raster_metadata') from exc
        if limits.shape != (2,) or not np.isfinite(limits).all() or limits[1] < limits[0]:
            raise AnalysisError('The continuous source has an invalid value range.', 'invalid_raster_metadata')
        valid &= (physical >= limits[0]) & (physical <= limits[1])
    return physical, valid


def sample_raster(layer, coordinates):
    if not len(coordinates):
        return [], []
    with rasterio.open(_raster_path(layer)) as src:
        if src.crs is None:
            raise AnalysisError('Analytical raster has no CRS.', 'invalid_crs')
        transformer = Transformer.from_crs('EPSG:4326', src.crs, always_xy=True)
        coordinates = np.asarray(coordinates, dtype=float)
        xs, ys = transformer.transform(coordinates[:, 0], coordinates[:, 1])
        rows, cols = rasterio.transform.rowcol(src.transform, xs, ys)
        rows, cols = np.asarray(rows), np.asarray(cols)
        inside = (rows >= 0) & (rows < src.height) & (cols >= 0) & (cols < src.width)
        indices = np.flatnonzero(inside)
        values = [None] * len(coordinates)
        statuses = ['outside_coverage'] * len(coordinates)
        if len(indices):
            # Read the bounded sample window once, never an image or a rendered map tile.
            top, left = int(rows[inside].min()), int(cols[inside].min())
            height, width = int(rows[inside].max()) - top + 1, int(cols[inside].max()) - left + 1
            if height * width > MAX_CELLS:
                raise AnalysisError('The sample window exceeds the local memory limit.', 'window_too_large')
            data = src.read(1, window=Window(left, top, width, height), masked=True)
            sampled = data[rows[inside] - top, cols[inside] - left]
            masks = np.ma.getmaskarray(sampled)
            classes = _class_map(layer)
            continuous = is_continuous_raster(layer)
            physical, valid_values = continuous_values(layer, sampled.data) if continuous else (None, None)
            for position, (index, raw_value, masked) in enumerate(zip(indices, sampled.data, masks)):
                if masked or (src.nodata is not None and raw_value == src.nodata):
                    statuses[index] = 'nodata'
                elif continuous:
                    if valid_values[position]:
                        value = float(physical[position])
                        values[index] = int(value) if value.is_integer() else value
                        statuses[index] = 'valid'
                    else:
                        statuses[index] = 'invalid_value'
                elif classes and int(raw_value) not in classes:
                    statuses[index] = 'unknown_class'
                else:
                    values[index] = int(raw_value)
                    statuses[index] = 'valid'
        return values, statuses


def raster_statistics(layer, aoi):
    """Bounded native-pixel continuous statistics, including valid zero values."""
    with rasterio.Env(GDAL_CACHEMAX=128 * 1024 * 1024), rasterio.open(_raster_path(layer)) as src:
        if src.crs is None:
            raise AnalysisError('Analytical raster has no CRS.', 'invalid_crs')
        project = Transformer.from_crs('EPSG:4326', src.crs, always_xy=True).transform
        raster_aoi = transform(project, aoi)
        overlap = raster_aoi.intersection(box(*src.bounds))
        if overlap.is_empty or overlap.area == 0:
            raise AnalysisError('No analytical raster coverage in this area.', 'no_coverage')
        raw_window = from_bounds(*overlap.bounds, transform=src.transform)
        col_off, row_off = max(0, math.floor(raw_window.col_off)), max(0, math.floor(raw_window.row_off))
        right = min(src.width, math.ceil(raw_window.col_off + raw_window.width))
        bottom = min(src.height, math.ceil(raw_window.row_off + raw_window.height))
        window = Window(col_off, row_off, right - col_off, bottom - row_off)
        if window.width * window.height > MAX_RASTER_CELLS:
            raise AnalysisError('This raster window exceeds the local processing limit.', 'window_too_large')
        affine = src.window_transform(window)
        if src.crs.is_geographic:
            weights = []
            for row in range(int(window.height)):
                corners = [affine * coord for coord in [(0, row), (1, row), (1, row + 1), (0, row + 1)]]
                area, _ = GEOD.polygon_area_perimeter([p[0] for p in corners], [p[1] for p in corners])
                weights.append(abs(area))
            weights = np.asarray(weights)
        else:
            unit_factor = src.crs.linear_units_factor[1]
            weights = abs(affine.a * affine.e - affine.b * affine.d) * unit_factor * unit_factor
        included_count = valid_count = nodata_count = invalid_count = 0
        valid_area = weighted_total = 0.0
        minimum, maximum = None, None
        prepared_overlap = prep(overlap)
        overlap_geometry = mapping(overlap)
        for top in range(row_off, bottom, RASTER_CHUNK_SIZE):
            height = min(RASTER_CHUNK_SIZE, bottom - top)
            row_weights = weights[top - row_off:top - row_off + height] if isinstance(weights, np.ndarray) else weights
            for left in range(col_off, right, RASTER_CHUNK_SIZE):
                chunk = Window(left, top, min(RASTER_CHUNK_SIZE, right - left), height)
                if not prepared_overlap.intersects(box(*src.window_bounds(chunk))):
                    continue
                data = src.read(1, window=chunk, masked=True)
                included = geometry_mask([overlap_geometry], data.shape, src.window_transform(chunk), invert=True, all_touched=False)
                masked = np.ma.getmaskarray(data)
                physical, in_range = continuous_values(layer, data.data)
                valid = included & ~masked & in_range
                included_count += int(included.sum())
                valid_count += int(valid.sum())
                nodata_count += int((included & masked).sum())
                invalid_count += int((included & ~masked & ~in_range).sum())
                if not valid.any():
                    continue
                selected = physical[valid]
                smallest, largest = float(selected.min()), float(selected.max())
                minimum = smallest if minimum is None else min(minimum, smallest)
                maximum = largest if maximum is None else max(maximum, largest)
                row_counts = valid.sum(axis=1)
                row_totals = np.where(valid, physical, 0.0).sum(axis=1)
                if isinstance(row_weights, np.ndarray):
                    valid_area += float(np.dot(row_counts, row_weights))
                    weighted_total += float(np.dot(row_totals, row_weights))
                else:
                    valid_area += float(valid.sum()) * row_weights
                    weighted_total += float(row_totals.sum()) * row_weights
        requested_area = transform(PROJECT, aoi).area
        overlap_wgs84 = transform(Transformer.from_crs(src.crs, 'EPSG:4326', always_xy=True).transform, overlap)
        geometric_coverage = transform(PROJECT, overlap_wgs84).area / requested_area
        valid_fraction = valid_count / included_count if included_count else 0
        return {'mean': weighted_total / valid_area if valid_area else None, 'min': minimum, 'max': maximum,
                'validAreaM2': valid_area, 'validPixels': valid_count, 'nodataPixels': nodata_count,
                'invalidValuePixels': invalid_count, 'requestedAreaM2': requested_area,
                'coveragePercent': min(100.0, 100 * geometric_coverage * valid_fraction),
                'unit': layer.get('unit', 'source units'), 'nodata': src.nodata,
                'maskRule': 'Native pixel centre inside AOI; nodata, nonfinite and out-of-range values excluded; valid zero retained.',
                'weighting': 'Ellipsoidal row cell areas for geographic rasters; native cell areas for projected rasters.'}


def raster_composition(layer, aoi):
    if is_continuous_raster(layer):
        raise AnalysisError('Continuous rasters use native-value summaries, not categorical land-cover composition.', 'unsupported_raster_kind')
    with rasterio.Env(GDAL_CACHEMAX=128 * 1024 * 1024), rasterio.open(_raster_path(layer)) as src:
        if src.crs is None:
            raise AnalysisError('Analytical raster has no CRS.', 'invalid_crs')
        project = Transformer.from_crs('EPSG:4326', src.crs, always_xy=True).transform
        raster_aoi = transform(project, aoi)
        overlap = raster_aoi.intersection(box(*src.bounds))
        if overlap.is_empty or overlap.area == 0:
            raise AnalysisError('No analytical raster coverage in this area. Missing coverage is not zero.', 'no_coverage')
        raw_window = from_bounds(*overlap.bounds, transform=src.transform)
        col_off, row_off = math.floor(raw_window.col_off), math.floor(raw_window.row_off)
        right = min(src.width, math.ceil(raw_window.col_off + raw_window.width))
        bottom = min(src.height, math.ceil(raw_window.row_off + raw_window.height))
        col_off, row_off = max(0, col_off), max(0, row_off)
        window = Window(col_off, row_off, right - col_off, bottom - row_off)
        if window.width * window.height > MAX_RASTER_CELLS:
            raise AnalysisError('This raster window exceeds the local processing limit. Draw a smaller area.', 'window_too_large')
        affine = src.window_transform(window)
        classes = _class_map(layer)
        # Each geographic row has its own ellipsoidal cell area; no square-degrees calculation.
        if src.crs.is_geographic:
            cell_areas = []
            for row in range(int(window.height)):
                corners = [affine * coord for coord in [(0, row), (1, row), (1, row + 1), (0, row + 1)]]
                area, _ = GEOD.polygon_area_perimeter([p[0] for p in corners], [p[1] for p in corners])
                cell_areas.append(abs(area))
            weights = np.asarray(cell_areas)
        else:
            unit = src.crs.linear_units_factor[1]
            weights = abs(affine.a * affine.e - affine.b * affine.d) * unit * unit
        area_totals = defaultdict(float)
        pixel_totals = Counter()
        included_count = valid_count = nodata_count = unknown_count = 0
        prepared_overlap = prep(overlap)
        overlap_geometry = mapping(overlap)
        for top in range(row_off, bottom, RASTER_CHUNK_SIZE):
            height = min(RASTER_CHUNK_SIZE, bottom - top)
            row_weights = weights[top - row_off:top - row_off + height] if isinstance(weights, np.ndarray) else weights
            for left in range(col_off, right, RASTER_CHUNK_SIZE):
                chunk = Window(left, top, min(RASTER_CHUNK_SIZE, right - left), height)
                if not prepared_overlap.intersects(box(*src.window_bounds(chunk))):
                    continue
                data = src.read(1, window=chunk, masked=True)
                included = geometry_mask([overlap_geometry], data.shape, src.window_transform(chunk), invert=True, all_touched=False)
                masked = np.ma.getmaskarray(data)
                valid = included & ~masked
                unknown_classes = valid & ~np.isin(data.data, list(classes)) if classes else np.zeros_like(included)
                valid &= ~unknown_classes
                included_count += int(included.sum())
                valid_count += int(valid.sum())
                nodata_count += int((included & masked).sum())
                unknown_count += int(unknown_classes.sum())
                for value in np.unique(data.data[valid]):
                    selection = valid & (data.data == value)
                    pixels = int(selection.sum())
                    pixel_totals[int(value)] += pixels
                    area_totals[int(value)] += float(np.dot(selection.sum(axis=1), row_weights)) if isinstance(row_weights, np.ndarray) else float(pixels * row_weights)
        area_by_class = dict(sorted(area_totals.items()))
        pixels_by_class = dict(sorted(pixel_totals.items()))
        valid_area = sum(area_by_class.values())
        requested_area = transform(PROJECT, aoi).area
        overlap_wgs84 = transform(Transformer.from_crs(src.crs, 'EPSG:4326', always_xy=True).transform, overlap)
        geometric_coverage = transform(PROJECT, overlap_wgs84).area / requested_area
        valid_fraction = valid_count / included_count if included_count else 0
        return {
            'areaByClassM2': area_by_class,
            'pixelsByClass': pixels_by_class,
            'validAreaM2': valid_area,
            'validPixels': valid_count,
            'nodataPixels': nodata_count,
            'unknownClassPixels': unknown_count,
            'requestedAreaM2': requested_area,
            'coveragePercent': min(100.0, 100 * geometric_coverage * valid_fraction),
            'coverageMethod': 'Geometric AOI/raster intersection fraction × native pixel-center valid-label fraction; pixel areas use ellipsoidal row weights.',
            'crs': str(src.crs),
            'resolution': list(src.res),
            'resolutionUnits': 'degrees' if src.crs.is_geographic else src.crs.linear_units,
            'nodata': src.nodata,
            'maskRule': 'Pixel center within AOI; nodata and undocumented class labels excluded.',
        }


def concentration_grid(features, aoi, cell_size=1000):
    grouped = {}
    for feature in features:
        xy = PROJECT(*feature['geometry']['coordinates'])
        key = math.floor(xy[0] / cell_size), math.floor(xy[1] / cell_size)
        cell = grouped.setdefault(key, {'count': 0, 'craterClassCounts': Counter(), 'landcoverCounts': Counter()})
        cell['count'] += 1
        cell['craterClassCounts'][str(feature['properties'].get('value', 'Unspecified'))] += 1
        landcover = feature['properties'].get('analysis_landcover')
        if landcover is not None:
            cell['landcoverCounts'][str(landcover)] += 1
    projected_aoi = transform(PROJECT, aoi)
    prepared_aoi = prep(projected_aoi)
    result = []
    for (col, row), counts in sorted(grouped.items(), key=lambda item: (-item[1]['count'], item[0])):
        cell = box(col * cell_size, row * cell_size, (col + 1) * cell_size, (row + 1) * cell_size)
        if not prepared_aoi.covers(cell):
            cell = cell.intersection(projected_aoi)
        # Support-grid geometry is display-only; analytical inclusion used full-resolution AOI.
        display_cell = cell.simplify(10, preserve_topology=True)
        result.append({'type': 'Feature', 'id': f'grid-{col}-{row}', 'geometry': mapping(transform(UNPROJECT, display_cell)), 'properties': {'id': f'grid-{col}-{row}', **counts, 'gridSizeM': cell_size, 'displaySimplificationM': 10, 'meaning': 'Observed detections in this selected-area cell; no risk inference. Canonical feature membership is retained by the analysis input snapshot and export.'}})
    return {'type': 'FeatureCollection', 'features': result}


def metric(id, label, value, unit, source_ids, **kwargs):
    return {'id': id, 'label': label, 'value': value, 'unit': unit, 'sourceIds': source_ids, **kwargs}


def analyze(layer_ids, scope, aoi_value, years=None, territory='pre2025'):
    if territory not in TERRITORY_IDS:
        raise AnalysisError('Choose a supported province territory.', 'unknown_territory')
    if not layer_ids:
        raise AnalysisError('Choose at least one compatible analytical layer.', 'no_layers')
    if len(layer_ids) != len(set(layer_ids)):
        raise AnalysisError('Choose each dataset once; centroid and footprint representations are not additive.', 'duplicate_layers')
    layers = [layer_by_id(layer_id) if territory == 'pre2025' else layer_by_id(layer_id, territory) for layer_id in sorted(layer_ids)]
    if any(layer is None for layer in layers):
        raise AnalysisError('An unknown dataset was requested.', 'unknown_layer')
    if any(layer.get('acquisition') != 'ready' or not layer.get('capabilities', {}).get('canAnalyze') for layer in layers):
        raise AnalysisError('A selected input is unavailable or not validated for numerical analysis.', 'unavailable_input')
    for layer in layers:
        if years and layer['id'] in years and str(years[layer['id']]) not in [str(y) for y in layer.get('availableYears', [])]:
            raise AnalysisError('Requested year is not available for this dataset. Years are never interpolated.', 'year_mismatch')
    crater = next((l for l in layers if l.get('id') == 'zenodo-crater-predictions' or l.get('dataNature') == 'predicted' and not l.get('rasterPath')), None)
    raster = next((l for l in layers if l.get('rasterPath')), None)
    if len(layers) > (bool(crater) + bool(raster)) or not (crater or raster):
        raise AnalysisError('This combination is not implemented. Use canonical crater centroids and/or the verified categorical land-cover raster.', 'incompatible_layers')
    context = catalog() if territory == 'pre2025' else catalog(territory)
    territory_info = {**context.get('territory', {}), 'id': territory}
    boundary_path = local_path(territory_info.get('boundaryPath'))
    if boundary_path and boundary_path.is_file():
        stat = boundary_path.stat()
        territory_info['boundarySha256'] = file_fingerprint(str(boundary_path), stat.st_mtime_ns, stat.st_size)
    aoi = resolve_scope(scope, aoi_value, context)
    territory_coverage = {layer['id']: layer['territoryCoverage'] for layer in layers if layer.get('territoryCoverage')}
    versions = [{'id': l['id'], 'version': l.get('version', l.get('release_version')), 'checksum': l.get('checksum'), 'observationPeriod': l.get('observation_period'), 'artifactSha256': artifact_fingerprint(l), 'territoryId': territory, 'territoryCoverage': l.get('territoryCoverage')} for l in layers]
    input_hash = digest({'method': METHOD_VERSION, 'layers': versions, 'scope': scope, 'aoi': mapping(aoi), 'years': years or {}, 'studyCoverage': context.get('studyCoverage'), 'territory': territory_info})
    analysis_id = 'analysis-' + input_hash[:24]
    RESULTS.mkdir(parents=True, exist_ok=True)
    result_path = RESULTS / f'{analysis_id}.json'
    if result_path.exists():
        result = json.loads(result_path.read_text())
        result['cached'] = True
        return result
    selected = []
    duplicate_count = 0
    metrics = []
    caveats = [
        'Historical crater predictions are not current UXO locations, bomb counts remaining, or safety assessments.',
        'Spatial association does not establish causation, clearance effects, or ecological restoration.',
        'A later land-cover snapshot supports co-location, not a time-series trajectory.',
        'A user-selected area is not verified imagery coverage. Detection completeness and alignment uncertainty remain.',
    ]
    if boundary_path:
        caveats.append(f"The analysis area is intersected with the selected province boundary: {territory_info.get('label') or territory_info.get('name') or territory}.")
    caveats.extend(item['message'] for item in territory_coverage.values() if item.get('status') == 'limited' and item.get('message'))
    if crater:
        indexed_selection = selected_features(crater, aoi)
        if indexed_selection is not None:
            selected, duplicate_count = indexed_selection
        else:
            all_features, duplicate_count = canonical_features(crater)
            selected = [{**f, 'properties': dict(f['properties'])} for f in all_features if aoi.covers(Point(*f['geometry']['coordinates']))]
        count_ids = [f['id'] for f in selected]
        metrics.append(metric('crater-count', 'Historical crater detections in selected area', len(selected), 'detections', [crater['id']], numerator=len(selected), denominator=None, supportingFeatureIds=count_ids))
        class_field = crater.get('classField', 'value')
        grouped = defaultdict(list)
        for feature in selected:
            grouped[str(feature['properties'].get(class_field, 'Unspecified'))].append(feature['id'])
        class_labels = _class_map(crater)
        for label, ids in sorted(grouped.items()):
            class_label = class_labels.get(int(label), {}).get('label', label) if label.isdigit() else label
            metrics.append(metric('crater-class-' + re.sub('[^a-z0-9]+', '-', label.lower()), class_label, len(ids), 'detections', [crater['id']], numerator=len(ids), denominator=len(selected), sharePercent=100 * len(ids) / len(selected) if selected else None, supportingFeatureIds=ids))
    verified_coverage = context.get('studyCoverage')
    coverage = {'studyCoverageVerified': bool(verified_coverage and verified_coverage.get('verified')), 'densityAvailable': False, 'selectedAreaKm2': transform(PROJECT, aoi).area / 1e6, 'territoryId': territory, 'provinceBoundaryApplied': bool(boundary_path), 'territoryCoverage': territory_coverage}
    if crater and verified_coverage and verified_coverage.get('verified'):
        footprint = resolve_scope('study', None, {**context, 'territory': {}})
        shared = aoi.intersection(footprint)
        shared_area = transform(PROJECT, shared).area if not shared.is_empty else 0
        coverage['imageryValidAreaKm2'] = shared_area / 1e6
        coverage['imageryCoveragePercent'] = min(100, 100 * shared_area / transform(PROJECT, aoi).area)
        coverage['craterCoverageStatus'] = 'full' if coverage['imageryCoveragePercent'] >= 99.999 else 'partial' if shared_area else 'outside_coverage'
        if coverage['craterCoverageStatus'] != 'full':
            caveats.append('The historical imagery footprint covers only part of this selected area, or none of it. Areas outside that footprint have no verified crater coverage.')
        if shared_area:
            if scope == 'study':
                supported = [f['id'] for f in selected]
            else:
                coordinates = np.asarray([f['geometry']['coordinates'] for f in selected])
                included = intersects_xy(footprint, coordinates[:, 0], coordinates[:, 1]) if len(coordinates) else []
                supported = [f['id'] for f, within in zip(selected, included) if within]
            coverage['densityAvailable'] = True
            metrics.append(metric('crater-density', 'Historical detections per verified imagery area', len(supported) / (shared_area / 1e6), 'detections/km²', [crater['id']], numerator=len(supported), denominator=shared_area / 1e6, denominatorUnit='km²', denominatorLabel='AOI intersected with the verified historical imagery footprint', supportingFeatureIds=supported))
    composition = None
    if raster:
        composition = raster_composition(raster, aoi)
        coverage.update(composition)
        classes = _class_map(raster)
        for value, area in composition['areaByClassM2'].items():
            label = classes.get(value, {}).get('label', str(value))
            metrics.append(metric(f'landcover-area-{value}', f'{label} in selected area', area / 1e6, 'km²', [raster['id']], classValue=value, numerator=area, denominator=composition['validAreaM2'], denominatorUnit='m²', pixelCount=composition['pixelsByClass'][value], sharePercent=100 * area / composition['validAreaM2'] if composition['validAreaM2'] else None, supportingGridIds=[]))
        if crater:
            values, statuses = sample_raster(raster, [f['geometry']['coordinates'] for f in selected])
            grouped = defaultdict(list)
            for feature, value, status in zip(selected, values, statuses):
                feature['properties'] = {**feature['properties'], 'analysis_landcover': value, 'analysis_sample_status': status}
                if value is not None:
                    grouped[value].append(feature['id'])
            valid_count = sum(value is not None for value in values)
            coverage['craterSampleStatus'] = dict(Counter(statuses))
            coverage['validCraterSamples'] = valid_count
            coverage['missingCraterSamples'] = len(selected) - valid_count
            for value, ids in sorted(grouped.items()):
                label = classes.get(value, {}).get('label', str(value))
                metrics.append(metric(f'crater-landcover-{value}', f'Historical crater centroids in {label.lower()}', len(ids), 'detections', [crater['id'], raster['id']], classValue=value, numerator=len(ids), denominator=valid_count, denominatorLabel='Selected crater centroids with valid later land-cover labels', sharePercent=100 * len(ids) / valid_count if valid_count else None, supportingFeatureIds=ids))
            caveats.append('Overlap shares use valid sampled centroids as denominator, not the percentage of all land damaged. Class counts exclude missing and out-of-coverage pixels.')
        caveats.extend(raster.get('limitations', []))
    if crater:
        caveats.extend(crater.get('limitations', []))
    grid = concentration_grid(selected, aoi)
    grid_ids = [f['id'] for f in grid['features']]
    for item in metrics:
        all_ids = item.get('supportingFeatureIds', [])
        item['supportingFeatureCount'] = len(all_ids)
        item['supportingFeatureIdsTruncated'] = len(all_ids) > 500
        item['supportingFeatureIds'] = all_ids[:500]
        criterion = {'analysisId': analysis_id, 'scope': scope, 'canonicalAoiUrl': f'/api/analysis/{analysis_id}/aoi', 'representation': 'canonical crater centroids'}
        if item['id'].startswith('crater-landcover-'):
            criterion.update({'field': 'analysis_landcover', 'equals': item['classValue']})
            item['supportingGridIds'] = [f['id'] for f in grid['features'] if str(item['classValue']) in f['properties']['landcoverCounts']]
        elif item['id'].startswith('crater-class-'):
            class_code = item['id'].rsplit('-', 1)[1]
            criterion.update({'field': crater.get('classField', 'value'), 'equals': int(class_code) if class_code.isdigit() else item['label']})
            item['supportingGridIds'] = [f['id'] for f in grid['features'] if str(criterion['equals']) in f['properties']['craterClassCounts']]
        elif item['id'].startswith('landcover-area-'):
            criterion.update({'representation': 'native raster pixels with center in canonical AOI', 'field': 'class', 'equals': item['classValue']})
        else:
            item['supportingGridIds'] = grid_ids
        item['supportingSelection'] = criterion
    canonical_aoi = mapping(aoi)
    canonical_aoi_json = json.dumps(canonical_aoi, ensure_ascii=False, separators=(',', ':'))
    aoi_is_simplified = len(canonical_aoi_json) > 100_000
    display_aoi = mapping(transform(UNPROJECT, transform(PROJECT, aoi).simplify(30, preserve_topology=True))) if aoi_is_simplified else canonical_aoi
    atomic_text(RESULTS / f'{analysis_id}.aoi.geojson', canonical_aoi_json)
    result = {
        'id': analysis_id, 'analysisId': analysis_id, 'version': '1.0', 'createdAt': datetime.now(timezone.utc).isoformat(),
        'inputHash': input_hash, 'inputs': versions, 'layerIds': sorted(layer_ids), 'scope': scope, 'territory': territory_info, 'territoryCoverage': territory_coverage, 'aoi': display_aoi, 'aoiDisplaySimplified': aoi_is_simplified, 'canonicalAoi': {'url': f'/api/analysis/{analysis_id}/aoi', 'sha256': hashlib.sha256(canonical_aoi_json.encode()).hexdigest(), 'precision': 'full-resolution analytical AOI'}, 'filters': {'years': years or {}, 'territory': territory},
        'method': {'id': METHOD_VERSION, 'description': 'Deduplicated canonical WGS84 crater centroids selected by polygon coverage. Nearest native categorical raster pixel sampled at each centroid. Raster class composition uses pixel-center AOI inclusion and ellipsoidal cell areas. 1 km count cells in UTM zone 48N; no density surface.', 'areaCrs': AREA_CRS, 'resampling': 'Nearest/native categorical labels; no interpolation', 'gridSizeM': 1000},
        'codeVersion': METHOD_VERSION, 'years': {l['id']: l.get('observation_period') for l in layers}, 'metrics': metrics,
        'coverage': coverage, 'sampleSize': len(selected) if crater else composition['validPixels'], 'duplicateFeaturesRemoved': duplicate_count,
        'caveats': list(dict.fromkeys(caveats)), 'supportingFeatureIds': [f['id'] for f in selected[:500]], 'supportingFeatureCount': len(selected), 'supportingFeatureIdsTruncated': len(selected) > 500, 'supportingGridIds': grid_ids,
        'support': {'featuresUrl': f'/api/analysis/{analysis_id}/features', 'fullFeaturesExplicitDownload': True, 'gridUrl': f'/api/analysis/{analysis_id}/grid'},
        'exports': {fmt: f'/api/analysis/{analysis_id}/export?format={fmt}' for fmt in ('json', 'csv', 'geojson')}, 'cached': False,
    }
    atomic_text(RESULTS / f'{analysis_id}.features.geojson', json.dumps({'type': 'FeatureCollection', 'features': selected}, ensure_ascii=False))
    atomic_text(RESULTS / f'{analysis_id}.grid.geojson', json.dumps(grid, ensure_ascii=False))
    atomic_text(result_path, json.dumps(result, ensure_ascii=False, allow_nan=False))
    return result
