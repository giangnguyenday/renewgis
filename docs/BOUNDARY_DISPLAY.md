# Pre-2025 Quảng Trị boundary for map display

The map uses a **2020-vintage, pre-merger Quảng Trị province reference**. Land-cover colours stop at the same provincial outline shown by the dashed map line. The former coarse 2008 outline and the historical-imagery coverage outline are not drawn as competing default edges.

## Source and meaning

The original district data records **Government of Viet Nam** and **OCHA ROAP** as its sources, represents the year **2020**, and is distributed in geoBoundaries' original source archive. Its accompanying `meta.txt` identifies the source as the [OCHA/HDX Viet Nam administrative-boundary dataset](https://data.humdata.org/dataset/viet-nam-administrative-boundaries-polygon-polyline) and records **CC BY 3.0 IGO**. The archive also retains a screenshot of the source's historical metadata, including the Government of Viet Nam source and October 2020 update. The original archive and download receipt are preserved at `data/raw/geoboundaries/pre2025-2020/VNM_ADM2.zip`.

This is a more detailed, better-supported pre-2025 reference than the generalized 2008 geoBoundaries/Wikipedia outline. More vertices do not by themselves prove positional accuracy. The app does not claim independently surveyed accuracy, a 2024 geometry vintage, or a current post-merger administrative boundary.

The province outline is **derived by dissolving ten original district-level polygons**. The original shapefile has district names and levels, but no province-parent or official-code fields. The selection therefore uses an independently verified list of old Quảng Trị units, exact source names and regional coordinate checks; official codes are documented as a separate membership join, not invented original attributes.

| Original source name | Verified pre-2025 unit | Official district code |
| --- | --- | --- |
| Dong Ha | Thành phố Đông Hà | 461 |
| Quang Tri | Thị xã Quảng Trị | 462 |
| Vinh Linh | Huyện Vĩnh Linh | 464 |
| Huong Hoa | Huyện Hướng Hóa | 465 |
| Gio Linh | Huyện Gio Linh | 466 |
| Da Krong | Huyện Đakrông | 467 |
| Cam Lo | Huyện Cam Lộ | 468 |
| Trieu Phong | Huyện Triệu Phong | 469 |
| Hai Lang | Huyện Hải Lăng | 470 |
| Con Co | Huyện Cồn Cỏ | 471 |

The [official Quảng Trị 2024 Statistical Yearbook](https://thongkequangtri.nso.gov.vn/storage/manager/niengiam_tk/THZ2Zmp-a36aa85d-74f9-4ce0-a7ee-0229422e90ff.pdf), printed/PDF page 29, lists these ten units as of 31 December 2024. Its page 31 land-area table includes Cồn Cỏ separately. This confirms membership through the pre-merger period; it does not change the map geometry's source vintage to 2024.

Province code **45** and the district codes are independently confirmed in the [official NSO/GSO 2022 report](https://www.nso.gov.vn/wp-content/uploads/2023/05/Bao-cao-PTDB-nam-2022.pdf), PDF page 732, printed page 726 (a table of district income for 2019). A [November 2024 Government report](https://baochinhphu.vn/tinh-quang-tri-sap-xep-don-vi-hanh-chinh-cap-xa-thuoc-3-huyen-10224112515185374.htm) also confirms the old province's ten district-level units: eight districts, one town and one city.

The exact selected original rows, downloaded archive checksum, original source metadata and dissolve operation are recorded in `data/manifests/quang-tri-pre2025-boundary.json`. The Cồn Cỏ island polygon is retained. Internal district borders are dissolved without drawing guessed outer segments or extending the province to a bounding rectangle.

## Province display versus research coverage

The provincial outline controls the default map display. The separate published KH-9 historical-imagery footprint still defines the verified whole-study scope and the historical-coverage denominator. That footprint remains in `data/processed/coverage.geojson`; it is never replaced with the province outline in analysis.

The canonical WorldCover crop and crater data remain separate from the display image. Showing land cover over the province does not make every displayed pixel part of the original crater–land-cover comparison. The chosen analysis scope and valid input coverage still determine each measurement.

## How the image is prepared

The source is the original ESA WorldCover 2021 v200 analytical tile `N15E105`. The map image uses a Web Mercator texture (EPSG:3857), matching MapLibre's image placement. Land-cover classes use nearest-neighbour resampling, never blended label values.

A display pixel is painted only when its centre lies inside the selected province polygon and its original WorldCover value is a documented nonzero class. Every exterior pixel is transparent; true missing source values are transparent too. These display alpha values do not become analytical zero measurements.

The image has a distinct URL, `data/derived/worldcover-quang-tri-pre2025.png`, to avoid reusing the old province or study-clipped image from browser cache. Its geometry, projection, grid, mask rule, source/input/output hashes and parameters are recorded in `data/manifests/pre2025-province-display-clip.json`.

Point inspection reads the verified original WorldCover tile inside the displayed provincial outline, including areas outside the smaller analytical crop. Outside the displayed province it returns `value: null` and `status: outside_display_boundary`. The analytical raster path remains the original research crop.

## Independent verification

Run after the source and display are prepared:

```sh
.venv/bin/python tests/verify_boundary_display.py
```

This check does not import the preparation implementation. It independently:

- Reads the ten original district shapes and their original CRS from the acquired ZIP, then dissolves them and compares the result to the active outline.
- Checks the selected source rows and official-code join against the independently verified unit list.
- Confirms Cồn Cỏ is retained geometrically and has real visible WorldCover pixels.
- Reconstructs the image grid from its map corner coordinates and verifies every exterior alpha pixel.
- Compares 2,500 displayed colours with native pixels sampled directly from the original WorldCover tile.
- Checks point inspection inside the province beyond the analytical crop, and the distinct null/outside-boundary result outside it.
- Compares the four canonical analytical input hashes to the captured pre-display-change baseline.

The machine-readable outcome is `data/manifests/boundary-display-independent-check.json`. Previous province/study-display checks are retained separately where present. The reported display dimensions and pixel counts describe the actual artifact, not a positional-accuracy score or a current UXO assessment.

The acquired artifact passed this independent check on 5 November 2026:

- The active outline exactly equals the union of all ten original 2020 district geometries, including Cồn Cỏ; the union has two polygon parts and no interior holes.
- The 1,937 × 2,000 pixel image contains 2,001,320 painted province pixels, including 943 on Cồn Cỏ. All 1,872,680 exterior pixels are transparent, with no missing interior pixels.
- All 2,500 sampled colours match their native WorldCover class. Point inspection succeeds inside the province beyond the analytical crop, and returns the distinct outside-boundary result beyond the province.
- The canonical WorldCover crop, published study footprint and both crater datasets retain their captured SHA-256 hashes.
