import { useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  BarChart3,
  Bot,
  Cpu,
  Download,
  Play,
  RotateCcw,
  Send,
  ShieldCheck,
  XCircle,
} from 'lucide-react';

import { api, resolveAssetUrl } from '../api/client';
import type { AOI, AnalysisRun, AsyncJobStatus, ProvenanceType } from '../types/geospatial';

interface AnalysisPanelProps {
  selectedAoi: AOI | null;
  activeRun: AnalysisRun | null;
  userRole?: 'viewer' | 'analyst' | 'admin';
  onAnalysisComplete: (run: AnalysisRun) => void;
  onOpenTwin: () => void;
  onOpenImagery: () => void;
}

function ProvBadge({ p }: { p: ProvenanceType }) {
  return <span className={`prov-badge prov-${p}`}>{p}</span>;
}

export function AnalysisPanel({
  selectedAoi,
  activeRun,
  userRole = 'analyst',
  onAnalysisComplete,
  onOpenTwin,
  onOpenImagery,
}: AnalysisPanelProps) {
  const [tab, setTab] = useState<'overview' | 'provenance' | 'safety' | 'ai' | 'ml'>('overview');
  const [zoom, setZoom] = useState(19);
  const [threshold, setThreshold] = useState(0.4371);
  const [modelVariant, setModelVariant] = useState<'pretrained' | 'finetuned'>('pretrained');
  const [reconMode, setReconMode] = useState<'lod2_roof_terrain' | 'footprint_extrusion'>('lod2_roof_terrain');
  const [running, setRunning] = useState(false);
  const [analysisJob, setAnalysisJob] = useState<AsyncJobStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [chatQuestion, setChatQuestion] = useState('');
  const [chatAnswer, setChatAnswer] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);

  const [ftSamples, setFtSamples] = useState(24);
  const [ftEpochs, setFtEpochs] = useState(3);
  const [ftRunning, setFtRunning] = useState(false);
  const [ftJob, setFtJob] = useState<AsyncJobStatus | null>(null);
  const [ftResult, setFtResult] = useState<any>(null);
  const [mlStatus, setMlStatus] = useState<any>(null);
  const [evalRunning, setEvalRunning] = useState(false);
  const [evalResult, setEvalResult] = useState<any>(null);

  useEffect(() => {
    api.getMlStatus().then(setMlStatus).catch(() => {});
  }, []);

  async function pollJobUntilDone(
    jobId: string,
    onProgress: (j: AsyncJobStatus) => void
  ): Promise<AsyncJobStatus> {
    while (true) {
      const st = await api.getJob(jobId);
      onProgress(st);
      if (st.status === 'completed' || st.status === 'failed' || st.status === 'cancelled') {
        return st;
      }
      await new Promise((r) => setTimeout(r, 700));
    }
  }

  async function handleRunPipeline() {
    if (!selectedAoi) return;
    setRunning(true);
    setError(null);
    setAnalysisJob(null);
    try {
      const queued = await api.runAnalysisAsync(selectedAoi.id, {
        zoom_level: zoom,
        probability_threshold: threshold,
        model_variant: modelVariant,
        reconstruction_mode: reconMode,
        include_llm_report: true,
      });
      setAnalysisJob({
        job_id: queued.job_id,
        job_type: 'aoi_analysis',
        target_id: selectedAoi.id,
        status: 'queued',
        stage: 'queued',
        progress_pct: 5,
        message: 'Queued async pipeline...',
        cancel_requested: false,
        result: null,
        error: null,
      });
      const finalJob = await pollJobUntilDone(queued.job_id, setAnalysisJob);
      if (finalJob.status === 'cancelled') {
        setError('Analysis job was cancelled.');
        return;
      }
      if (finalJob.status === 'failed') {
        throw new Error(finalJob.message || finalJob.error || 'Async analysis failed');
      }
      onAnalysisComplete(finalJob.result as AnalysisRun);
    } catch (err: any) {
      setError(err.message || 'Analysis pipeline failed');
    } finally {
      setRunning(false);
    }
  }

  async function handleCancelAnalysisJob() {
    if (!analysisJob?.job_id) return;
    try {
      await api.cancelJob(analysisJob.job_id);
      setAnalysisJob((prev) => (prev ? { ...prev, cancel_requested: true, message: 'Cancelling...' } : prev));
    } catch (err: any) {
      setError(err.message || 'Failed to request job cancellation');
    }
  }

  async function handleRetryAnalysisJob() {
    if (!analysisJob?.job_id) return;
    setRunning(true);
    setError(null);
    try {
      const retried = await api.retryJob(analysisJob.job_id);
      const finalJob = await pollJobUntilDone(retried.job_id, setAnalysisJob);
      if (finalJob.status === 'cancelled') {
        setError('Retried job was cancelled.');
        return;
      }
      if (finalJob.status === 'failed') {
        throw new Error(finalJob.message || finalJob.error || 'Retry failed');
      }
      onAnalysisComplete(finalJob.result as AnalysisRun);
    } catch (err: any) {
      setError(err.message || 'Retry failed');
    } finally {
      setRunning(false);
    }
  }

  async function handleAskAI(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedAoi || !chatQuestion.trim()) return;
    setAsking(true);
    setError(null);
    try {
      const res = await api.queryLlm(selectedAoi.id, activeRun?.id, chatQuestion.trim());
      setChatAnswer(res.answer || res.executive_summary);
    } catch (err: any) {
      setError(err.message || 'AI query failed');
    } finally {
      setAsking(false);
    }
  }

  async function handleTriggerFinetune() {
    setFtRunning(true);
    setError(null);
    setFtJob(null);
    try {
      const queued = await api.runFinetuneAsync({
        max_train_samples: ftSamples,
        max_val_samples: Math.max(8, Math.floor(ftSamples / 2)),
        epochs: ftEpochs,
        batch_size: 4,
        learning_rate: 0.0005,
        include_project_aois: true,
        project_id: selectedAoi?.project_id,
        export_onnx: true,
      });
      const finalJob = await pollJobUntilDone(queued.job_id, setFtJob);
      if (finalJob.status === 'failed') {
        throw new Error(finalJob.message || finalJob.error || 'Fine-tuning failed');
      }
      setFtResult(finalJob.result);
      api.getMlStatus().then(setMlStatus).catch(() => {});
    } catch (err: any) {
      setError(err.message || 'Fine-tuning failed');
    } finally {
      setFtRunning(false);
    }
  }

  async function handleRunBenchmark(variant: 'pretrained' | 'finetuned') {
    setEvalRunning(true);
    setError(null);
    try {
      const res = await api.evaluateModel(variant, 16);
      setEvalResult(res);
    } catch (err: any) {
      setError(err.message || 'Evaluation failed');
    } finally {
      setEvalRunning(false);
    }
  }

  const provenanceCounts = activeRun
    ? (() => {
        let measured = 0;
        let documented = 0;
        let inferred = 0;
        const unavailable = (activeRun.summary_metrics.unavailable_fields || []).length + 3;
        if (activeRun.imagery?.georeferencing_verification?.provenance === 'measured') measured += 1;
        if (activeRun.imagery?.acquisition_provenance === 'documented') documented += 1;
        if (activeRun.reconstruction_3d.elevation_provenance === 'measured') measured += 1;
        for (const b of activeRun.reconstruction_3d.buildings) {
          if (b.source_type === 'osm_documented') documented += 1;
          else if (b.source_type === 'fused') {
            measured += 1;
            documented += 1;
          } else inferred += 1;
          if (b.height_provenance === 'documented') documented += 1;
          else if (b.height_provenance === 'inferred') inferred += 1;
        }
        return { measured, documented, inferred, unavailable };
      })()
    : null;

  return (
    <aside className="sidebar-right">
      <div className="panel-section">
        <div className="panel-title">
          <span>AI Geospatial Pipeline</span>
          <Activity size={13} />
        </div>

        {!selectedAoi ? (
          <div style={{ fontSize: 12, color: '#94a3b8' }}>
            Select or draw an AOI boundary on the map to fetch satellite imagery, extract building footprints, and
            reconstruct a 3D digital twin.
          </div>
        ) : (
          <>
            <div style={{ fontWeight: 700, marginBottom: 6 }}>{selectedAoi.name}</div>
            <div className="field-row">
              <div style={{ flex: 1 }}>
                <label style={{ fontSize: 10, color: '#94a3b8' }}>Tile Zoom</label>
                <select className="select" value={zoom} onChange={(e) => setZoom(Number(e.target.value))}>
                  <option value={19}>Z19 (~0.24 m/px)</option>
                  <option value={18}>Z18 (~0.48 m/px)</option>
                  <option value={17}>Z17 (~0.95 m/px)</option>
                </select>
              </div>
              <div style={{ flex: 1 }}>
                <label style={{ fontSize: 10, color: '#94a3b8' }}>CV Threshold</label>
                <input
                  className="input"
                  type="number"
                  step="0.02"
                  min="0.1"
                  max="0.9"
                  value={threshold}
                  onChange={(e) => setThreshold(Number(e.target.value))}
                />
              </div>
            </div>

            <div className="field-row">
              <div style={{ flex: 1 }}>
                <label style={{ fontSize: 10, color: '#94a3b8' }}>Model Variant</label>
                <select
                  className="select"
                  value={modelVariant}
                  onChange={(e) => setModelVariant(e.target.value as 'pretrained' | 'finetuned')}
                >
                  <option value="pretrained">Pretrained (dinov3s-buildings)</option>
                  <option value="finetuned" disabled={!mlStatus?.model?.finetuned_onnx_available}>
                    Fine-Tuned (MPS Refiner){!mlStatus?.model?.finetuned_onnx_available ? ' — train first' : ''}
                  </option>
                </select>
              </div>
              <div style={{ flex: 1 }}>
                <label style={{ fontSize: 10, color: '#94a3b8' }}>3D Reconstruction</label>
                <select
                  className="select"
                  value={reconMode}
                  onChange={(e) => setReconMode(e.target.value as 'lod2_roof_terrain' | 'footprint_extrusion')}
                >
                  <option value="lod2_roof_terrain">LOD2 Roof + DEM Terrain</option>
                  <option value="footprint_extrusion">LOD1 Footprint Extrusion</option>
                </select>
              </div>
            </div>

            {error && <div className="error-banner">{error}</div>}

            <div className="field-row" style={{ gap: 6 }}>
              <button
                className="btn btn-primary"
                style={{ flex: 1 }}
                onClick={handleRunPipeline}
                disabled={running || userRole === 'viewer'}
                title={userRole === 'viewer' ? 'Viewer role is read-only' : 'Launch async AOI analysis'}
              >
                <Play size={13} />
                {running ? 'Running Async Pipeline...' : 'Analyze AOI & Reconstruct 3D Twin'}
              </button>
              {running && analysisJob && (
                <button
                  type="button"
                  className="btn"
                  style={{ borderColor: 'rgba(244,63,94,0.4)', color: '#fda4af' }}
                  onClick={handleCancelAnalysisJob}
                  disabled={Boolean(analysisJob.cancel_requested)}
                  title="Cancel running job"
                >
                  <XCircle size={13} /> Cancel
                </button>
              )}
              {!running && analysisJob && (analysisJob.status === 'failed' || analysisJob.status === 'cancelled') && (
                <button
                  type="button"
                  className="btn"
                  style={{ borderColor: 'rgba(56,189,248,0.45)', color: '#7dd3fc' }}
                  onClick={handleRetryAnalysisJob}
                  title="Retry job with same parameters"
                >
                  <RotateCcw size={13} /> Retry
                </button>
              )}
            </div>

            {running && analysisJob && (
              <div style={{ marginTop: 8 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, color: '#94a3b8' }}>
                  <span>{analysisJob.message}</span>
                  <strong>{analysisJob.progress_pct}%</strong>
                </div>
                <div style={{ height: 6, background: '#1e293b', borderRadius: 4, marginTop: 4, overflow: 'hidden' }}>
                  <div
                    style={{
                      width: `${analysisJob.progress_pct}%`,
                      height: '100%',
                      background: '#38bdf8',
                      transition: 'width 0.25s ease',
                    }}
                  />
                </div>
              </div>
            )}

            {activeRun && (
              <div className="field-row" style={{ marginTop: 8, marginBottom: 0 }}>
                <button className="btn" style={{ flex: 1 }} onClick={onOpenImagery}>
                  Inspect Tiles &amp; Masks
                </button>
                <button className="btn" style={{ flex: 1 }} onClick={onOpenTwin}>
                  Open 3D Twin
                </button>
              </div>
            )}
          </>
        )}
      </div>

      <div className="subtabs">
        <button className={`subtab ${tab === 'overview' ? 'active' : ''}`} onClick={() => setTab('overview')}>
          Structures
        </button>
        <button className={`subtab ${tab === 'provenance' ? 'active' : ''}`} onClick={() => setTab('provenance')}>
          Provenance
        </button>
        <button className={`subtab ${tab === 'safety' ? 'active' : ''}`} onClick={() => setTab('safety')}>
          Safety
        </button>
        <button className={`subtab ${tab === 'ai' ? 'active' : ''}`} onClick={() => setTab('ai')}>
          AI &amp; Reports
        </button>
        <button className={`subtab ${tab === 'ml' ? 'active' : ''}`} onClick={() => setTab('ml')}>
          ML / Eval
        </button>
      </div>

      <div style={{ padding: 14, overflowY: 'auto', flex: 1 }}>
        {tab === 'overview' && activeRun && (
          <>
            <div className="kpi-grid">
              <div className="kpi-box">
                <div className="kpi-label">Buildings</div>
                <div className="kpi-value">{activeRun.summary_metrics.fused_building_count}</div>
                <div style={{ fontSize: 10, color: '#94a3b8' }}>
                  CV {activeRun.summary_metrics.cv_detected_count} / OSM {activeRun.summary_metrics.osm_documented_count}
                </div>
              </div>
              <div className="kpi-box">
                <div className="kpi-label">Building Cover</div>
                <div className="kpi-value">{activeRun.summary_metrics.building_coverage_pct}%</div>
                <div style={{ fontSize: 10, color: '#94a3b8' }}>
                  Veg {activeRun.summary_metrics.vegetation_coverage_pct}%
                </div>
              </div>
              <div className="kpi-box">
                <div className="kpi-label">Imagery Vintage</div>
                <div className="kpi-value" style={{ fontSize: 14 }}>
                  {activeRun.imagery?.acquisition_date || 'unavailable'}
                </div>
                <ProvBadge p={activeRun.imagery?.acquisition_provenance || 'unavailable'} />
              </div>
              <div className="kpi-box">
                <div className="kpi-label">Ground Elev (DEM)</div>
                <div className="kpi-value">{activeRun.reconstruction_3d.reference_ground_elevation_m} m</div>
                <ProvBadge p={activeRun.reconstruction_3d.elevation_provenance} />
              </div>
            </div>

            {activeRun.summary_metrics.in_situ_evaluation?.status === 'measured_against_osm' && (
              <div className="card" style={{ borderColor: 'rgba(56, 189, 248, 0.35)' }}>
                <div className="panel-title" style={{ marginBottom: 4 }}>
                  <span>In-Situ Segmentation vs OSM</span>
                  <ProvBadge p="measured" />
                </div>
                <div style={{ fontSize: 11, color: '#cbd5e1' }}>
                  IoU: <strong>{activeRun.summary_metrics.in_situ_evaluation.iou}</strong> · Dice:{' '}
                  <strong>{activeRun.summary_metrics.in_situ_evaluation.dice}</strong> · Prec:{' '}
                  <strong>{activeRun.summary_metrics.in_situ_evaluation.precision}</strong> · Rec:{' '}
                  <strong>{activeRun.summary_metrics.in_situ_evaluation.recall}</strong>
                </div>
              </div>
            )}

            <div className="panel-title">Detected &amp; Documented Structures</div>
            {activeRun.reconstruction_3d.buildings.map((b, i) => (
              <div key={i} className="card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <strong>{b.label}</strong>
                  <ProvBadge
                    p={
                      b.source_type === 'osm_documented'
                        ? 'documented'
                        : b.source_type === 'fused'
                          ? 'measured'
                          : 'inferred'
                    }
                  />
                </div>
                <div style={{ fontSize: 11, color: '#94a3b8', marginTop: 5 }}>
                  Area: <strong>{b.area_sqm} m²</strong> · Perimeter: <strong>{b.perimeter_m} m</strong>
                  {b.confidence ? ` · CV Conf: ${(b.confidence * 100).toFixed(1)}%` : ''}
                </div>
                <div style={{ fontSize: 11, color: '#94a3b8', marginTop: 3 }}>
                  Height: <strong>{b.extruded_height_m} m</strong> <ProvBadge p={b.height_provenance} /> · Roof:{' '}
                  <strong>{b.roof_shape}</strong> <ProvBadge p={b.roof_provenance} />
                </div>
                <div style={{ fontSize: 11, color: '#94a3b8', marginTop: 3 }}>
                  Use: {b.documented_details.building_use} · Access: {b.documented_details.wheelchair}
                </div>
              </div>
            ))}
          </>
        )}

        {tab === 'provenance' && activeRun && provenanceCounts && (
          <>
            <div className="kpi-grid">
              <div className="kpi-box">
                <div className="kpi-label">Measured</div>
                <div className="kpi-value" style={{ color: '#38bdf8' }}>
                  {provenanceCounts.measured}
                </div>
              </div>
              <div className="kpi-box">
                <div className="kpi-label">Documented</div>
                <div className="kpi-value" style={{ color: '#34d399' }}>
                  {provenanceCounts.documented}
                </div>
              </div>
              <div className="kpi-box">
                <div className="kpi-label">Inferred</div>
                <div className="kpi-value" style={{ color: '#fbbf24' }}>
                  {provenanceCounts.inferred}
                </div>
              </div>
              <div className="kpi-box">
                <div className="kpi-label">Unavailable</div>
                <div className="kpi-value" style={{ color: '#94a3b8' }}>
                  {provenanceCounts.unavailable}
                </div>
              </div>
            </div>

            <div className="card">
              <div className="panel-title">Imagery Validation &amp; CRS</div>
              <div style={{ fontSize: 11, color: '#cbd5e1', lineHeight: 1.6 }}>
                <div>
                  Provider: <strong>{activeRun.imagery?.provider}</strong>
                </div>
                <div>
                  Source Sensor: <strong>{activeRun.imagery?.source_sensor || 'N/A'}</strong>
                </div>
                <div>
                  Acquisition Date: <strong>{activeRun.imagery?.acquisition_date || 'unavailable'}</strong>
                </div>
                <div>
                  GSD: <strong>{activeRun.imagery?.resolution_m_per_px} m/px</strong> (Native:{' '}
                  {activeRun.imagery?.native_resolution_m ?? 'N/A'} m)
                </div>
                <div>
                  Tile Coverage: <strong>{activeRun.imagery?.tile_coverage_pct ?? 100}%</strong> (
                  {activeRun.imagery?.tile_count} tiles)
                </div>
                <div>
                  CRS Alignment Residual:{' '}
                  <strong>{activeRun.imagery?.georeferencing_verification?.corner_residual_m ?? 0} m</strong>
                </div>
              </div>
            </div>

            <div className="card">
              <div className="panel-title">3D Sources &amp; Unavailable Fields</div>
              <div style={{ fontSize: 11, color: '#94a3b8', lineHeight: 1.5 }}>
                <div>Method: {activeRun.reconstruction_3d.reconstruction_method}</div>
                {activeRun.reconstruction_3d.external_3d_datasets && (
                  <>
                    <div>• LiDAR: {activeRun.reconstruction_3d.external_3d_datasets.lidar_point_cloud}</div>
                    <div>• BIM/CAD: {activeRun.reconstruction_3d.external_3d_datasets.bim_cad}</div>
                    <div>• Multi-view: {activeRun.reconstruction_3d.external_3d_datasets.multiview_photogrammetry}</div>
                  </>
                )}
                {(activeRun.summary_metrics.unavailable_fields || []).map((u, idx) => (
                  <div key={idx}>• {u}</div>
                ))}
              </div>
            </div>
          </>
        )}

        {tab === 'safety' && activeRun && (
          <>
            <div className="card" style={{ borderColor: 'rgba(52, 211, 153, 0.4)' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontWeight: 700, color: '#34d399' }}>
                <ShieldCheck size={14} /> Public Safety &amp; Egress Compliance
              </div>
              <div style={{ fontSize: 11, color: '#cbd5e1', marginTop: 4 }}>
                {activeRun.safety_assessment.evacuation_connectivity_summary}
              </div>
              <div style={{ fontSize: 10, color: '#64748b', marginTop: 4 }}>
                {activeRun.safety_assessment.policy_compliance}
              </div>
            </div>

            {activeRun.safety_assessment.egress_warnings.length > 0 && (
              <div className="card" style={{ borderColor: 'rgba(251, 191, 36, 0.45)' }}>
                <div style={{ fontWeight: 700, color: '#fbbf24', marginBottom: 4, display: 'flex', gap: 6 }}>
                  <AlertTriangle size={14} /> Egress &amp; Separation Notices
                </div>
                {activeRun.safety_assessment.egress_warnings.map((w, idx) => (
                  <div key={idx} style={{ fontSize: 11, marginBottom: 3 }}>
                    • {w}
                  </div>
                ))}
              </div>
            )}

            <div className="panel-title">Per-Building Egress &amp; Aerial Maintenance</div>
            {activeRun.safety_assessment.building_assessments.map((ba, idx) => (
              <div key={idx} className="card">
                <div style={{ fontWeight: 700 }}>{ba.building_label}</div>
                <div style={{ fontSize: 11, color: '#94a3b8', marginTop: 4 }}>
                  Nearest Road: <strong>{ba.nearest_road_name}</strong> (
                  {ba.nearest_road_distance_m !== null ? `${ba.nearest_road_distance_m} m` : 'unavailable'})
                </div>
                <div style={{ fontSize: 11, color: '#94a3b8', marginTop: 2 }}>
                  Separation: {ba.min_building_separation_m !== null ? `${ba.min_building_separation_m} m` : 'N/A'} ·
                  Hydrant: {ba.nearest_fire_hydrant_m !== null ? `${ba.nearest_fire_hydrant_m} m` : 'unavailable'}
                </div>
                {ba.aerial_visual_maintenance_indicators.map((ind, k) => (
                  <div key={k} style={{ fontSize: 11, color: '#fbbf24', marginTop: 4 }}>
                    • {ind}
                  </div>
                ))}
              </div>
            ))}
          </>
        )}

        {tab === 'ai' && activeRun && (
          <>
            <div className="card">
              <div className="panel-title" style={{ marginBottom: 6 }}>
                <span>Grounded AI Assessment</span>
                <Bot size={13} />
              </div>
              <div style={{ fontSize: 11, color: '#38bdf8', marginBottom: 6 }}>
                Engine: {activeRun.llm_report.model_id || activeRun.llm_report.engine}
              </div>
              <div style={{ fontSize: 12, lineHeight: 1.5 }}>{activeRun.llm_report.executive_summary}</div>
            </div>

            <div className="panel-title">Download Assessment Reports</div>
            <div className="field-row">
              <a
                className="btn"
                style={{ flex: 1, textDecoration: 'none' }}
                href={resolveAssetUrl(activeRun.report_urls?.markdown || `/api/analysis/runs/${activeRun.id}/report?format=markdown`)}
              >
                <Download size={12} /> Markdown
              </a>
              <a
                className="btn"
                style={{ flex: 1, textDecoration: 'none' }}
                href={resolveAssetUrl(activeRun.report_urls?.html || `/api/analysis/runs/${activeRun.id}/report?format=html`)}
              >
                <Download size={12} /> HTML/PDF
              </a>
              <a
                className="btn"
                style={{ flex: 1, textDecoration: 'none' }}
                href={resolveAssetUrl(activeRun.report_urls?.json || `/api/analysis/runs/${activeRun.id}/report?format=json`)}
                target="_blank"
                rel="noreferrer"
              >
                <Download size={12} /> JSON
              </a>
            </div>

            <div className="panel-title" style={{ marginTop: 12 }}>
              Ask GeoTwin AI Orchestrator
            </div>
            <form onSubmit={handleAskAI} className="field-row">
              <input
                className="input"
                placeholder="Ask about egress, heights, coverage, unavailable fields..."
                value={chatQuestion}
                onChange={(e) => setChatQuestion(e.target.value)}
              />
              <button className="btn btn-primary" type="submit" disabled={asking}>
                <Send size={13} />
              </button>
            </form>
            {chatAnswer && (
              <div className="card" style={{ whiteSpace: 'pre-wrap', fontSize: 12, lineHeight: 1.5 }}>
                {chatAnswer}
              </div>
            )}
          </>
        )}

        {tab === 'ml' && (
          <>
            <div className="card">
              <div className="panel-title" style={{ marginBottom: 6 }}>
                <span>VHR Held-Out Validation Benchmark</span>
                <BarChart3 size={13} />
              </div>
              <div style={{ fontSize: 11, color: '#94a3b8', marginBottom: 8 }}>
                Evaluates on held-out <code>validation</code> split of <code>hotosm/vhr-building-segmentation</code>.
              </div>
              {userRole !== 'admin' && (
                <div style={{ fontSize: 11, color: '#fbbf24', marginBottom: 8 }}>
                  Admin role required to trigger held-out model evaluation or fine-tuning jobs.
                </div>
              )}
              <div className="field-row">
                <button
                  className="btn"
                  style={{ flex: 1, fontSize: 11 }}
                  onClick={() => handleRunBenchmark('pretrained')}
                  disabled={evalRunning || userRole !== 'admin'}
                >
                  {evalRunning ? 'Running...' : 'Eval Pretrained'}
                </button>
                <button
                  className="btn"
                  style={{ flex: 1, fontSize: 11 }}
                  onClick={() => handleRunBenchmark('finetuned')}
                  disabled={evalRunning || userRole !== 'admin' || !mlStatus?.model?.finetuned_onnx_available}
                >
                  Eval Fine-Tuned
                </button>
              </div>
              {(evalResult || mlStatus?.latest_pretrained_eval) && (
                <div style={{ fontSize: 11, color: '#cbd5e1', lineHeight: 1.5 }}>
                  {(() => {
                    const ev = evalResult || mlStatus.latest_pretrained_eval;
                    return (
                      <>
                        <div>
                          Variant: <strong>{ev.model_variant}</strong> ({ev.evaluated_samples} tiles)
                        </div>
                        <div>
                          Micro IoU: <strong>{ev.micro_metrics?.iou}</strong> · Dice:{' '}
                          <strong>{ev.micro_metrics?.dice}</strong>
                        </div>
                        <div>
                          Prec: <strong>{ev.micro_metrics?.precision}</strong> · Rec:{' '}
                          <strong>{ev.micro_metrics?.recall}</strong> · Conf:{' '}
                          <strong>{ev.micro_metrics?.mean_confidence}</strong>
                        </div>
                      </>
                    );
                  })()}
                </div>
              )}
            </div>

            <div className="card">
              <div className="panel-title" style={{ marginBottom: 8 }}>
                <span>PyTorch MPS Fine-Tuning (DINOv3 Residual Refiner)</span>
                <Cpu size={13} />
              </div>
              <div className="field-row">
                <div style={{ flex: 1 }}>
                  <label style={{ fontSize: 10, color: '#94a3b8' }}>Train Samples</label>
                  <input
                    className="input"
                    type="number"
                    min="8"
                    max="512"
                    value={ftSamples}
                    onChange={(e) => setFtSamples(Number(e.target.value))}
                  />
                </div>
                <div style={{ flex: 1 }}>
                  <label style={{ fontSize: 10, color: '#94a3b8' }}>Epochs</label>
                  <input
                    className="input"
                    type="number"
                    min="1"
                    max="20"
                    value={ftEpochs}
                    onChange={(e) => setFtEpochs(Number(e.target.value))}
                  />
                </div>
              </div>
              <button
                className="btn btn-primary"
                style={{ width: '100%' }}
                onClick={handleTriggerFinetune}
                disabled={ftRunning || userRole !== 'admin'}
                title={userRole !== 'admin' ? 'Admin role required for PyTorch fine-tuning' : 'Run PyTorch MPS fine-tuning'}
              >
                {ftRunning ? 'Training on Apple MPS / CPU...' : 'Fine-Tune DINOv3-S on VHR + AOIs'}
              </button>

              {ftRunning && ftJob && (
                <div style={{ marginTop: 8, fontSize: 11, color: '#94a3b8' }}>
                  {ftJob.message} ({ftJob.progress_pct}%)
                </div>
              )}

              {(ftResult || mlStatus?.latest_finetune_manifest) && (
                <div style={{ marginTop: 10, fontSize: 11, color: '#34d399', lineHeight: 1.5 }}>
                  {(() => {
                    const fr = ftResult || mlStatus.latest_finetune_manifest;
                    return (
                      <>
                        <div>
                          Trained on <strong>{fr.device}</strong> · Region chips: {fr.region_specific_samples}
                        </div>
                        {fr.baseline_pretrained_metrics && (
                          <div style={{ color: '#cbd5e1' }}>
                            Pretrained Baseline: IoU={fr.baseline_pretrained_metrics.iou}, Dice=
                            {fr.baseline_pretrained_metrics.dice}
                          </div>
                        )}
                        {fr.finetuned_metrics && (
                          <div style={{ color: '#34d399' }}>
                            Fine-Tuned: IoU={fr.finetuned_metrics.iou}, Dice={fr.finetuned_metrics.dice}
                          </div>
                        )}
                      </>
                    );
                  })()}
                </div>
              )}
            </div>
          </>
        )}

        {tab !== 'ml' && !activeRun && (
          <div style={{ fontSize: 12, color: '#64748b', textAlign: 'center', marginTop: 28 }}>
            No analysis run selected yet. Pick or draw a boundary and click{' '}
            <strong>Analyze AOI &amp; Reconstruct 3D Twin</strong>.
          </div>
        )}
      </div>
    </aside>
  );
}
