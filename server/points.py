"""Read-only NumPy centroid index. It indexes verified canonical features, not map tiles."""
from functools import lru_cache
from pathlib import Path
from zipfile import BadZipFile

import numpy as np
from shapely import intersects_xy

from .catalog import local_path


class IndexUnavailable(ValueError):
    pass


@lru_cache(maxsize=3)
def _load_index(path, modified):
    with np.load(path, allow_pickle=False) as source:
        arrays = {key: np.array(source[key]) for key in source.files}
    aliases = {'longitude': ['longitude', 'lon', 'lng'], 'latitude': ['latitude', 'lat'], 'id': ['id', 'ids'], 'value': ['value', 'class', 'classes']}
    result = {}
    for key, names in aliases.items():
        match = next((name for name in names if name in arrays), None)
        if match is None:
            raise ValueError('Canonical centroid index lacks required field: ' + key)
        result[key] = arrays[match]
    if len(set(len(a) for a in result.values())) != 1:
        raise ValueError('Canonical centroid index array lengths differ.')
    if np.any(~np.isfinite(result['longitude'])) or np.any(~np.isfinite(result['latitude'])):
        raise ValueError('Canonical centroid index contains invalid coordinates.')
    if np.any(np.abs(result['longitude']) > 180) or np.any(np.abs(result['latitude']) > 90):
        raise ValueError('Canonical centroid index does not contain WGS84 coordinates.')
    if len(np.unique(result['id'])) != len(result['id']):
        raise ValueError('Canonical centroid index stable IDs are not unique; rerun validation.')
    return result


def index(layer):
    path = local_path(layer.get('indexPath'))
    if not path or not path.exists():
        return None
    try:
        return _load_index(str(path), path.stat().st_mtime_ns)
    except (OSError, EOFError, BadZipFile) as exc:
        raise IndexUnavailable('Canonical centroid index is unavailable or being prepared. Retry after preparation completes.') from exc


def feature_at(arrays, position, class_field='value'):
    value = arrays['value'][position]
    feature_id = str(arrays['id'][position])
    return {'type': 'Feature', 'id': feature_id, 'geometry': {'type': 'Point', 'coordinates': [float(arrays['longitude'][position]), float(arrays['latitude'][position])]}, 'properties': {'id': feature_id, 'source_index': int(arrays['id'][position]) if str(arrays['id'][position]).isdigit() else feature_id, class_field: value.item() if hasattr(value, 'item') else value}}


def bbox_indices(arrays, bounds):
    west, south, east, north = bounds
    return np.flatnonzero((arrays['longitude'] >= west) & (arrays['longitude'] <= east) & (arrays['latitude'] >= south) & (arrays['latitude'] <= north))


def selected_features(layer, aoi):
    arrays = index(layer)
    if arrays is None:
        return None
    candidates = bbox_indices(arrays, aoi.bounds)
    included = intersects_xy(aoi, arrays['longitude'][candidates], arrays['latitude'][candidates])
    positions = candidates[included]
    # The acquisition manifest must declare the derived row identifier and its uniqueness validation.
    selected_ids = arrays['id'][positions].astype(str)
    _, first_indices = np.unique(selected_ids, return_index=True)
    positions = positions[np.sort(first_indices)]
    return [feature_at(arrays, position, layer.get('classField', 'value')) for position in positions], len(selected_ids) - len(positions)
