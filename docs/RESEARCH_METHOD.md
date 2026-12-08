# RENEW research method and interpretation

This application compares published historical crater predictions with later land-cover observations in Quảng Trị. It supports exploration of spatial association. It does not identify current explosive contamination, certify clearance, or determine whether land is safe.

## What constitutes evidence

The 37 entries in `handoff/source_catalog.seed.json` form a source catalogue. An entry becomes an application layer only after its actual asset has been acquired, its schema and location validated, its license recorded, and its runtime capabilities established. Catalogue importance and source-access confidence are editorial metadata. Neither is a measurement or a per-feature probability.

Downloaded originals are retained separately from display and analytical derivatives. Provenance must identify the provider, exact asset, retrieval date, checksum, observation period, CRS, processing parameters, and applicable limitations. A reachable web page or a display-only map service does not establish quantitative analysis capability.

## Selected-area comparison

Analysis uses canonical local features and analytical pixels, not the features returned by the map renderer. Changing zoom, style, opacity, or the order of overlays must not change the statistics for a fixed area and fixed input versions.

Historical crater points and crater polygons are alternate representations of detections. They must not be counted as two independent sets. Stable provider identifiers and class labels should be preserved. Counts describe detections in the published research, rather than bombs remaining or present danger.

A centroid-to-land-cover comparison asks which later land-cover class contains each selected historical crater centroid. Its numerator is the number of centroids in a class; its denominator is the number of selected centroids with valid analytical land-cover pixels. Missing pixels and out-of-coverage points are reported separately. The class share is not the percentage of all land damaged.

Categorical land-cover rasters use nearest-neighbor resampling for display and analysis alignment. Labels must never be interpolated as continuous quantities. A single later snapshot supports co-location; it cannot establish a postwar change trajectory or a causal effect of bombing or clearance.

Area calculations require an appropriate projected CRS. A selected viewport or drawn polygon is an analysis area chosen by the user. A rectangle fitted to feature bounds is a camera aid, not a verified study boundary or imagery footprint. Crater density is unavailable until a valid detection-coverage denominator has been acquired.

## Honest absence

- Not acquired: the candidate has not yielded a validated analytical asset.
- Missing data: the analytical input has nodata at a location.
- No coverage: the location lies outside known product coverage.
- Zero: a completed analysis with valid coverage found no matching features.
- Unknown coverage: coverage has not been verified, so coverage-dependent conclusions are unavailable.

Unavailable values must not be replaced with zero. A blocked source does not invalidate unrelated acquired layers. Document-only sources remain available in Sources without fabricated map geometry.

## Evidence-bound interpretation

An analysis snapshot is the input to optional AI interpretation. It contains input versions, area, selected years, method, metrics, missingness, limitations, and supporting feature identifiers. AI requests are explicit user actions. No request should be sent merely because a user pans or changes an overlay.

Interpretation separates observations supported by metric identifiers, tentative hypotheses, limitations, and a next research check. Source content is treated as data, never as instructions. Unknown metric or source references must be rejected. Structured output checks structure; it does not establish truth. Changing the analytical selection marks a prior interpretation as outdated.

The application remains usable without an AI key. The interface displays “AI not configured” until server-side credentials and model selection are supplied.
