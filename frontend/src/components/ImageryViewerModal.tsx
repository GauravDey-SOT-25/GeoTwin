import { resolveAssetUrl } from '../api/client';
import type { AnalysisRun } from '../types/geospatial';

interface ImageryViewerModalProps {
  run: AnalysisRun;
}

export function ImageryViewerModal({ run }: ImageryViewerModalProps) {
  const img = run.imagery;

  return (
    <div className="imagery-grid">
      <div className="imagery-card">
        <div className="panel-title">
          <span>1. Georeferenced Satellite Mosaic</span>
          <span className="prov-badge prov-measured">Measured</span>
        </div>
        {img?.mosaic_preview_url ? (
          <img src={resolveAssetUrl(img.mosaic_preview_url)} alt="Satellite Mosaic" />
        ) : (
          <div>No mosaic available</div>
        )}
        <div style={{ marginTop: 10, fontSize: 11, color: '#94a3b8', lineHeight: 1.5 }}>
          <div>
            Provider: <strong>{img?.provider}</strong> · Sensor: <strong>{img?.source_sensor || 'N/A'}</strong>
          </div>
          <div>
            Acquisition Date: <strong>{img?.acquisition_date || 'unavailable'}</strong>{' '}
            <span className={`prov-badge prov-${img?.acquisition_provenance || 'unavailable'}`}>
              {img?.acquisition_provenance || 'unavailable'}
            </span>
          </div>
          <div>
            Zoom: <strong>Z{img?.zoom_level}</strong> · Mosaic GSD: <strong>{img?.resolution_m_per_px} m/px</strong> ·
            Native GSD: <strong>{img?.native_resolution_m ?? 'N/A'} m</strong>
          </div>
          <div>
            Dimensions: {img?.width_px}×{img?.height_px} px · Tile Coverage:{' '}
            <strong>{img?.tile_coverage_pct ?? 100}%</strong> ({img?.tile_count}/{img?.tiles_requested ?? img?.tile_count}{' '}
            tiles)
          </div>
          {img?.georeferencing_verification && (
            <div>
              CRS Alignment ({img.georeferencing_verification.raster_crs} →{' '}
              {img.georeferencing_verification.target_crs}):{' '}
              <strong>{img.georeferencing_verification.corner_residual_m} m residual</strong>
            </div>
          )}
          <div style={{ marginTop: 4 }}>{img?.attribution}</div>
        </div>
      </div>

      <div className="imagery-card">
        <div className="panel-title">
          <span>2. hotosm/dinov3s-buildings Probability Map</span>
          <span className="prov-badge prov-inferred">CV Inference</span>
        </div>
        {run.probability_preview_url ? (
          <img src={resolveAssetUrl(run.probability_preview_url)} alt="CV Probability Heatmap" />
        ) : (
          <div>No probability heatmap available</div>
        )}
        <div style={{ marginTop: 10, fontSize: 11, color: '#94a3b8', lineHeight: 1.5 }}>
          <div>
            Variant: <strong>{run.model_variant || run.summary_metrics.model_variant || 'pretrained'}</strong> ·
            Backend: <strong>{run.execution_backend}</strong>
          </div>
          <div>
            Sliding Window: 256×256 px (192 px stride) · Chips Processed:{' '}
            <strong>{run.summary_metrics.chips_processed}</strong>
          </div>
          <div>
            Mean CV Confidence:{' '}
            <strong>
              {run.summary_metrics.mean_cv_confidence != null
                ? `${(run.summary_metrics.mean_cv_confidence * 100).toFixed(1)}%`
                : 'N/A'}
            </strong>
          </div>
        </div>
      </div>

      <div className="imagery-card">
        <div className="panel-title">
          <span>3. Extracted Buildings &amp; Vegetation Overlay</span>
          <span className="prov-badge prov-inferred">Vectorized</span>
        </div>
        {run.mask_preview_url ? (
          <img src={resolveAssetUrl(run.mask_preview_url)} alt="Segmentation Overlay" />
        ) : (
          <div>No segmentation overlay available</div>
        )}
        <div style={{ marginTop: 10, fontSize: 11, color: '#94a3b8', lineHeight: 1.5 }}>
          <div>
            Threshold: <strong>{run.summary_metrics.probability_threshold}</strong> · Cyan: Buildings (
            {run.summary_metrics.building_coverage_pct}%) · Green: Vegetation Proxy (
            {run.summary_metrics.vegetation_coverage_pct}%)
          </div>
          {run.summary_metrics.in_situ_evaluation?.status === 'measured_against_osm' ? (
            <div style={{ color: '#34d399', marginTop: 4 }}>
              In-Situ vs OSM: IoU <strong>{run.summary_metrics.in_situ_evaluation.iou}</strong> · Dice{' '}
              <strong>{run.summary_metrics.in_situ_evaluation.dice}</strong> · Prec{' '}
              <strong>{run.summary_metrics.in_situ_evaluation.precision}</strong> · Rec{' '}
              <strong>{run.summary_metrics.in_situ_evaluation.recall}</strong>
            </div>
          ) : (
            <div style={{ marginTop: 4 }}>In-Situ vs OSM: Unavailable (no OSM reference polygons in AOI)</div>
          )}
        </div>
      </div>
    </div>
  );
}
