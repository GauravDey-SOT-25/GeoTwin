# Dataset, Model, and Geospatial Attribution & Licensing

This platform integrates open geospatial datasets, aerial imagery providers, and pre-trained machine learning models. All downstream outputs, fine-tuned checkpoints, and exported reports preserve the following attributions and licenses:

## 1. Computer Vision Model: `hotosm/dinov3s-buildings`
- **Source:** https://huggingface.co/hotosm/dinov3s-buildings
- **Authors:** Humanitarian OpenStreetMap Team (HOT) / kshitijrajsharma (fAIr project)
- **License:** Creative Commons Attribution 4.0 International (**CC-BY-4.0**)
- **Backbone Notice:** Frozen DINOv3 ViT-S/16 backbone weights are subject to the separate DINOv3 license from their original release.

## 2. Training Dataset: `hotosm/vhr-building-segmentation`
- **Source:** https://huggingface.co/datasets/hotosm/vhr-building-segmentation
- **Authors:** Humanitarian OpenStreetMap Team (HOT) Tasking Manager volunteers & OpenAerialMap (OAM) contributors
- **License:** **CC-BY-4.0** (imagery & metadata) and **ODbL** (OpenStreetMap building footprint labels)

## 3. Geographic Context & Documented Building Features
- **Source:** OpenStreetMap contributors (via Overpass API & Nominatim)
- **License:** Open Database License (**ODbL 1.0**) — © OpenStreetMap contributors

## 4. Satellite & Terrain Imagery
- **Esri World Imagery:** Esri, Maxar, Earthstar Geographics, and the GIS User Community (for visualization and authorized non-commercial/research tile analysis).
- **Terrain Elevation:** Mapzen / AWS Open Data Elevation Tiles (Terrarium format, public domain / CC0 / USGS SRTM / GMTED).

## 5. Inference & Reasoning LLM
- **Model:** Configurable Hugging Face model (default `Qwen/Qwen2.5-1.5B-Instruct`, Apache-2.0) used strictly as a reasoning and report-structuring layer over verified CV and geospatial outputs.
