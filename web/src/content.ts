/**
 * Plain-language presentation copy only. Source records, analysis objects,
 * identifiers, dates, units and downloaded files are never changed here.
 * Unrecognised text is returned unchanged rather than guessed at.
 */
const fieldLabels: Record<string, string> = {
  OBJECTID: 'Original record ID',
  nativeName: 'Administrative unit name',
  ma_tinh: 'Province code',
  ten_tinh: 'Province',
  ma_huyen: 'District code',
  ten_huyen: 'District name',
  ma_xa: 'Commune / ward code',
  ten_xa: 'Administrative unit name',
  loai: 'Unit type',
  cap: 'Administrative level',
  stt: 'Source list number',
  sap_nhap: 'Former units combined',
  tru_so: 'Administrative office',
  dtich_km2: 'Source area (km²)',
  dan_so: 'Source population',
  matdo_km2: 'People per km²',
  record_id: 'Source record ID',
  administrativeEra: 'Boundary era',
  sourceName: 'Original boundary name',
  officialCode: 'District code',
  officialProvinceCode: 'Province code',
  officialUnitType: 'Administrative unit type',
  sourceRow: 'Original source row',
  sourceAttributes: 'Original boundary attributes',
  DATE_: 'Recorded date',
  AIRCRAFT: 'Aircraft',
  NUM_ACRFT: 'Recorded aircraft count',
  ORDNANCE: 'Ordnance',
  ORD_CLASS: 'Ordnance class',
  CATEGORY: 'Category',
  TARGET: 'Recorded target',
  BDA: 'Recorded damage assessment',
  LOAD_QTY: 'Recorded load quantity',
  LOAD_LBS: 'Recorded load weight (lb)',
  LATITUDE: 'Latitude',
  LONGITUDE: 'Longitude',
  LAT_IND60: 'Source latitude reference',
  LON_IND60: 'Source longitude reference',
  id: 'Record ID',
  detection_id: 'Detection ID',
  source_id: 'Original record ID',
  value: 'Source class code',
  class: 'Land-cover class',
  status: 'Data available at this point',
  coordinates: 'Map coordinates',
  longitude: 'Longitude',
  latitude: 'Latitude',
  count: 'Records in this cell',
  grid_size_m: 'Cell width (metres)',
  gridSizeM: 'Cell width (metres)',
  craterClassCounts: 'Crater counts by source class',
  landcoverCounts: 'Crater counts by land-cover class',
  analysis_landcover: 'Land-cover code at the crater centre',
  measurementConfidence: 'Feature confidence supplied by the source',
  observationPeriod: 'When the data was observed',
  observation_period: 'When the data was observed',
  unit: 'Units',
  source: 'Original source',
  attempted_route: 'What has been checked',
  required: 'What you need',
  expected_format: 'File type to obtain',
  destination: 'Where to save the file',
  command: 'Command to check the file',
  unlocks: 'What happens after this check',
  validation_limitations: 'What this check cannot do',
  meaning: 'How to read this result',
  displaySimplificationM: 'Map display detail (metres)',
  original_index: 'Original row number',
  original_x: 'Original east coordinate (metres)',
  original_y: 'Original north coordinate (metres)',
  source_row: 'Original row number',
  source_crs: 'Original map coordinate system',
};

export function friendlyFieldLabel(key: string): string {
  if (fieldLabels[key]) return fieldLabels[key];
  const words = key.replace(/([a-z0-9])([A-Z])/g, '$1 $2').replaceAll('_', ' ');
  return words ? words[0].toUpperCase() + words.slice(1) : key;
}

export function friendlyFieldValue(key: string, value: unknown): unknown {
  if (key === 'administrativeEra') {
    return value === 'pre2025' ? 'Before 1 July 2025' : value === 'post2025' ? 'From 1 July 2025' : value;
  }
  if (key === 'loai' && typeof value === 'string') {
    return ({'Xã': 'Commune (xã)', 'Phường': 'Ward (phường)', 'Đặc khu': 'Special zone (đặc khu)', 'Huyện': 'District (huyện)', 'Thị xã': 'Town (thị xã)', 'Thành phố': 'City (thành phố)'} as Record<string, string>)[value] || value;
  }
  if (key === 'DATE_' && typeof value === 'number' && Number.isFinite(value)) {
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? value : date.toISOString().slice(0, 10);
  }
  return value;
}

export function friendlyDataNature(value?: string | null): string {
  return {
    observed: 'Recorded from observations',
    classified: 'Grouped into land-cover types',
    predicted: 'Predicted by a computer model',
    modelled: 'Estimated using a model',
    modeled: 'Estimated using a model',
    derived: 'Calculated from other data',
    document: 'Reference document',
    boundary: 'Administrative boundary record',
    unknown: 'Not checked yet',
  }[value || 'unknown'] || value || 'Not checked yet';
}

