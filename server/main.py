from contextlib import asynccontextmanager
from typing import Literal, Optional
from pathlib import Path
import csv
import io
import json
import re
from threading import Lock
from functools import lru_cache
from shapely.geometry import Point, shape
from shapely.ops import unary_union

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from pyproj import CRS
from pyproj.exceptions import CRSError
from shapely.errors import ShapelyError

from .catalog import ROOT, DERIVED, RESULTS, catalog, layer_by_id, local_path
from .analysis import analyze, AnalysisError, sample_raster, _class_map, is_continuous_raster, METHOD_VERSION
from .administrative import analyze_administrative
from .insights import configured, generate, InsightError
from .points import index as point_index, feature_at, bbox_indices, IndexUnavailable
import numpy as np
import rasterio

load_dotenv(ROOT / '.env')
DERIVED.mkdir(parents=True, exist_ok=True)

ANALYSIS_LOCK = Lock()
Territory = Literal['pre2025', 'post2025']

app = FastAPI(title='RENEW Research API', version='1.0.0', docs_url='/api/docs')
app.add_middleware(CORSMiddleware, allow_origins=['http://localhost:5173', 'http://127.0.0.1:5173'], allow_credentials=False, allow_methods=['GET', 'POST'], allow_headers=['Content-Type'])
app.mount('/api/data', StaticFiles(directory=DERIVED), name='derived-display-assets')


class AnalysisRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    layerIds: list[str] = Field(min_length=1, max_length=8)
    scope: Literal['study', 'drawn', 'viewport']
    aoi: Optional[dict] = None
    years: Optional[dict[str, int]] = None
    territory: Territory = 'pre2025'


class InsightsRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    analysisId: str
    question: str = Field(min_length=1, max_length=2000)


class AdministrativeAnalysisRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    territory: Territory = 'pre2025'
    unitId: str = Field(min_length=1, max_length=120)
    layerIds: Optional[list[str]] = Field(default=None, min_length=1, max_length=7)


def result_file(analysis_id, suffix='.json'):
    if not re.fullmatch(r'analysis-[a-f0-9]{24}', analysis_id):
        raise HTTPException(404, 'Unknown analysis snapshot.')
    path = RESULTS / (analysis_id + suffix)
    if not path.exists():
        raise HTTPException(404, 'Analysis snapshot not found. Run an analysis first.')
    return path


@app.get('/api/health')
def health(territory: Territory = 'pre2025'):
    data = catalog() if territory == 'pre2025' else catalog(territory)
    return {'status': 'ok', 'aiConfigured': configured(), 'aiStatus': 'Configured' if configured() else 'AI not configured', 'codeVersion': METHOD_VERSION, 'readyLayers': [l['id'] for l in data['layers'] if l.get('acquisition') == 'ready']}


@app.get('/api/catalog')
def get_catalog(territory: Territory = 'pre2025'):
    return catalog() if territory == 'pre2025' else catalog(territory)


def selected_layer(layer_id, territory):
    return layer_by_id(layer_id) if territory == 'pre2025' else layer_by_id(layer_id, territory)


