# Set up AI and add research layers

The research map includes seven prepared datasets across historical bombing and crater records, land cover, water and moist forest history, plus its administrative boundary layer. You can use the published map without AI.

This guide covers the full local Python service. GitHub Pages uses a prepared public snapshot: AI and new custom-area calculations need a backend. See [Pages setup and feature limits](GITHUB_PAGES.md) if you are using the public site.

## Before you start

Open Terminal and go to your cloned project folder:

```sh
cd renewgis
```

The commands below assume the JavaScript packages, Python environment and canonical local research data have been prepared. For a new computer, follow [Install](../README.md#install) and [Run the full local service](../README.md#run-the-full-local-service) in the README first.

## Set up AI

### 1. Create an OpenAI API key

Open [OpenAI API keys](https://platform.openai.com/api-keys), sign in, select the project you want this app to use, and create a key. Save it privately. You will enter it only in your local server settings file. This is the setup flow in the [official OpenAI quickstart](https://developers.openai.com/api/docs/quickstart).

### 2. Open the app's settings file

Run these commands from the project folder:

```sh
if [ ! -f .env ]; then cp .env.example .env; fi
open -e .env
```

This opens `.env` in TextEdit. It creates the file only if one does not exist, so it preserves any settings you have already saved. Keep the file as plain text.

### 3. Enter the key and model

Fill in both lines and save the file:

```dotenv
OPENAI_API_KEY=your_actual_api_key
OPENAI_MODEL=your_model_id
```

Replace `your_actual_api_key` with the key you created, and `your_model_id` with a model available to your OpenAI project that supports the Responses API and Structured Outputs. Check the model’s capabilities and availability in the [model catalogue](https://developers.openai.com/api/docs/models).

Keep the key in the server settings. Do not put it in a `VITE_` variable or browser code. The project already excludes `.env` from Git.

### 4. Restart the app

If you started the app in Terminal, press **Control+C** in that terminal. Then start it again:

```sh
npm start
```

Open [http://127.0.0.1:5173/](http://127.0.0.1:5173/). If Terminal says the port is already in use, stop the existing instance before starting another.

For the built app at port 8000, restart its server with this command instead:

```sh
.venv/bin/python -m uvicorn server.main:app --host 127.0.0.1 --port 8000
```

### 5. Check the settings

Open [the local status page](http://127.0.0.1:8000/api/health). It should show `"aiConfigured": true`. This only confirms that the app found both settings; it does not test the key or model with OpenAI.

### 6. Generate the first insight

1. Choose **Pre-2025** or **Post-2025**, then select a district or commune on the map.
2. Open **Analysis** and choose the research layers to compare with the whole province.
3. Click **Run area analysis** and wait for the result.
4. Open **Insights**, enter a question, and click **Generate insights**.

For a viewport or drawn area, choose the compatible crater/WorldCover inputs in the existing custom-area analysis instead.

For example: “What can this comparison tell us about historical craters and later land cover?”

This last button sends the research question, calculated results and source notes to OpenAI. The app sends no map screenshot, full geometry or precise case locations as interpretation input. The server uses the key to authenticate the API request; it is not included in the research text. Loading maps and running the normal calculations do not trigger AI requests. Review your project's API usage and spending settings before generating insights.

If you change the area or chosen layers, run the calculation again before asking for a new interpretation.

### If it does not work

| Message or problem | What to check |
| --- | --- |
| AI is not set up | Both lines in `.env` need values. Save the file, restart the server and reload the page. |
| The key or account is rejected | Check that the key belongs to the intended OpenAI project and has not been revoked. |
| The model is unavailable | Check the exact model ID and whether your project can use it. |
| Usage or rate limit reached | Check the project's available usage and limits, then retry later. |
| The answer could not be checked | The app rejected an answer it could not link to the results. It keeps the calculated result; you can try a more focused question. |

If you previously exported either setting in Terminal, those environment values take priority over `.env`. Remove or update the old Terminal setting, then restart. Never paste the key into an error report.

## Add another research layer

An entry in **Sources** can be a source lead or reference document rather than a downloaded map. The seven current research datasets already have dedicated preparation adapters. There is no automatic importer for every other catalogue entry. The steps below check an additional product or release and prepare it for development; a structure check alone does not turn it into an active layer.

Water frequency and water change for 1984–2024, and moist forest history for 1990–2025, are already prepared. Their current rebuild commands are in [Research layers](RESEARCH_LAYERS.md).

### 1. Choose a source

In the app, open **Sources** and select the layer you want to add. Read its access notes and open its publisher link. **More layers / Setup needed** in the left panel also leads to these notes.

Start with one additional product or release and one observation period. Check whether the prepared water-frequency and water-change layers already answer the question before importing another water product.

### 2. Download the original data

Use the publisher's download page. Choose a data file covering Quảng Trị, and keep its original filename. Save the product name, observation dates, release/version, license and download link with it. A viewer screenshot cannot replace the original data for calculations.

For a concrete water-layer example, open [JRC Global Surface Water data access](https://global-surface-water.appspot.com/download). Its **Data Download** section explains how to select the regional tile on the map and download an analytical `.tif` file. Find the tile containing Quảng Trị, near 107° E and 17° N, then choose a product such as **Occurrence**. Read that release's guide and notes before using it. The page distinguishes the full-period summary products from the separate history products, which may require combining releases.

The existing water layers are already prepared. Following this manual-file example does not replace them or enable an additional product automatically.

### 3. Put the file in its source folder

For the JRC water example, create the folder:

```sh
mkdir -p data/raw/manual/jrc-global-surface-water
open data/raw/manual/jrc-global-surface-water
```

Finder will open that folder. Copy the downloaded `.tif` file into it. For another source, use the folder shown in that source's setup notes.

### 4. Check the file

Run the command below, replacing `YOUR_DOWNLOADED_FILENAME.tif` with the actual filename:

```sh
.venv/bin/python scripts/validate_source.py jrc-global-surface-water \
  "data/raw/manual/jrc-global-surface-water/YOUR_DOWNLOADED_FILENAME.tif"
```

The command checks the file's structure and records its size, coordinate system, pixel information and checksum. Its report is saved at:

```text
data/manifests/manual-validation-jrc-global-surface-water.json
```

“Structure validated” means the file can be read. It does not mean its dates, coverage, license or measurements are ready for the app.

### 5. Connect the product to the app

This step needs a source-specific importer implemented in the project. Give the developer or Codex the downloaded file's path, its validation report and its publisher metadata. Ask them to:

1. Check the license, dates, coverage, units and missing-value codes.
2. Keep the original, then prepare separate map-display and calculation files.
3. Add the layer's legend, attribution and source record.
4. Enable only the calculations supported by this product and test them against the original data.

For JRC water data, this must preserve the distinction between water occurrence, seasonal water and missing observations. Co-location with a historical crater does not confirm an individual crater pond.

The layer will remain unavailable until this work is finished. A public download or successful file check alone does not enable its switch.

### 6. Use the new layer after it is ready

Reload the app. Turn on the layer, check its date and legend, and inspect a location. In **Analysis**, choose it only if the app lists it as available for calculations. Run a comparison for your chosen area and check the result's coverage and missing-data notes.

## Restore the crater and WorldCover pair

If the original crater and WorldCover files are already present but their prepared files need rebuilding:

```sh
.venv/bin/python scripts/acquire.py --prepare-only
```

If the originals are missing, this command attempts their supported download and preparation flow:

```sh
.venv/bin/python scripts/acquire.py
```

These commands restore that initial pair. They do not restore all eight map layers or download every source in the catalogue. Use the dataset-specific [research-layer](RESEARCH_LAYERS.md) and [boundary](BOUNDARY_SOURCES.md) guides for the additional prepared sources.
