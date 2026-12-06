from datetime import datetime, timezone
import html
from typing import Any


def render_markdown_report(run_data: dict[str, Any]) -> str:
    aoi = run_data.get("aoi", {})
    metrics = run_data.get("summary_metrics", {})
    safety = run_data.get("safety_assessment", {})
    llm = run_data.get("llm_report", {})
    twin = run_data.get("reconstruction_3d", {})
    buildings = twin.get("buildings", [])

    lines = [
        f"# GeoTwin 3D Building Assessment Report — {aoi.get('name', 'AOI')}",
        f"- **Generated:** {datetime.now(timezone.utc).isoformat()}",
        f"- **Coordinates:** {aoi.get('centroid_lat')}, {aoi.get('centroid_lon')}",
        f"- **AOI Area (Measured, UTM):** {aoi.get('area_sqm')} m²",
        f"- **CV Model:** `{run_data.get('model_id')}` (`{run_data.get('execution_backend')}`)",
        f"- **Reasoning Engine:** `{llm.get('model_id', 'N/A')}`",
        "",
        "## Executive Summary",
        llm.get("executive_summary", "No summary generated."),
        "",
        "## Imagery & Segmentation Metrics",
        f"- Building Coverage: **{metrics.get('building_coverage_pct', 'N/A')}%**",
        f"- Estimated Vegetation Coverage: **{metrics.get('vegetation_coverage_pct', 'N/A')}%** ({metrics.get('vegetation_area_sqm', 'N/A')} m²)",
        f"- Buildings Identified: **{metrics.get('fused_building_count', 0)}** (CV: {metrics.get('cv_detected_count', 0)}, OSM Documented: {metrics.get('osm_documented_count', 0)})",
        f"- Ground Elevation (Terrarium DEM): **{twin.get('reference_ground_elevation_m', 'Unavailable')} m** ({twin.get('elevation_provenance', 'unavailable')})",
        "",
        "## Reconstructed Buildings & Provenance",
        "| Label | Source | Area (m²) | Height (m) | Height Provenance | Roof | Confidence |",
        "|---|---|---:|---:|---|---|---:|",
    ]
    for b in buildings:
        lines.append(
            f"| {b['label']} | {b['source_type']} | {b['area_sqm']} | {b['extruded_height_m']} | "
            f"{b['height_provenance']} | {b['roof_shape']} ({b['roof_provenance']}) | {b.get('confidence') or 'N/A'} |"
        )

    lines.extend(
        [
            "",
            "## Safety, Emergency Egress & Maintenance Indicators",
            f"**Summary:** {safety.get('evacuation_connectivity_summary', 'N/A')}",
            "",
            "### Egress Warnings",
            *[f"- {w}" for w in (safety.get("egress_warnings") or ["None flagged."])],
            "",
            "### Aerial Visual Maintenance Indicators",
            *[f"- {m}" for m in (safety.get("maintenance_indicators") or ["None flagged."])],
            "",
            "## Explicitly Unavailable Data",
            *[f"- {u}" for u in (llm.get("data_limitations_and_unavailable") or ["See OSM context."])],
            "",
            "## Licensing & Attribution",
            "- CV Model: `hotosm/dinov3s-buildings` (CC-BY-4.0)",
            "- Training Dataset: `hotosm/vhr-building-segmentation` (CC-BY-4.0 / ODbL)",
            "- Map & Building Tags: © OpenStreetMap contributors (ODbL 1.0)",
            "- Imagery: Esri World Imagery / GIS User Community",
        ]
    )
    return "\n".join(lines)


def render_html_report(run_data: dict[str, Any]) -> str:
    md_text = render_markdown_report(run_data)
    escaped = html.escape(md_text)
    aoi_name = html.escape(str(run_data.get("aoi", {}).get("name", "AOI")))
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>GeoTwin 3D Report — {aoi_name}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 920px; margin: 40px auto; padding: 0 24px; color: #0f172a; line-height: 1.6; }}
    h1 {{ border-bottom: 2px solid #0284c7; padding-bottom: 8px; }}
    pre {{ white-space: pre-wrap; background: #f8fafc; padding: 20px; border-radius: 8px; border: 1px solid #cbd5e1; font-family: ui-monospace, SFMono-Regular, monospace; font-size: 13px; }}
    .badge {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; font-weight: 600; background: #e0f2fe; color: #0369a1; }}
  </style>
</head>
<body>
  <span class="badge">GeoTwin 3D Verified Assessment Export</span>
  <h1>Building Intelligence & Digital Twin Report — {aoi_name}</h1>
  <pre>{escaped}</pre>
</body>
</html>"""