@lru_cache(maxsize=4)
def canonical_feature_records(path: str, modified: int):
    asset = local_path(path)
    if not asset:
        raise ValueError('A registered canonical asset is required.')
    data = json.loads(asset.read_text())
    if not isinstance(data, dict) or data.get('type') != 'FeatureCollection' or not isinstance(data.get('features'), list):
        raise ValueError('Canonical records must be a GeoJSON FeatureCollection.')
    crs_metadata = data.get('crs') or {}
    if not isinstance(crs_metadata, dict) or not isinstance(crs_metadata.get('properties', {}), dict):
        raise ValueError('Canonical records contain invalid CRS metadata.')
    crs = crs_metadata.get('properties', {}).get('name', 'EPSG:4326')
    if not CRS.from_user_input(crs).equals(CRS.from_epsg(4326), ignore_axis_order=True):
        raise ValueError('Canonical records must use WGS84 longitude and latitude.')
    records = {}
    for item in data['features']:
        if not isinstance(item, dict) or item.get('type') != 'Feature':
            raise ValueError('Canonical records must contain GeoJSON features.')
        properties = item.get('properties') or {}
        if not isinstance(properties, dict):
            raise ValueError('Canonical feature properties must be an object.')
        stable_id = item.get('id', properties.get('id', properties.get('source_id', properties.get('ID'))))
        if not isinstance(stable_id, (str, int)) or isinstance(stable_id, bool) or str(stable_id) == '':
            raise ValueError('Canonical records need stable string or integer identifiers.')
        geometry_data = item.get('geometry')
        if not isinstance(geometry_data, dict) or geometry_data.get('type') not in ('Point', 'Polygon', 'MultiPolygon'):
            raise ValueError('Canonical records contain an unsupported geometry.')
        geometry = shape(geometry_data)
        if geometry.is_empty or not geometry.is_valid:
            raise ValueError('Canonical records contain an invalid or unsupported geometry.')
        west, south, east, north = geometry.bounds
        if not np.isfinite(geometry.bounds).all() or not (-180 <= west <= east <= 180 and -90 <= south <= north <= 90):
            raise ValueError('Canonical coordinates exceed WGS84 bounds.')
        key = str(stable_id)
        record = {**item, 'id': key}
        if key in records and records[key] != record:
            raise ValueError('Conflicting canonical records share a stable identifier.')
        records[key] = record
    return records


@app.get('/api/features/{layer_id}/{feature_id}')
def feature(layer_id: str, feature_id: str, territory: Territory = 'pre2025'):
    layer = selected_layer(layer_id, territory)
    if not layer or not layer.get('capabilities', {}).get('canInspect'):
        raise HTTPException(404, 'Feature inspection is not available for this layer.')
    try:
        arrays = point_index(layer)
        if arrays is not None:
            matches = np.flatnonzero(arrays['id'].astype(str) == feature_id)
            value = feature_at(arrays, int(matches[0]), layer.get('classField', 'value')) if len(matches) else None
            if value and layer.get('render', {}).get('type') == 'point-index':
                path = local_path(layer.get('canonicalPath'))
                if not path or not path.exists():
                    raise ValueError('The original feature records are unavailable.')
                value = canonical_feature_records(str(path), path.stat().st_mtime_ns).get(feature_id)
        else:
            path = local_path(layer.get('canonicalPath'))
            if not path or not path.exists():
                raise ValueError('The original feature records are unavailable.')
            value = canonical_feature_records(str(path), path.stat().st_mtime_ns).get(feature_id)
    except IndexUnavailable as exc:
        raise HTTPException(503, {'code': 'index_unavailable', 'message': str(exc)})
    except AnalysisError as exc:
        raise HTTPException(422, {'code': exc.code, 'message': str(exc)})
    except (OSError, ValueError, KeyError, TypeError, CRSError, ShapelyError):
        raise HTTPException(503, 'The original feature records are unavailable or invalid. Prepare this layer again.')
    if not value:
        raise HTTPException(404, 'Feature identifier not found in canonical data.')
    return {'layerId': layer_id, 'feature': value, 'observationPeriod': layer.get('observation_period'), 'measurementConfidence': value.get('properties', {}).get(layer.get('confidenceField', '__none__')), 'note': 'No per-feature confidence is available unless an original confidence field is present.'}


@lru_cache(maxsize=4)
def display_boundary(path: str, modified: int):
    """Local, verified display geometry; never used to change analytical scopes."""
    data = json.loads(Path(path).read_text())
    if data.get('type') == 'FeatureCollection':
        geometry = unary_union([shape(feature['geometry']) for feature in data['features']])
    else:
        geometry = shape(data.get('geometry', data))
    if geometry.geom_type not in ('Polygon', 'MultiPolygon') or geometry.is_empty or not geometry.is_valid:
        raise ValueError('Invalid map display boundary')
    return geometry


