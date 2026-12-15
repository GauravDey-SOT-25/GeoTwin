import { useEffect, useState, type FormEvent } from 'react';
import { Activity, BarChart3, Cpu, Database, HardDrive, RefreshCw, Save, ShieldCheck, Sliders } from 'lucide-react';

import { api } from '../api/client';
import type { AsyncJobStatus } from '../types/geospatial';

export interface MasterPipelinePrefs {
  modelVariant: 'pretrained' | 'finetuned';
  reconstructionMode: 'lod2_roof_terrain' | 'footprint_extrusion';
}

const PREFS_KEY = 'geotwin_pipeline_prefs';

export function getMasterPipelinePrefs(): MasterPipelinePrefs {
  try {
    const raw = localStorage.getItem(PREFS_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      return {
        modelVariant: parsed.modelVariant === 'finetuned' ? 'finetuned' : 'pretrained',
        reconstructionMode:
          parsed.reconstructionMode === 'footprint_extrusion' ? 'footprint_extrusion' : 'lod2_roof_terrain',
      };
    }
  } catch {
    // ignore storage errors
  }
  return { modelVariant: 'pretrained', reconstructionMode: 'lod2_roof_terrain' };
}

export function MasterAdminPanel() {
  const initialPrefs = getMasterPipelinePrefs();
  const [config, setConfig] = useState<any>(null);
  const [metrics, setMetrics] = useState<any>(null);
  const [mlStatus, setMlStatus] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [preloading, setPreloading] = useState(false);
  const [evalRunning, setEvalRunning] = useState(false);
  const [evalResult, setEvalResult] = useState<any>(null);
  const [ftRunning, setFtRunning] = useState(false);
  const [ftSamples, setFtSamples] = useState(32);
  const [ftEpochs, setFtEpochs] = useState(2);
  const [ftJob, setFtJob] = useState<AsyncJobStatus | null>(null);
  const [ftResult, setFtResult] = useState<any>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [threshold, setThreshold] = useState(0.4371);
  const [defaultZoom, setDefaultZoom] = useState(19);
  const [maxAoiSqKm, setMaxAoiSqKm] = useState(2.5);
  const [workerTimeout, setWorkerTimeout] = useState(600);
  const [tileTtl, setTileTtl] = useState(86400);
  const [onnxProvider, setOnnxProvider] = useState<'auto' | 'cpu' | 'cuda' | 'coreml'>('auto');
  const [llmFallback, setLlmFallback] = useState(false);
  const [llmMaxTokens, setLlmMaxTokens] = useState(768);
  const [satelliteLabel, setSatelliteLabel] = useState('Esri World Imagery');
  const [modelVariant, setModelVariant] = useState<'pretrained' | 'finetuned'>(initialPrefs.modelVariant);
  const [reconstructionMode, setReconstructionMode] = useState<'lod2_roof_terrain' | 'footprint_extrusion'>(
    initialPrefs.reconstructionMode
  );

  function syncForm(cfg: any) {
    setThreshold(cfg.ml_and_llm?.cv_probability_threshold ?? 0.4371);
    setDefaultZoom(cfg.geospatial?.default_tile_zoom ?? 19);
    setMaxAoiSqKm(cfg.geospatial?.max_aoi_area_sq_km ?? 2.5);
    setWorkerTimeout(cfg.worker?.worker_job_timeout_seconds ?? 600);
    setTileTtl(cfg.geospatial?.tile_cache_ttl_seconds ?? 86400);
    setOnnxProvider(cfg.ml_and_llm?.onnx_execution_provider ?? 'auto');
    setLlmFallback(Boolean(cfg.ml_and_llm?.llm_use_local_fallback));
    setLlmMaxTokens(cfg.ml_and_llm?.llm_max_new_tokens ?? 768);
    setSatelliteLabel(cfg.geospatial?.satellite_provider_name ?? 'Esri World Imagery');
  }

  async function loadAll() {
    setLoading(true);
    setError(null);
    try {
      const [cfg, met, mls] = await Promise.all([
        api.getAdminConfig(),
        api.getMetrics(),
        api.getMlStatus().catch(() => null),
      ]);
      setConfig(cfg);
      setMetrics(met);
      if (mls) setMlStatus(mls);
      syncForm(cfg);
    } catch (err: any) {
      setError(err.message || 'Failed to load Master Admin configuration');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadAll();
  }, []);

  async function handleSaveConfig(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    setNotice(null);
    setError(null);
    try {
      const updated = await api.updateAdminConfig({
        cv_probability_threshold: threshold,
        default_tile_zoom: defaultZoom,
        max_aoi_area_sq_km: maxAoiSqKm,
        worker_job_timeout_seconds: workerTimeout,
        tile_cache_ttl_seconds: tileTtl,
        onnx_execution_provider: onnxProvider,
        llm_use_local_fallback: llmFallback,
        llm_max_new_tokens: llmMaxTokens,
        satellite_provider_name: satelliteLabel,
      });
      localStorage.setItem(PREFS_KEY, JSON.stringify({ modelVariant, reconstructionMode }));
      setConfig(updated);
      syncForm(updated);
      setNotice('Master Admin runtime configuration saved.');
    } catch (err: any) {
      setError(err.message || 'Failed to save configuration');
    } finally {
      setSaving(false);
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
        export_onnx: true,
      });
      while (true) {
        const job = await api.getJob(queued.job_id);
        setFtJob(job);
        if (job.status === 'completed') {
          setFtResult(job.result);
          api.getMlStatus().then(setMlStatus).catch(() => {});
          break;
        }
        if (job.status === 'failed' || job.status === 'cancelled') {
          throw new Error(job.message || job.error || 'Fine-tuning failed');
        }
        await new Promise((r) => setTimeout(r, 1500));
      }
    } catch (err: any) {
      setError(err.message || 'Fine-tuning failed');
    } finally {
      setFtRunning(false);
    }
  }

  async function handlePreloadModel() {
    setPreloading(true);
    setNotice(null);
    setError(null);
    try {
      await api.preloadModel();
      await loadAll();
      setNotice('ONNX building segmentation model loaded into runtime.');
    } catch (err: any) {
      setError(err.message || 'Failed to preload model');
    } finally {
      setPreloading(false);
    }
  }

  if (loading && !config) {
    return (
      <div style={{ padding: 24, color: '#94a3b8' }}>
        Loading Master Admin Configuration Panel...
      </div>
    );
  }

  const db = config?.database?.live_health || {};

  return (
    <div style={{ height: '100%', overflowY: 'auto', padding: 20, background: '#070c16' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 18, display: 'flex', alignItems: 'center', gap: 8 }}>
            <Sliders size={18} color="#38bdf8" /> Master Admin System Control &amp; Configuration
          </h2>
          <div style={{ fontSize: 12, color: '#94a3b8', marginTop: 4 }}>
            Single-operator workspace activated automatically without sign-in or sign-up.
          </div>
        </div>
        <button type="button" className="btn" onClick={loadAll} disabled={loading}>
          <RefreshCw size={13} /> Refresh Status
        </button>
      </div>

      {notice && (
        <div
          style={{
            marginBottom: 14,
            padding: '8px 12px',
            borderRadius: 8,
            background: 'rgba(16, 185, 129, 0.14)',
            border: '1px solid rgba(52, 211, 153, 0.35)',
            color: '#6ee7b7',
            fontSize: 12,
          }}
        >
          {notice}
        </div>
      )}
      {error && (
        <div
          style={{
            marginBottom: 14,
            padding: '8px 12px',
            borderRadius: 8,
            background: 'rgba(239, 68, 68, 0.14)',
            border: '1px solid rgba(248, 113, 113, 0.35)',
            color: '#fca5a5',
            fontSize: 12,
          }}
        >
          {error}
        </div>
      )}

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: 14 }}>
        <div className="card" style={{ padding: 16 }}>
          <div className="section-title" style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 10 }}>
            <Database size={14} color="#38bdf8" /> Database, TLS &amp; Security Configuration
          </div>
          <div style={{ fontSize: 12, color: '#cbd5e1', lineHeight: 1.7 }}>
            <div>Environment: <strong>{config?.system?.app_env}</strong> (Single-User: <strong>{String(config?.system?.single_user_mode)}</strong>)</div>
            <div>MySQL Host: <code>{config?.database?.host}:{config?.database?.port}/{config?.database?.database}</code></div>
            <div>Version / Engine: <strong>{db.mysql_version || '—'}</strong> / {db.engine || 'InnoDB'}</div>
            <div>TLS Active: <strong>{String(db.tls_active)}</strong> ({db.ssl_version || 'n/a'} / {db.ssl_cipher || 'n/a'})</div>
            <div>TLS CA Pinning Verified: <strong>{String(db.tls_ca_verified)}</strong> | SSL Required: <strong>{String(config?.database?.mysql_ssl_require)}</strong></div>
            <div>HTTPS Enforced: <strong>{String(config?.system?.force_https)}</strong> | Pool: {config?.database?.pool_size} (+{config?.database?.max_overflow} overflow)</div>
            <div>CORS Origins: <code>{(config?.system?.cors_origins || []).join(', ')}</code></div>
          </div>
        </div>

        <div className="card" style={{ padding: 16 }}>
          <div className="section-title" style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 10 }}>
            <HardDrive size={14} color="#34d399" /> Storage, Worker &amp; Imagery Providers
          </div>
          <div style={{ fontSize: 12, color: '#cbd5e1', lineHeight: 1.7 }}>
            <div>Storage Backend: <strong>{config?.storage?.backend}</strong> ({config?.storage?.s3_bucket || config?.storage?.data_dir})</div>
            <div>S3 Endpoint: <code>{config?.storage?.s3_endpoint_url || 'Local Disk'}</code> (Creds: {String(config?.storage?.has_s3_credentials)})</div>
            <div>Cache Limit / Retention: <strong>{config?.storage?.cache_max_size_mb} MB</strong> / <strong>{config?.storage?.asset_retention_days} days</strong></div>
            <div>Job Mode: <strong>{config?.worker?.job_execution_mode}</strong> (Poll: {config?.worker?.worker_poll_interval_seconds}s)</div>
            <div>Imagery Provider: <strong>{config?.geospatial?.satellite_provider_name}</strong></div>
            <div>Overpass: <code>{config?.geospatial?.overpass_api_url}</code></div>
            <div>HF LLM: <code>{config?.ml_and_llm?.hf_llm_model_id}</code> (HF_TOKEN: {String(config?.ml_and_llm?.has_hf_token)})</div>
          </div>
        </div>

        <div className="card" style={{ padding: 16 }}>
          <div className="section-title" style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 10 }}>
            <Activity size={14} color="#a78bfa" /> Live System Metrics &amp; Queue State
          </div>
          <div style={{ fontSize: 12, color: '#cbd5e1', lineHeight: 1.7 }}>
            <div>CV Model: <code>{config?.ml_and_llm?.hf_building_model_id}</code></div>
            <div>ONNX Loaded: <strong>{String(config?.ml_and_llm?.model_status?.onnx_loaded)}</strong> ({config?.ml_and_llm?.model_status?.execution_provider})</div>
            <div>HTTP Requests Logged: <strong>{metrics?.http?.total_requests ?? 0}</strong></div>
            <div>DB Pool Checked In / Out: <strong>{metrics?.db_pool?.checked_in ?? 0}</strong> / <strong>{metrics?.db_pool?.checked_out ?? 0}</strong></div>
            <div>Async Jobs: <code>{JSON.stringify(metrics?.async_jobs || {})}</code></div>
          </div>
          <div style={{ marginTop: 12 }}>
            <button type="button" className="btn btn-primary" onClick={handlePreloadModel} disabled={preloading}>
              <Cpu size={13} /> {preloading ? 'Loading ONNX Model...' : 'Preload ONNX Model'}
            </button>
          </div>
        </div>

        <form className="card" style={{ padding: 16, gridColumn: '1 / -1' }} onSubmit={handleSaveConfig}>
          <div className="section-title" style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 12 }}>
            <ShieldCheck size={14} color="#38bdf8" /> Master Pipeline &amp; Model Configuration Controls
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(190px, 1fr))', gap: 12 }}>
            <label style={{ fontSize: 11, color: '#94a3b8' }}>
              CV Probability Threshold
              <input
                type="number"
                step="0.0001"
                min={0.05}
                max={0.95}
                value={threshold}
                onChange={(e) => setThreshold(Number(e.target.value))}
                style={{ width: '100%', marginTop: 4 }}
              />
            </label>
            <label style={{ fontSize: 11, color: '#94a3b8' }}>
              Default Tile Zoom
              <input
                type="number"
                min={15}
                max={20}
                value={defaultZoom}
                onChange={(e) => setDefaultZoom(Number(e.target.value))}
                style={{ width: '100%', marginTop: 4 }}
              />
            </label>
            <label style={{ fontSize: 11, color: '#94a3b8' }}>
              Max AOI Area (km²)
              <input
                type="number"
                step="0.05"
                min={0.05}
                max={25}
                value={maxAoiSqKm}
                onChange={(e) => setMaxAoiSqKm(Number(e.target.value))}
                style={{ width: '100%', marginTop: 4 }}
              />
            </label>
            <label style={{ fontSize: 11, color: '#94a3b8' }}>
              Worker Timeout (sec)
              <input
                type="number"
                min={30}
                max={3600}
                value={workerTimeout}
                onChange={(e) => setWorkerTimeout(Number(e.target.value))}
                style={{ width: '100%', marginTop: 4 }}
              />
            </label>
            <label style={{ fontSize: 11, color: '#94a3b8' }}>
              Tile Cache TTL (sec)
              <input
                type="number"
                min={60}
                max={604800}
                value={tileTtl}
                onChange={(e) => setTileTtl(Number(e.target.value))}
                style={{ width: '100%', marginTop: 4 }}
              />
            </label>
            <label style={{ fontSize: 11, color: '#94a3b8' }}>
              ONNX Execution Provider
              <select
                value={onnxProvider}
                onChange={(e) => setOnnxProvider(e.target.value as any)}
                style={{ width: '100%', marginTop: 4 }}
              >
                <option value="auto">auto</option>
                <option value="cpu">cpu</option>
                <option value="coreml">coreml</option>
                <option value="cuda">cuda</option>
              </select>
            </label>
            <label style={{ fontSize: 11, color: '#94a3b8' }}>
              LLM Max New Tokens
              <input
                type="number"
                min={128}
                max={4096}
                value={llmMaxTokens}
                onChange={(e) => setLlmMaxTokens(Number(e.target.value))}
                style={{ width: '100%', marginTop: 4 }}
              />
            </label>
            <label style={{ fontSize: 11, color: '#94a3b8' }}>
              Satellite Provider Name
              <input
                type="text"
                value={satelliteLabel}
                onChange={(e) => setSatelliteLabel(e.target.value)}
                style={{ width: '100%', marginTop: 4 }}
              />
            </label>
            <label style={{ fontSize: 11, color: '#94a3b8' }}>
              Model Variant
              <select
                value={modelVariant}
                onChange={(e) => setModelVariant(e.target.value as 'pretrained' | 'finetuned')}
                style={{ width: '100%', marginTop: 4 }}
              >
                <option value="pretrained">HOTOSM DINOv3-S Pretrained</option>
                <option value="finetuned" disabled={!mlStatus?.model?.finetuned_onnx_available}>
                  Fine-Tuned Residual {mlStatus?.model?.finetuned_onnx_available ? '(Ready)' : '(Not Trained)'}
                </option>
              </select>
            </label>
            <label style={{ fontSize: 11, color: '#94a3b8' }}>
              3D Reconstruction Mode
              <select
                value={reconstructionMode}
                onChange={(e) => setReconstructionMode(e.target.value as 'lod2_roof_terrain' | 'footprint_extrusion')}
                style={{ width: '100%', marginTop: 4 }}
              >
                <option value="lod2_roof_terrain">LOD2 Roof + DEM Terrain</option>
                <option value="footprint_extrusion">Footprint Extrusion Only</option>
              </select>
            </label>
          </div>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 14 }}>
            <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, color: '#cbd5e1' }}>
              <input
                type="checkbox"
                checked={llmFallback}
                onChange={(e) => setLlmFallback(e.target.checked)}
              />
              Enable Local Deterministic LLM Reasoning Fallback (when HF_TOKEN absent)
            </label>
            <button type="submit" className="btn btn-primary" disabled={saving}>
              <Save size={13} /> {saving ? 'Saving...' : 'Apply Master Configuration'}
            </button>
          </div>
        </form>

        <div className="card" style={{ padding: 16 }}>
          <div className="section-title" style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 8 }}>
            <BarChart3 size={14} color="#38bdf8" /> VHR Held-Out Validation Benchmark
          </div>
          <div style={{ fontSize: 11, color: '#94a3b8', marginBottom: 10 }}>
            Evaluates held-out <code>validation</code> split of <code>hotosm/vhr-building-segmentation</code>.
          </div>
          <div style={{ display: 'flex', gap: 8, marginBottom: 10 }}>
            <button
              type="button"
              className="btn"
              style={{ flex: 1, fontSize: 11 }}
              onClick={() => handleRunBenchmark('pretrained')}
              disabled={evalRunning}
            >
              {evalRunning ? 'Running...' : 'Eval Pretrained'}
            </button>
            <button
              type="button"
              className="btn"
              style={{ flex: 1, fontSize: 11 }}
              onClick={() => handleRunBenchmark('finetuned')}
              disabled={evalRunning || !mlStatus?.model?.finetuned_onnx_available}
            >
              Eval Fine-Tuned
            </button>
          </div>
          {(evalResult || mlStatus?.latest_pretrained_eval) && (
            <div style={{ fontSize: 11, color: '#cbd5e1', lineHeight: 1.6 }}>
              {(() => {
                const ev = evalResult || mlStatus.latest_pretrained_eval;
                return (
                  <>
                    <div>
                      Variant: <strong>{ev.model_variant}</strong> ({ev.evaluated_samples} tiles)
                    </div>
                    <div>
                      Micro IoU: <strong>{ev.micro_metrics?.iou}</strong> · Dice: <strong>{ev.micro_metrics?.dice}</strong>
                    </div>
                    <div>
                      Prec: <strong>{ev.micro_metrics?.precision}</strong> · Rec:{' '}
                      <strong>{ev.micro_metrics?.recall}</strong> · Conf: <strong>{ev.micro_metrics?.mean_confidence}</strong>
                    </div>
                  </>
                );
              })()}
            </div>
          )}
        </div>

        <div className="card" style={{ padding: 16 }}>
          <div className="section-title" style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 8 }}>
            <Cpu size={14} color="#a78bfa" /> PyTorch MPS / CPU Fine-Tuning
          </div>
          <div style={{ display: 'flex', gap: 8, marginBottom: 10 }}>
            <label style={{ flex: 1, fontSize: 11, color: '#94a3b8' }}>
              Train Samples
              <input
                type="number"
                min={8}
                max={512}
                value={ftSamples}
                onChange={(e) => setFtSamples(Number(e.target.value))}
                style={{ width: '100%', marginTop: 4 }}
              />
            </label>
            <label style={{ flex: 1, fontSize: 11, color: '#94a3b8' }}>
              Epochs
              <input
                type="number"
                min={1}
                max={20}
                value={ftEpochs}
                onChange={(e) => setFtEpochs(Number(e.target.value))}
                style={{ width: '100%', marginTop: 4 }}
              />
            </label>
          </div>
          <button
            type="button"
            className="btn btn-primary"
            style={{ width: '100%' }}
            onClick={handleTriggerFinetune}
            disabled={ftRunning}
          >
            {ftRunning ? 'Training on MPS / CPU...' : 'Fine-Tune DINOv3-S on VHR + AOIs'}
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
                        Pretrained: IoU={fr.baseline_pretrained_metrics.iou}, Dice={fr.baseline_pretrained_metrics.dice}
                      </div>
                    )}
                    {fr.finetuned_metrics && (
                      <div>
                        Fine-Tuned: IoU={fr.finetuned_metrics.iou}, Dice={fr.finetuned_metrics.dice}
                      </div>
                    )}
                  </>
                );
              })()}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
