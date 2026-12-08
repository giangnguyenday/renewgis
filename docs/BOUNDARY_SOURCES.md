# Administrative boundary eras

The map uses separate GIS.vn public map datasets for each administrative era.

| Selection | National dataset | Quảng Trị code | Subdivisions shown |
| --- | --- | --- | --- |
| Pre-2025 | 63 provinces, before 1 July 2025 | 45 | 10 district-level units |
| Post-2025 | 34 provinces, from 1 July 2025 | 44 | 69 communes, 8 wards and Cồn Cỏ special zone |

Sources: [63-province map](https://gis.vn/ban-do-hanh-chinh-viet-nam-truoc-01-07) and [34-province map](https://gis.vn/ban-do-hanh-chinh-viet-nam). Original public display GeoJSON files and HTTP receipts are retained in `data/raw/gis-vn/`. Their filenames mark a 70% reduction in geometry detail. These are the provider's simplified map shapes, with no quantified positional accuracy or explicit reuse license stated in the files.

Province coordinates come directly from the matching national source. They are not derived by combining old districts. Original subdivision coordinates and attributes are retained for inspection. Labels lie inside both the selected province and their unit. Internal display lines exclude the subdivision union's exterior and the selected province boundary, leaving one dashed province outline. The provider simplifies province and subdivision geometry separately, so their union is not assumed to equal the province polygon.

`data/manifests/gis-vn-boundaries.json` records source URLs, download hashes, counts, selected codes and derived assets. Earlier 2020 OCHA references remain archived and do not supply the active outlines.

## Rebuild and verify

Run from the project directory with its Python GIS dependencies installed:

```sh
python scripts/prepare_gis_vn_boundaries.py
python scripts/reclip_current_boundaries.py --refresh-native
python scripts/acquire_historical_landuse.py --prepare-only
python scripts/prepare_shared_landcover_display.py
python scripts/acquire_surface_water.py --prepare-only
python scripts/acquire_tmf.py --prepare-only --use-verified-mirror
python scripts/register_research_layers.py
python tests/verify_boundary_display.py
python -m pytest -q --disable-warnings server/tests
```

The first command uses the archived, hash-checked public source files. `--refresh-native` reads original ESA WorldCover 2021 pixels from the official COG tiles if the selected province has changed, without invoking the old district-union boundary preparation. An ordinary reclip without that option uses existing local rasters and fails if their rectangles omit any part of the new outline. Separate manifests retain native acquisition and display provenance.

JRC water frequency, water change and tropical moist forest history use separate native rasters for both province profiles. Their preparation manifests retain acquisition receipts, source class definitions, native values, display hashes and boundary fingerprints. The preparation-only commands above require their verified local source archives; see `RESEARCH_LAYERS.md` for acquisition details.

Both WorldCover and historical land-use images use the selected era's province mask, with transparent pixels outside it. WorldCover still describes 2021 and historical land-use dates remain the original map-sheet dates. The pre-2025 WorldCover analytical raster retains its original study crop; viewing and pixel inspection use the full original tile. Historical crater coverage remains the published study coverage and is marked as limited in the expanded province.

The old `prepare_pre2025_boundary.py` and `prepare_territories.py` boundary entry points reproduce the archived 2020 references. Use the commands above for the active GIS.vn era datasets.