@app.get('/api/inspect')
def inspect(layerId: str, lng: float = Query(ge=-180, le=180), lat: float = Query(ge=-90, le=90), territory: Territory = 'pre2025'):
    layer = selected_layer(layerId, territory)
    if not layer or not layer.get('rasterPath') or not layer.get('capabilities', {}).get('canInspect'):
        raise HTTPException(422, 'Canonical raster inspection is unavailable.')
    continuous = is_continuous_raster(layer)
    common = {'layerId': layerId, 'coordinates': [lng, lat], 'observationPeriod': layer.get('observation_period'),
              'unit': layer.get('unit', 'source units') if continuous else 'categorical label'}
    if continuous:
        common.update({'valueLabel': layer.get('valueLabel', 'Source value'),
                       'valueMeaning': layer.get('valueMeaning'), 'rasterKind': 'continuous'})
    clip = layer.get('displayClip') or {}
    boundary = local_path(clip.get('boundaryPath'))
    if boundary:
        try:
            geometry = display_boundary(str(boundary), boundary.stat().st_mtime_ns)
        except (OSError, ValueError, KeyError):
            raise HTTPException(422, 'The map display boundary is unavailable. Rebuild the display assets.')
        if not geometry.covers(Point(lng, lat)):
            return {**common, 'value': None, 'status': 'outside_display_boundary',
                    **({} if continuous else {'class': None}),
                    'note': f"This location is outside {clip.get('boundaryName', 'the area shown on this map')}."}
    # Inspection uses the verified original pixels inside the selected display boundary.
    # Inspection can read the same verified native source tile; analysis keeps rasterPath.
    inspection_layer = {**layer, 'rasterPath': layer.get('inspectionRasterPath') or layer['rasterPath']}
    try:
        values, statuses = sample_raster(inspection_layer, [[lng, lat]])
    except AnalysisError as exc:
        raise HTTPException(422, {'code': exc.code, 'message': str(exc)})
    except (OSError, rasterio.errors.RasterioIOError):
        raise HTTPException(503, 'The source raster is unavailable. Rebuild the layer from its verified original.')
    value = values[0]
    return {**common, 'value': value, 'status': statuses[0],
            **({} if continuous else {'class': _class_map(layer).get(value)})}


@app.post('/api/analysis')
def run_analysis(request: AnalysisRequest):
    try:
        with ANALYSIS_LOCK:
            return analyze(request.layerIds, request.scope, request.aoi, request.years, territory=request.territory)
    except (OSError, rasterio.errors.RasterioIOError, IndexUnavailable) as exc:
        raise HTTPException(422, {'code': 'unavailable_input', 'message': 'A canonical analytical asset is missing or unreadable. Run acquisition validation.'})
    except AnalysisError as exc:
        raise HTTPException(422, {'code': exc.code, 'message': str(exc)})


@app.get('/api/analysis/{analysis_id}')
def get_analysis(analysis_id: str):
    return json.loads(result_file(analysis_id).read_text())


@app.post('/api/administrative/analysis')
def run_administrative_analysis(request: AdministrativeAnalysisRequest):
    try:
        with ANALYSIS_LOCK:
            return analyze_administrative(request.unitId, request.layerIds, request.territory)
    except (OSError, rasterio.errors.RasterioIOError, IndexUnavailable):
        raise HTTPException(422, {'code': 'unavailable_input', 'message': 'A local research or boundary source is missing or unreadable.'})
    except AnalysisError as exc:
        raise HTTPException(422, {'code': exc.code, 'message': str(exc)})


@app.get('/api/analysis/{analysis_id}/features')
def analysis_features(analysis_id: str):
    return FileResponse(result_file(analysis_id, '.features.geojson'), media_type='application/geo+json')


@app.get('/api/analysis/{analysis_id}/grid')
def analysis_grid(analysis_id: str):
    return FileResponse(result_file(analysis_id, '.grid.geojson'), media_type='application/geo+json')


@app.get('/api/analysis/{analysis_id}/export')
def export_analysis(analysis_id: str, format: Literal['json', 'csv', 'geojson'] = 'json'):
    path = result_file(analysis_id)
    if format == 'json':
        return FileResponse(path, filename=analysis_id + '.json', media_type='application/json')
    if format == 'geojson':
        return FileResponse(result_file(analysis_id, '.features.geojson'), filename=analysis_id + '.geojson', media_type='application/geo+json')
    evidence = json.loads(path.read_text())
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(['analysis_id', 'metric_id', 'label', 'value', 'unit', 'numerator', 'denominator', 'share_percent', 'source_ids', 'method', 'years', 'valid_coverage_percent'])
    for metric in evidence['metrics']:
        writer.writerow([analysis_id, metric['id'], metric['label'], metric['value'], metric['unit'], metric.get('numerator'), metric.get('denominator'), metric.get('sharePercent'), ';'.join(metric['sourceIds']), evidence['method']['id'], json.dumps(evidence['years']), evidence['coverage'].get('coveragePercent')])
    return Response(out.getvalue(), media_type='text/csv', headers={'Content-Disposition': f'attachment; filename="{analysis_id}.csv"'})