export function friendlyCoverage(value?: string | null): string {
  return {
    full: 'Full coverage reported',
    partial: 'Covers part of the area',
    unknown: 'Coverage not checked yet',
    outside_coverage: 'No data at this location',
    outside_display_boundary: 'Outside the boundary shown on this map',
    nodata: 'This pixel has no recorded value',
    valid: 'Data available',
    unknown_class: 'The pixel value is not a documented class',
  }[value || 'unknown'] || value || 'Coverage not checked yet';
}

export function friendlyAcquisition(value?: string | null): string {
  return {
    not_attempted: 'Not downloaded yet',
    discovering: 'Finding the data',
    downloading: 'Downloading',
    processing: 'Preparing the map layer',
    ready: 'Ready to use',
    blocked: 'Setup needed',
    failed: 'Could not download or prepare',
  }[value || 'not_attempted'] || value || 'Not downloaded yet';
}

export function friendlySourceStatus(source: {
  acquisition?: string;
  canRender?: boolean;
  capabilities?: { canRender?: boolean };
}): string {
  if (source.capabilities?.canRender || source.canRender) return 'Map layer ready';
  if (source.acquisition === 'ready') return 'Source information checked';
  return friendlyAcquisition(source.acquisition);
}

const exactText: Record<string, string> = {
  'Predicted historical crater centroids detected from KH-9 imagery acquired 20 March 1973 in the Quảng Trị study area.':
    'Crater centres identified by a computer model in satellite images of Quảng Trị taken on 20 March 1973.',
  'ESA WorldCover 2021 v200 categorical land-cover baseline, acquired as analytical pixels from the official S3 tile index.':
    'A 2021 map showing land-cover types, such as trees, crops, buildings and water. The original ESA WorldCover data is used for calculations.',
  'Catalogue source awaiting asset-level validation.':
    'This source is on the research list. Its data still needs to be obtained and checked before it can appear on the map.',
  'Catalogue entry retained for research and source discovery.':
    'A source kept for further reading or future data collection.',
  '1 m input imagery; positional and detection uncertainty not per-feature quantified':
    'Based on 1 m satellite images. The source does not give an accuracy or confidence score for each crater.',
  '10 m nominal':
    'About 10 m per pixel',
  'Historical detections are not current UXO locations, clearance records or safety assessments.':
    'These are historical crater detections. They do not show where unexploded ordnance remains, where clearance has happened, or whether land is safe.',
  'No per-feature confidence field exists in the source.':
    'The source does not provide a confidence score for each crater.',
  'Centroids and polygons represent the same detections and must not be added together.':
    'Crater centre points and crater outlines are two ways to show the same detections. Counting both would count each crater twice.',
  'Source has no IDs; stable IDs preserve original zero-based centroid row order.':
    'The source has no record IDs. This app uses the original row numbers, starting at zero, to keep track of each detection.',
  'Single-year classified baseline supports co-location, not a postwar change trajectory.':
    'This map shows land cover in one year. It can show what is at the same locations, but cannot tell us how the land changed after the war.',
  '2020 and 2021 algorithm versions differ; this application does not infer change between them.':
    'The 2020 and 2021 maps were made differently. This app does not use them to measure change between those years.',
  'Nominal 10 m pixels do not verify individual crater ponds or current building safety.':
    'The 10 m pixels are too broad to confirm an individual crater pond or tell us whether a building is safe.',
  'Raster crop bounds are not an administrative or imagery-validity boundary.':
    'The edge of the downloaded map crop is not a province border or proof that historical images cover that area.',
  'The displayed imagery footprint is the published source footprint, not downloaded historical pixels.':
    'The outline shows the area covered by the published historical images. The historical images themselves are not loaded.',
  'Imagery display requires a separate tiled preparation route and license verification before serving.':
    'To display these images, their licence must be checked and the files must be prepared for the map.',
  'Source-access confidence is editorial metadata, not measurement uncertainty.':
    'The source assessment describes how well access is documented. It does not measure the accuracy of the data.',
  'Historical crater predictions are not current UXO locations, bomb counts remaining, or safety assessments.':
    'Historical crater detections do not tell us where unexploded ordnance remains, how many bombs remain, or whether land is safe.',
  'Spatial association does not establish causation, clearance effects, or ecological restoration.':
    'Finding things in the same area does not prove that one caused the other, that clearance changed the land, or that nature has recovered.',
  'A later land-cover snapshot supports co-location, not a time-series trajectory.':
    'A later land-cover map shows what is at the same locations. It does not show the changes that happened over time.',
  'A user-selected area is not verified imagery coverage. Detection completeness and alignment uncertainty remain.':
    'Drawing an area does not prove that the historical images cover it. Some craters may have been missed, and the maps may not line up exactly.',
  'Overlap shares use valid sampled centroids as denominator, not the percentage of all land damaged. Class counts exclude missing and out-of-coverage pixels.':
    'Percentages are shares of crater centres with a usable land-cover value, not shares of damaged land. Missing values and locations outside the map are left out.',
  'Deduplicated canonical WGS84 crater centroids selected by polygon coverage. Nearest native categorical raster pixel sampled at each centroid. Raster class composition uses pixel-center AOI inclusion and ellipsoidal cell areas. 1 km count cells in UTM zone 48N; no density surface.':
    'We count each crater centre once inside your chosen area, then read the original land-cover pixel at that location. Land-cover areas are calculated from pixels whose centres fall inside the area, using their area on Earth. Crater counts are also grouped into 1 km cells. These cells show observed counts, not danger levels.',
  'Nearest/native categorical labels; no interpolation':
    'Use the original land-cover class at each point; do not blend class values',
  'Verified provider MD5 and ZIP paths':
    'Checked the download against the publisher’s MD5 checksum and checked the ZIP file paths.',
  'Selected predictions/quang_tri/crater_centroids.geojson only':
    'Used only predictions/quang_tri/crater_centroids.geojson from the archive.',
  'Validated EPSG:32648 coordinates and class labels 1–5':
    'Checked the original map coordinates (EPSG:32648) and crater class codes 1–5.',
  'Assigned stable original row-index IDs':
    'Used each original row number as its permanent record ID.',
  'Transformed centroids EPSG:32648 to EPSG:4326; preserved original coordinates in NPZ':
    'Converted crater centres from EPSG:32648 to map longitude and latitude (EPSG:4326), keeping the original coordinates in a separate data file.',
  'Preserved full-resolution canonical data separately from map display':
    'Kept the full analysis data separate from the lighter files shown on the map.',
  'Read official access terms; CC BY 4.0':
    'Checked the official access terms and CC BY 4.0 licence.',
  'Discovered intersecting N15E105 tile from official v200/2021/map S3 index':
    'Found the N15E105 map tile in the official v200/2021/map download list.',
  'Validated GeoTIFF CRS, band, dtype, nodata and class values':
    'Checked the GeoTIFF file’s coordinate system, data band, value format, missing-value code and land-cover classes.',
  'Cropped analytical pixels without resampling to crater data bounds plus 0.01°':
    'Cut the original land-cover pixels to the crater area plus a 0.01° margin, without changing their values.',
  'Generated separately colorized PNG with nearest-neighbor display resampling':
    'Made a separate colour image for the map, using the nearest source pixels so class colours are not blended.',
  'Metadata verified 2026-11-05; imagery pixels not downloaded, license not yet validated for serving.':
    'Source information was checked on 2026-11-05. The image files have not been downloaded, and their licence still needs to be checked before display.',
  'Not attempted in this implementation. Catalogue access labels are earlier editorial metadata, not a fresh endpoint test.':
    'This source has not been downloaded or tested yet. Its access label comes from the original research list.',
  'No acquisition attempt':
    'Not downloaded or tested yet',
  'DOI resolved and file listing inspected; pixel download not attempted':
    'Opened the publisher’s record and checked the file list. The image files have not been downloaded.',
  'A provider original with verified license, dates, CRS and coverage. No credentials are assumed.':
    'An original file from the publisher, with its licence, observation dates, map coordinates and coverage checked. No account details are assumed to be available.',
  'A provider account or an authorized original file supplied by the user. Login has not been tested.':
    'You may need an account with the publisher, or an original file you have permission to use. Account access has not been tested.',
  'A licensed raw spatial export supplied by the custodian. No request has been sent.':
    'An original map data file supplied by the organisation that holds it, with permission to use it. No request has been sent.',
  'File structure/CRS/fields/checksum validation only. Rendering and analysis remain disabled until license, dates, coverage and a source-specific preparation adapter are verified.':
    'This command checks the file and records its checksum. It does not add a map layer yet. The licence, dates and coverage still need to be checked, and the app needs a preparation step for this dataset.',
  'Validator supports GeoTIFF, GeoJSON, ZIP directory inspection, CSV and PDF. Convert other formats with a documented provider/tool workflow; ZIP inspection does not imply member datasets are validated.':
    'The checker can inspect GeoTIFF, GeoJSON, CSV, PDF and the file list inside a ZIP. Other formats need a documented conversion step. Checking a ZIP’s file list does not check the data inside each file.',
};

export function simplifyResearchText(input: string): string {
  return exactText[input] ?? input;
}

/** Keep the metric's value, ID and source references untouched. */
export function friendlyMetricLabel(metric: { id?: string; label?: string }): string {
  if (metric.id === 'crater-count') return 'Historical crater detections in this area';
  if (metric.id === 'crater-density') return 'Historical crater detections per km² of image coverage';
  const label = metric.label || metric.id || 'Result';
  const overlap = label.match(/^Historical crater centroids in (.+)$/);
  if (overlap) return `Historical crater centres in ${overlap[1]}`;
  return label.replace(/ in selected area$/, ' in this area');
}
