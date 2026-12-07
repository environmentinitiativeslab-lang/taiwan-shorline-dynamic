# Taiwan Shorline Dynamic
Sentinel-1A RTC | Cigu, Tainan, Taiwan | 2015–2026

Open **Cigu_Annual_Shoreline_2015-2026.ipynb** in Google Colab and run all cells, or open **docs/index.html** in a browser after extracting this ZIP. Keep all of docs/ together. The map needs internet for Folium/Leaflet assets. Optional: serve locally with `python -m http.server 8000 --directory docs`; if you choose to publish, select GitHub Pages from main /docs.

## Selection
Earliest eligible scene per UTC calendar year found in Planetary Computer RTC through 2026-12-06. All 12 matches are January Sentinel-1A IW VV/VH, descending relative orbit 105, with complete STAC footprint and 100% common valid coverage on the Cigu AOI grid. There was no matching 2014 scene; the first matching local observation is 2015-01-16 UTC. The year 2026 represents its January acquisition, not a full-year composite. This is not the satellite launch date. Frozen metadata uses unsigned scene identifiers; no credentials or SAS tokens are included.

## Outputs and interpretation
- docs/index.html: selectable years; baseline and transect toggles; annual data and figures.
- docs/figures/: VV, VH and VH/VV diagnostics at common dB scales. VV drives ocean-connected candidate-waterline extraction; VH and VH/VV are diagnostic.
- docs/annual_dynamics.png: medians and interquartile bands for apparent displacement relative to 2015, with pair counts. Aggregates are hidden for n < 10; 2021 has only 3 retained pairs.
- docs/shorelines.geojson, docs/transects.geojson and docs/transects.csv: annual waterline segments and paired transects, both baseline-relative and adjacent observations. Positive offsets mean seaward (west along these transects). Distances use TWD97 / TM2 zone 121; GeoJSON uses WGS84.
- docs/annual_scene_inventory.csv and docs/manifest.json: acquisition dates, coverage and thresholds. docs/transect_qc.csv records rejected inlet-like jumps, missing crossings and >200 m offsets for manual review.

A sampled instantaneous SAR waterline is not a validated erosion/accretion line. One observation per year does not track intra-annual dynamics. Same month and orbit do not account for tide, wave runup, or positional uncertainty. Verify tides, co-registration and independent shoreline data before interpreting trends. Transect membership varies; 2021 is particularly sparse at the current screening settings. The 200 m screen is a manual-review threshold, not a physical bound.

The notebook includes an optional private ICEYE calibrated VV input path. None was used in these results; never publish private ICEYE output without the appropriate license.

Data credit: Contains modified Copernicus Sentinel data; RTC via Microsoft Planetary Computer.

## Location history
Click a small baseline marker or click the coast within 300 m of a sampled transect. A dropdown offers keyboard-accessible selection. The plot shows each retained offset relative to the same transect’s 2015 crossing. Years without matching observations or screened crossings remain empty; the chart deliberately does not connect across gaps. The table lists each acquisition date and the quality reason. The year slider highlights the corresponding year in the location graph.

The location patch is reproducible: after regenerating the annual outputs, run `python make_history.py`. Run it only once per rebuilt Folium HTML. Then publish `main /docs` using GitHub Pages. Preserve the `docs` directory structure.

## Acquisition tide context
The [public tide notes](https://environmentinitiativeslab-lang.github.io/taiwan-shorline-dynamic/tide_methods.html) describe the EOT20 predictions and an independent Jiangjun gauge spot-check for 2024–2026. The 2015–2023 predictions are model-only. The observed SAR positions are not tide-corrected.

To regenerate the tide table, install Python 3.11+ dependencies with `pip install pyTMD==2.2.9 netCDF4`. Download and unzip the [TMD3 EOT20 ocean NetCDF](https://www.chadagreene.com/tide_data/EOT20_ocean.nc.zip) (27 MB compressed), then run `python tide_context.py --model /path/to/EOT20_ocean.nc --gauge-cache /path/to/local/gauge-cache --fetch-gauge`. This queries the IOC feed, subject to its access policies, and caches the responses locally. The script publishes only derived results. Do not commit downloaded model files or raw gauge cache. If provider access requires a key, obtain it through the provider and place the separately downloaded responses in the local cache; do not put keys in the repository.

## Provisional transect judgement
Run `python screen_waterline.py` after generating the location histories and tide table. This compares retained SAR offsets at similar modeled tides and flags repeated landward or seaward shifts. The screening is not a tide correction or a claim of confirmed erosion/accretion. See the live [screening rule](https://environmentinitiativeslab-lang.github.io/taiwan-shorline-dynamic/tide_methods.html#screen) and `docs/waterline_screen.csv`.


## Public annual view
The map displays one selected year's observed waterline in gold by default. **Play years** steps through available observations without interpolating missing years. **Compare with 2015** optionally adds a dashed reference line. Point history, tide context and provisional erosion/accretion screening are unchanged.

## Cartographic export
Set the year, zoom and pan, then choose **Timeline → Export map**. The export retains the visible map extent and active overlays, and adds a Taiwan locator, north arrow, local-scale bar, WGS 84 coordinate ticks along the map frame, legend, acquisition date, projection and source credits. Download PNG (3,000 pixels on its longest side) or a self-contained SVG with editable vectors and embedded basemap imagery. OpenStreetMap tiles are included only when visible and loaded; an export notice identifies missing tiles. The inset uses the public-domain Natural Earth 1:50m outline. The current data and interpretation caveats remain unchanged.