@app.post('/api/insights')
async def insights(request: InsightsRequest):
    if not configured():
        raise HTTPException(503, {'code': 'ai_not_configured', 'message': 'AI not configured', 'setup': 'Set OPENAI_API_KEY and OPENAI_MODEL in server-only .env, then restart the API.'})
    evidence = json.loads(result_file(request.analysisId).read_text())
    try:
        return await generate(evidence, request.question)
    except InsightError as exc:
        raise HTTPException(502, {'code': 'ai_request_or_evidence_failure', 'message': str(exc)})


def indexed_point_display(layer, west, south, east, north, limit):
    if east <= west or north <= south:
        raise HTTPException(422, 'Display bounds must have positive width and height.')
    if not layer or layer.get('acquisition') != 'ready':
        raise HTTPException(503, 'Canonical point data are not available.')
    try:
        arrays = point_index(layer)
    except IndexUnavailable as exc:
        raise HTTPException(503, {'code': 'index_unavailable', 'message': str(exc)})
    if arrays is None:
        raise HTTPException(503, 'Canonical centroid index is not available. Run acquisition/preparation.')
    positions = bbox_indices(arrays, (west, south, east, north))
    total = len(positions)
    # Stable source order, explicit display limit. This subset is never an analytical denominator.
    features = [feature_at(arrays, int(position), layer.get('classField', 'value')) for position in positions[:limit]]
    return {'type': 'FeatureCollection', 'features': features, 'metadata': {'matchedCount': total, 'returnedCount': len(features), 'limit': limit, 'truncated': total > limit, 'purpose': 'Display only; returned records are a bounded viewport subset of the canonical index.', 'note': 'Zoom in to inspect all records in this view.' if total > limit else None}}


@app.get('/api/craters/display')
def crater_display(west: float = Query(ge=-180, le=180), south: float = Query(ge=-90, le=90), east: float = Query(ge=-180, le=180), north: float = Query(ge=-90, le=90), limit: int = Query(default=20000, ge=1, le=20000), territory: Territory = 'pre2025'):
    return indexed_point_display(selected_layer('zenodo-crater-predictions', territory), west, south, east, north, limit)


@app.get('/api/points/{layer_id}/display')
def point_display(layer_id: str, west: float = Query(ge=-180, le=180), south: float = Query(ge=-90, le=90), east: float = Query(ge=-180, le=180), north: float = Query(ge=-90, le=90), limit: int = Query(default=20000, ge=1, le=20000), territory: Territory = 'pre2025'):
    layer = selected_layer(layer_id, territory)
    if not layer:
        raise HTTPException(404, 'Unknown map layer.')
    if not layer.get('capabilities', {}).get('canRender') or layer.get('render', {}).get('type') not in ('point-index', 'crater-index'):
        raise HTTPException(422, 'Indexed point display is unavailable for this layer.')
    return indexed_point_display(layer, west, south, east, north, limit)


@app.get('/api/access-report')
def access_report():
    path = ROOT / 'DATA_ACCESS_REPORT.json'
    if not path.exists():
        return {'status': 'not_attempted', 'message': 'Run the acquisition script to generate the dated access report.'}
    return FileResponse(path, media_type='application/json')


@app.get('/api/analysis/{analysis_id}/aoi')
def analysis_aoi(analysis_id: str):
    return FileResponse(result_file(analysis_id, '.aoi.geojson'), media_type='application/geo+json')


@app.get('/api/analysis/{analysis_id}/province-aoi')
def analysis_province_aoi(analysis_id: str):
    return FileResponse(result_file(analysis_id, '.province-aoi.geojson'), media_type='application/geo+json')

# Build first for a single-process local production preview. API routes retain precedence.
if (ROOT / 'dist').is_dir():
    app.mount('/', StaticFiles(directory=ROOT / 'dist', html=True), name='research-web')
