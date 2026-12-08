#!/usr/bin/env python3
"""Derive a documented pre-2025 Quảng Trị outline from real 2020 districts.

The ten source district geometries are joined after matching their exact unique
names to the official NSO province membership. No geometry is drawn or repaired.
The derived province is a display reference, not a survey/legal certification.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse
import zipfile

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / 'data/raw'
PROCESSED = ROOT / 'data/processed'
DERIVED = ROOT / 'data/derived'
SOURCE = RAW / 'geoboundaries/pre2025-2020/VNM_ADM2.zip'
SOURCE_URL = 'https://media.githubusercontent.com/media/wmgeolab/geoBoundaries/9469f09/sourceData/gbOpen/VNM_ADM2.zip'
DISCOVERY_URL = 'https://api.github.com/repos/wmgeolab/geoBoundaries/contents/sourceData/gbOpen/VNM_ADM2.zip?ref=9469f09'
METADATA_URL = 'https://www.geoboundaries.org/api/current/gbOpen/VNM/ADM2/'
PINNED_SHA256 = '063de5623c512650f87c24376a3f66ec74c224042bece2cc72774e96f4b18c8a'
EXPECTED_BYTES = 12092925
BOUNDARY = PROCESSED / 'quang-tri-pre2025-boundary.geojson'
BOUNDARY_URL = '/api/data/quang-tri-pre2025-boundary.geojson'
PROVENANCE = ROOT / 'data/manifests/quang-tri-pre2025-boundary.json'
STATE = ROOT / 'data/manifests/pre2025-province-display-clip.json'
VERSION = 'pre2025-province-display-v1'
LICENSE = 'Creative Commons Attribution 3.0 Intergovernmental Organisations (CC BY 3.0 IGO)'
ATTRIBUTION = 'OCHA ROAP / Government of Viet Nam (2020), via geoBoundaries; derived province outline; CC BY 3.0 IGO'
MEMBERS = [
    ('Dong Ha', 'Đông Hà', '461', 'city'),
    ('Quang Tri', 'Quảng Trị', '462', 'town'),
    ('Vinh Linh', 'Vĩnh Linh', '464', 'district'),
    ('Huong Hoa', 'Hướng Hóa', '465', 'district'),
    ('Gio Linh', 'Gio Linh', '466', 'district'),
    ('Da Krong', 'Đakrông', '467', 'district'),
    ('Cam Lo', 'Cam Lộ', '468', 'district'),
    ('Trieu Phong', 'Triệu Phong', '469', 'district'),
    ('Hai Lang', 'Hải Lăng', '470', 'district'),
    ('Con Co', 'Cồn Cỏ', '471', 'district'),
]
MEMBERSHIP_SOURCES = [
    {'url': 'https://thongkequangtri.nso.gov.vn/storage/manager/niengiam_tk/THZ2Zmp-a36aa85d-74f9-4ce0-a7ee-0229422e90ff.pdf', 'title': 'Quảng Trị Statistical Yearbook 2024', 'publisher': 'Quảng Trị statistics office / National Statistics Office of Viet Nam', 'pdfPage': 29, 'pdfZeroBasedPage': 28, 'tableObservationDate': '2024-12-31', 'evidence': 'Official table lists the same ten district-level units: eight districts, one town and one city.'},
    {'url': 'https://www.nso.gov.vn/wp-content/uploads/2023/05/Bao-cao-PTDB-nam-2022.pdf', 'title': 'NSO provincial statistical report (2022 publication)', 'pdfPage': 732, 'printedPage': 726, 'tableObservationYear': '2019', 'evidence': 'Province code 45 lists district codes 461,462,464,465,466,467,468,469,470,471. Codes are independently joined membership metadata; the source shapefile itself has only Name and Level.'},
]
ANALYTICAL_FILES = ['data/processed/worldcover.tif', 'data/processed/coverage.geojson', 'data/processed/craters.npz', 'data/processed/craters.geojson']


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as file:
        for block in iter(lambda: file.read(1024 * 1024), b''): digest.update(block)
    return digest.hexdigest()


def dump(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    temporary.replace(path)


def acquire_pre2025():
    """Download the pinned provider archive once and record its actual receipt."""
    import requests
    allowed = {'api.github.com', 'media.githubusercontent.com', 'raw.githubusercontent.com', 'github.com'}
    for url, path, maximum in [(DISCOVERY_URL, RAW / 'metadata/geoboundaries-VNM-ADM2-source-discovery.json', 1000000), (SOURCE_URL, SOURCE, 20000000)]:
        if urlparse(url).hostname not in allowed: raise ValueError('Source host not allowed')
        path.parent.mkdir(parents=True, exist_ok=True)
        with requests.get(url, timeout=40, stream=True, headers={'User-Agent': 'RENEW-local-research/1.0'}) as response:
            response.raise_for_status()
            if urlparse(response.url).hostname not in allowed: raise ValueError('Redirect host not allowed')
            declared = response.headers.get('Content-Length')
            if declared and int(declared) > maximum: raise ValueError('Boundary source exceeds size limit')
            temporary = path.with_name(path.name + '.part'); size = 0
            with temporary.open('wb') as out:
                for block in response.iter_content(1024 * 1024):
                    size += len(block)
                    if size > maximum: raise ValueError('Boundary source exceeds size limit')
                    out.write(block)
            if path == SOURCE:
                if size != EXPECTED_BYTES or sha(temporary) != PINNED_SHA256: raise ValueError('Pinned source checksum or size mismatch')
                with zipfile.ZipFile(temporary) as archive:
                    if 'meta.txt' not in archive.namelist(): raise ValueError('Not the provider boundary archive')
            else:
                content = json.loads(temporary.read_text())
                if content.get('download_url') != SOURCE_URL or content.get('size') != EXPECTED_BYTES: raise ValueError('Provider archive discovery metadata mismatch')
            temporary.replace(path)
            dump(path.with_name(path.name + '.download.json'), {'url': url, 'resolvedUrl': response.url, 'retrievedAt': datetime.now(timezone.utc).isoformat(), 'httpStatus': response.status_code, 'bytes': size, 'sha256': sha(path)})
    # The pinned archive's own meta.txt is authoritative for its vintage/license.
    # Archive the mutable provider API separately when it is reachable.
    metadata_path = RAW / 'metadata/geoboundaries-VNM-ADM2.json'
    try:
        response = requests.get(METADATA_URL, timeout=15, headers={'User-Agent': 'RENEW-local-research/1.0'})
        response.raise_for_status()
        provider = response.json()
        if provider.get('boundaryYearRepresented') != '2020' or str(provider.get('admUnitCount')) != '708':
            raise ValueError('Current provider API no longer describes the pinned 2020 source')
        dump(metadata_path, provider)
        dump(metadata_path.with_name(metadata_path.name + '.download.json'), {'url': METADATA_URL, 'resolvedUrl': response.url, 'retrievedAt': datetime.now(timezone.utc).isoformat(), 'httpStatus': response.status_code, 'archivedJsonSHA256': sha(metadata_path)})
    except Exception as exc:
        dump(metadata_path.with_name(metadata_path.name + '.attempt.json'), {'url': METADATA_URL, 'attemptedAt': datetime.now(timezone.utc).isoformat(), 'result': 'failed', 'reason': str(exc), 'fallback': 'Pinned original source ZIP meta.txt supplies the verified vintage, source and license'})


def prepare_boundary():
    import shapefile
    from shapely.geometry import shape, mapping
    from shapely.ops import unary_union, transform
    from shapely import get_num_coordinates
    from pyproj import CRS, Transformer
    if not SOURCE.exists() or SOURCE.stat().st_size != EXPECTED_BYTES or sha(SOURCE) != PINNED_SHA256:
        raise ValueError('Pinned 2020 district source is absent or invalid; run scripts/clip_worldcover.py --acquire')
    with zipfile.ZipFile(SOURCE) as archive:
        for info in archive.infolist():
            path = PurePosixPath(info.filename)
            if path.is_absolute() or '..' in path.parts or info.file_size > 100000000: raise ValueError('Unsafe source ZIP member')
        meta = archive.read('meta.txt').decode('utf8')
        for expected in ['Boundary Representative of Year: 2020', 'Source 1: OCHA ROAP', 'Source 2: Government of Viet Nam', LICENSE]:
            if expected not in meta: raise ValueError('Source metadata/vintage/license mismatch')
        crs = CRS.from_wkt(archive.read('VNM_ADM2.prj').decode())
        if not crs.equals(CRS.from_epsg(4326), ignore_axis_order=True): raise ValueError('District source CRS is not WGS84')
        reader = shapefile.Reader(shp=io.BytesIO(archive.read('VNM_ADM2.shp')), shx=io.BytesIO(archive.read('VNM_ADM2.shx')), dbf=io.BytesIO(archive.read('VNM_ADM2.dbf')), encoding='utf8')
        if len(reader) != 708: raise ValueError('Unexpected original district count')
        wanted = {name: (native, code, unit) for name, native, code, unit in MEMBERS}
        chosen = []; members = []; source_features = []
        for row, record in enumerate(reader.iterShapeRecords()):
            attributes = record.record.as_dict(); name = attributes['Name']
            if name not in wanted: continue
            if attributes.get('Level') != 'ADM2': raise ValueError('Selected source row is not a district-level unit')
            geometry = shape(record.shape.__geo_interface__)
            if not geometry.is_valid or geometry.is_empty or geometry.geom_type not in ('Polygon', 'MultiPolygon'): raise ValueError(f'Invalid source geometry: {name}')
            west, south, east, north = geometry.bounds
            if not (106 < west < east < 108 and 16 < south < north < 18): raise ValueError('Selected district outside Quảng Trị region')
            native, code, unit = wanted[name]
            member = {'sourceRow': row, 'sourceName': name, 'nativeName': native, 'officialProvinceCode': '45', 'officialCode': code, 'officialUnitType': unit, 'sourceAttributes': attributes, 'coordinateCount': int(get_num_coordinates(geometry)), 'geometryType': geometry.geom_type, 'geometryWkbSHA256': hashlib.sha256(geometry.wkb).hexdigest()}
            members.append(member); chosen.append(geometry)
            source_features.append({'type': 'Feature', 'id': f'source-row-{row}', 'properties': member, 'geometry': mapping(geometry)})
        if Counter(item['sourceName'] for item in members) != Counter(wanted.keys()): raise ValueError('Each official district must match exactly one original source Name')
        result = unary_union(chosen)
        if not result.is_valid or result.is_empty or result.geom_type != 'MultiPolygon' or len(result.geoms) != 2: raise ValueError('Province dissolve did not produce valid mainland plus Cồn Cỏ')
        project = Transformer.from_crs(4326, 32648, always_xy=True)
        area = transform(project.transform, result).area
        properties = {'name': 'Quảng Trị province · pre-2025', 'boundaryYear': '2020', 'dataNature': 'derived', 'source': 'OCHA ROAP, Government of Viet Nam, via geoBoundaries', 'sourceBoundaryLevel': 'ADM2', 'sourceCommit': '9469f09', 'license': LICENSE, 'attribution': ATTRIBUTION, 'officialProvinceCode': '45', 'memberCount': 10, 'includesConCo': True, 'method': 'Union of the ten exact unique source district names, independently matched to official NSO province membership; no geometry edits or smoothing', 'isStudyCoverage': False}
        collection = {'type': 'FeatureCollection', 'features': [{'type': 'Feature', 'id': 'quang-tri-pre2025-derived-2020', 'properties': properties, 'geometry': mapping(result)}]}
        dump(BOUNDARY, collection); dump(DERIVED / BOUNDARY.name, collection)
        dump(PROCESSED / 'quang-tri-pre2025-districts.geojson', {'type': 'FeatureCollection', 'features': source_features})
        dump(RAW / 'metadata/geoboundaries-VNM-ADM2-original-meta.json', {'sourceArchive': str(SOURCE.relative_to(ROOT)), 'metadataText': meta, 'nativeCrs': crs.to_string(), 'archiveMemberSha256': {name: hashlib.sha256(archive.read(name)).hexdigest() for name in archive.namelist()}, 'originalFieldNames': [field[0] for field in reader.fields[1:]]})
    receipt_file = SOURCE.with_name(SOURCE.name + '.download.json')
    receipt = json.loads(receipt_file.read_text()) if receipt_file.exists() else {}
    provenance = {'version': 'quang-tri-pre2025-boundary-v1', 'preparedAt': datetime.now(timezone.utc).isoformat(), 'sourceUrl': METADATA_URL, 'sourceArchiveUrl': SOURCE_URL, 'sourceDiscoveryUrl': DISCOVERY_URL, 'sourceArchive': str(SOURCE.relative_to(ROOT)), 'sourceSHA256': PINNED_SHA256, 'providerLfsSHA256Verified': True, 'sourceBytes': SOURCE.stat().st_size, 'retrievedAt': receipt.get('retrievedAt'), 'retrievalBasis': 'Recorded source HTTP receipt' if receipt else 'Exact retrieval time unrecorded; no timestamp invented', 'sourceYear': '2020', 'sourceMetadata': meta, 'sourceFeatureCount': 708, 'sourceOriginalFields': ['Name', 'Level'], 'sourceCrs': 'EPSG:4326', 'membershipSources': MEMBERSHIP_SOURCES, 'membershipSelection': 'Exact unique source Name matches; official codes joined from independent NSO evidence, not claimed as original source fields', 'members': sorted(members, key=lambda member: member['officialCode']), 'geometryPath': str(BOUNDARY.relative_to(ROOT)), 'geometrySHA256': sha(BOUNDARY), 'bounds': list(result.bounds), 'geometryType': result.geom_type, 'polygonParts': len(result.geoms), 'interiorHoles': sum(len(part.interiors) for part in result.geoms), 'coordinateCount': int(get_num_coordinates(result)), 'areaUtm48nM2': area, 'license': LICENSE, 'attribution': ATTRIBUTION, 'limitations': ['A province outline derived from 2020 district polygons, not an original ADM1 record or survey-certified legal boundary.', 'More detailed source geometry is not itself a quantified guarantee of positional accuracy.', 'Canonical historical imagery coverage and analytical data are not replaced.']}
    dump(PROVENANCE, provenance)
    return result, provenance


def prepare_pre2025_display(classes):
    import numpy as np
    import rasterio
    from rasterio.features import geometry_mask
    from rasterio.transform import from_bounds
    from rasterio.warp import reproject, Resampling
    from shapely.geometry import mapping
    from shapely.ops import transform
    from pyproj import Transformer
    from PIL import Image
    geometry, provenance = prepare_boundary()
    source = RAW / 'ESA_WorldCover_10m_2021_v200_N15E105_Map.tif'
    raw_hash = sha(source); geometry_hash = sha(BOUNDARY)
    png = DERIVED / 'worldcover-quang-tri-pre2025.png'
    if STATE.exists() and png.exists():
        cached = json.loads(STATE.read_text())
        if cached.get('processingVersion') == VERSION and cached.get('rawSHA256') == raw_hash and cached.get('geometrySHA256') == geometry_hash and cached.get('displaySHA256') == sha(png): return cached
    project = Transformer.from_crs(4326,3857,always_xy=True); inverse = Transformer.from_crs(3857,4326,always_xy=True)
    projected = transform(project.transform, geometry)
    if not projected.is_valid or projected.is_empty: raise ValueError('Province is invalid after display projection')
    west,south,east,north = projected.bounds
    scale = 2000/max(east-west,north-south); width=max(1,round((east-west)*scale));height=max(1,round((north-south)*scale))
    grid = from_bounds(west,south,east,north,width,height); labels=np.zeros((height,width),dtype='uint8')
    with rasterio.open(source) as raster:
        if raster.crs.to_epsg()!=4326 or raster.count!=1 or raster.dtypes!=('uint8',): raise ValueError('Unexpected native land-cover schema')
        gw,gs,ge,gn=geometry.bounds
        if not(raster.bounds.left<=gw<ge<=raster.bounds.right and raster.bounds.bottom<=gs<gn<=raster.bounds.top): raise ValueError('WorldCover does not cover all province parts')
        reproject(source=rasterio.band(raster,1),destination=labels,src_transform=raster.transform,src_crs=raster.crs,src_nodata=0,dst_transform=grid,dst_crs='EPSG:3857',dst_nodata=0,resampling=Resampling.nearest)
    inside=geometry_mask([mapping(projected)],labels.shape,grid,invert=True,all_touched=False)
    if not set(np.unique(labels)).issubset({0,*[item['value'] for item in classes]}): raise ValueError('Undocumented land-cover classes')
    rgba=np.zeros((*labels.shape,4),dtype='uint8')
    for item in classes:
        rgba[inside&(labels==item['value'])]=[int(item['color'][i:i+2],16) for i in (1,3,5)]+[255]
    if not np.any(rgba[:,:,3]) or not np.any(~inside): raise ValueError('Invalid transparent province mask')
    temp=png.with_name(png.name+'.tmp');Image.fromarray(rgba).save(temp,format='PNG');temp.replace(png)
    ll=inverse.transform(west,south);ur=inverse.transform(east,north);bounds=[ll[0],ll[1],ur[0],ur[1]]
    coords=[[bounds[0],bounds[3]],[bounds[2],bounds[3]],[bounds[2],bounds[1]],[bounds[0],bounds[1]]]
    province={'name':'Quảng Trị province · pre-2025','boundaryYear':'2020','boundaryId':'VNM-ADM2-81297802-derived-quang-tri','publisher':'OCHA ROAP / Government of Viet Nam, via geoBoundaries','source':'2020 district boundary geometries dissolved using official NSO province membership','sourceUrl':METADATA_URL,'rawAssetUrl':SOURCE_URL,'license':LICENSE,'attribution':ATTRIBUTION,'geojsonUrl':BOUNDARY_URL,'canonicalPath':str(BOUNDARY.relative_to(ROOT)),'bounds':list(geometry.bounds),'geometrySHA256':geometry_hash,'rawSHA256':PINNED_SHA256,'retrievedAt':provenance['retrievedAt'],'buildDate':'Pinned geoBoundaries source revision 9469f09','isStudyCoverage':False,'derived':True,'memberCount':10,'includesConCo':True,'provenancePath':str(PROVENANCE.relative_to(ROOT)),'limitations':provenance['limitations']}
    clip={'status':'ready','type':'province-boundary','boundaryName':province['name'],'boundaryId':province['boundaryId'],'boundaryYear':'2020','boundaryUrl':BOUNDARY_URL,'boundaryPath':str(BOUNDARY.relative_to(ROOT)),'attribution':ATTRIBUTION,'geometrySHA256':geometry_hash,'rawSourceSHA256':raw_hash,'displaySHA256':sha(png),'displayCRS':'EPSG:3857','resampling':'nearest','description':'Land cover clipped to a derived 2020 outline of pre-2025 Quảng Trị, including Cồn Cỏ. Historical imagery study coverage remains separate analytical metadata.'}
    result={'processingVersion':VERSION,'preparedAt':datetime.now(timezone.utc).isoformat(),'rawSource':str(source.relative_to(ROOT)),'rawSHA256':raw_hash,'boundaryCollectionSHA256':PINNED_SHA256,'geometrySHA256':geometry_hash,'displaySHA256':sha(png),'displayBounds':bounds,'imageCoordinates':coords,'displayCRS':'EPSG:3857','displayTransform':list(grid)[:6],'displayShape':[height,width],'displayResampling':'nearest','maskPolicy':{'geometry':str(BOUNDARY.relative_to(ROOT)),'allTouched':False,'pixelRule':'Pixel centre within union of ten government/OCHA 2020 districts and valid native land-cover class','outsideProvinceAlpha':0,'nodataAlpha':0},'displayUrl':'/api/data/worldcover-quang-tri-pre2025.png','displayClip':clip,'provinceBoundary':province,'inspectionRasterPath':str(source.relative_to(ROOT)),'validInsideProvincePixels':int(np.count_nonzero(rgba[:,:,3])),'outsideProvincePixels':int(np.count_nonzero(~inside)),'nodataInsideProvincePixels':int(np.count_nonzero(inside&(labels==0))),'visibleClassValues':[int(value) for value in np.unique(labels[rgba[:,:,3]>0])]}
    dump(STATE,result)
    return result


def apply_pre2025_manifest(metadata):
    path=ROOT/'data/manifest.json';manifest=json.loads(path.read_text());layer=next(row for row in manifest['layers'] if row['id']=='esa-worldcover')
    for key in ['provinceBoundary','studyDisplayBoundary']:
        previous=manifest.pop(key,None)
        if previous and previous.get('boundaryYear') != '2020':manifest.setdefault('archivedDisplayReferences',{})[key] = {**previous,'active':False}
    layer.update({'imageUrl':metadata['displayUrl'],'imageCoordinates':metadata['imageCoordinates'],'rasterCoordinates':metadata['imageCoordinates'],'bounds':metadata['displayBounds'],'displayBounds':metadata['displayBounds'],'render':{'type':'image','url':metadata['displayUrl'],'coordinates':metadata['imageCoordinates']},'displayClip':metadata['displayClip'],'inspectionRasterPath':metadata['inspectionRasterPath'],'displayMetadata':{key:metadata[key] for key in ['displayCRS','displayTransform','displayShape','displayResampling','displaySHA256','maskPolicy']},'display_boundary_url':metadata['displayClip']['boundaryUrl']})
    layer['limitations']=[text for text in layer.get('limitations',[]) if not text.startswith('Map display is cropped') and not text.startswith('Map display follows') and not text.startswith('Land-cover display is clipped') and not text.startswith('Display uses a pre-2025')]
    layer['limitations'].append('Display uses a pre-2025 Quảng Trị outline derived from 2020 government/OCHA districts. It is not a survey-certified legal boundary; analysis retains its original research extent.')
    layer['processing_steps']=[text for text in layer.get('processing_steps',[]) if 'display mask' not in text and 'made all pixels outside' not in text and 'dashe' not in text and 'masked display to the exact unsmoothed union' not in text]
    layer['processing_steps'].append('Reprojected native WorldCover labels to EPSG:3857 using nearest-neighbour resampling; masked display to the exact unsmoothed union of ten 2020 government/OCHA districts matched to official NSO pre-2025 province membership.')
    layer['attribution']='© ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover consortium; boundary: '+ATTRIBUTION
    manifest['provinceBoundary']=metadata['provinceBoundary']
    province_state=ROOT/'data/manifests/province-display-clip.json'
    if province_state.exists():
        old_province=json.loads(province_state.read_text())
        manifest.setdefault('archivedDisplayReferences',{})['provinceBoundary']={**old_province['provinceBoundary'],'active':False,'reason':'Archived generalized 2008 reference; active map uses the derived 2020 pre-2025 boundary.'}
    study_state=ROOT/'data/manifests/study-display-clip.json'
    if study_state.exists():
        old_study=json.loads(study_state.read_text())
        manifest.setdefault('archivedDisplayReferences',{})['studyDisplayBoundary']={**old_study['displayClip'],'active':False,'reason':'Archived display option; active map uses the pre-2025 province boundary.'}
    source={**metadata['provinceBoundary'],'id':'geoboundaries-vietnam','name':'geoBoundaries — Vietnam','cluster':'Boundaries','importance':1,'acquisition':'ready','capabilities':{'canRender':False,'canInspect':False,'canAnalyze':False},'dataNature':'derived','observation_period':'2020 source geometry; pre-2025 province membership','source_url':METADATA_URL,'raw_asset_url':SOURCE_URL,'license':LICENSE,'release_version':'geoBoundaries source revision 9469f09 / 2020 districts','checksum':PINNED_SHA256,'retrieved_at':metadata['provinceBoundary']['retrievedAt'],'retrieval_date':metadata['provinceBoundary']['retrievedAt'][:10] if metadata['provinceBoundary']['retrievedAt'] else None,'description':'Pre-2025 Quảng Trị outline derived by joining ten government/OCHA 2020 district boundaries, including Cồn Cỏ. Membership is checked against official NSO tables.','access_result':'Original pinned source archive downloaded and checksum verified; all ten unique member geometries and their union are valid. Derived boundary used for map display only.','boundaryReferenceReady':True,'usedAsDisplayBoundary':True,'activeDisplayReference':True,'processing_steps':['Verified pinned original source ZIP SHA-256 and original metadata: Government of Viet Nam / OCHA ROAP, 2020, CC BY 3.0 IGO.','Matched ten exact unique Name records to the official NSO province membership; official codes are joined evidence, not source attributes.','Dissolved the ten original valid geometries without manual edits, smoothing or repair, preserving mainland and Cồn Cỏ.','Used the derived province only for map display and inspection; historical study coverage and canonical analytical files remain unchanged.'],'limitations':metadata['provinceBoundary']['limitations'],'membershipSources':MEMBERSHIP_SOURCES}
    manifest['sources']=[row for row in manifest.get('sources',[]) if row.get('id')!='geoboundaries-vietnam']+[source]
    manifest['generatedAt']=datetime.now(timezone.utc).isoformat();dump(path,manifest);return source


def update_pre2025_reports(metadata,source):
    path=ROOT/'DATA_ACCESS_REPORT.json';report=json.loads(path.read_text())
    for key in ['provinceDisplayClip','studyDisplayClip']:
        previous=report.pop(key,None)
        if previous and previous.get('processingVersion') != VERSION:report.setdefault('archivedDisplayClips',{})[key]={**previous,'active':False}
    report['provinceDisplayClip']=metadata;report['activeDisplayClip']={'type':'province-boundary','boundaryYear':'2020','manifest':str(STATE.relative_to(ROOT)),'geometry':metadata['displayClip']['boundaryPath']}
    for key,state_name in [('province','province-display-clip.json'),('studyDisplayClip','study-display-clip.json')]:
        archived_path=ROOT/'data/manifests'/state_name
        if archived_path.exists():report.setdefault('archivedDisplayClips',{})[key]={**json.loads(archived_path.read_text()),'active':False}
    report['attempts']=[row for row in report.get('attempts',[]) if row.get('sourceId')!='geoboundaries-vietnam']+[{'sourceId':'geoboundaries-vietnam','source':METADATA_URL,'attemptedAt':source.get('retrieved_at'),'status':'ready_derived_pre2025_boundary','route':SOURCE_URL,'sha256':PINNED_SHA256,'boundaryYear':'2020','purpose':'Display-only province outline derived from ten government/OCHA districts with independently verified official membership; no legal accuracy certification.'}]
    report['unattemptedSourceCount']=32;report['generatedAt']=datetime.now(timezone.utc).isoformat();dump(path,report);dump(ROOT/'data/manifests/acquisition.json',report)
    text_path=ROOT/'DATA_ACCESS_REPORT.md';text=text_path.read_text();marker='\n## Active pre-2025 province display boundary\n'
    if marker in text:text=text[:text.index(marker)]
    text=text.replace('## Active display boundary\n','## Historical study display (inactive)\n')
    text=text.replace('The active WorldCover display is clipped to the **same dashed historical-imagery study footprint** shown on the map:', 'The archived study-area display was clipped to the **historical-imagery study footprint**:')
    text=text.replace('The old province geometry and display are retained only as acquired reference artifacts and are no longer active map outlines.', 'This display remains an explicit optional mode; the active map now uses the derived 2020 province outline below.')
    text=text.replace('33 catalogue entries have not been acquired or inspected in this initial slice, in addition to two metadata/reference-only inspections and two acquired analytical datasets.', 'The initial slice had 33 unattempted catalogue entries. The boundary reference has since been acquired; 32 remain unattempted, in addition to the two earlier reference inspections and two analytical datasets.')
    text+='\n## Active pre-2025 province display boundary\n\nThe active land-cover mask now uses a derived **2020** outline of the old Quảng Trị province. Ten exact unique government/OCHA district records are joined after their province membership is checked against official NSO tables. Mainland and Cồn Cỏ are preserved. No original source geometry is edited or smoothed. This is a better-documented, more detailed research reference, not a survey-certified legal boundary.\n\n'
    text+=f'Source archive: {SOURCE_URL}\n\nProvider SHA-256 verified: `{PINNED_SHA256}`. License: {LICENSE}. HTTP retrieval completed: {source.get("retrieved_at")}. Detailed membership, individual source rows, official codes and source/member checksums: `data/manifests/quang-tri-pre2025-boundary.json`. Display mask parameters and output checksums: `data/manifests/pre2025-province-display-clip.json`.\n\n'
    text+='The 2008 province reference and historical study-area display are retained as inactive artifacts. The current single province outline is also the exact display clipping geometry. Original crater data, analytical WorldCover raster and full historical-imagery study footprint are unchanged.\n'
    temporary=text_path.with_name(text_path.name+'.tmp');temporary.write_text(text);temporary.replace(text_path)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--acquire',action='store_true');args=parser.parse_args()
    if args.acquire:acquire_pre2025()
    from acquire import LAND_CLASSES
    before={name:sha(ROOT/name) for name in ANALYTICAL_FILES}
    metadata=prepare_pre2025_display(LAND_CLASSES);source=apply_pre2025_manifest(metadata);update_pre2025_reports(metadata,source)
    assert before=={name:sha(ROOT/name) for name in ANALYTICAL_FILES},'Analytical files were changed'
    print(json.dumps({'boundaryYear':'2020','members':10,'display':metadata['displayUrl'],'displayShape':metadata['displayShape'],'transparentExteriorPixels':metadata['outsideProvincePixels'],'validInteriorPixels':metadata['validInsideProvincePixels'],'canonicalFilesUnchanged':True},indent=2))


if __name__=='__main__':main()
