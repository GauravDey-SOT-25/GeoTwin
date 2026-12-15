import { useEffect, useState, type FormEvent } from 'react';
import { Activity, Cpu, Database, HardDrive, RefreshCw, Save, ShieldCheck, Sliders } from 'lucide-react';

import { api } from '../api/client';

export function MasterAdminPanel() {
  const [config, setConfig] = useState<any>(null);
  const [metrics, setMetrics] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [preloading, setPreloading] = useState(false);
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
      const [cfg, met] = await Promise.all([api.getAdminConfig(), api.getMetrics()]);
      setConfig(cfg);
      setMetrics(met);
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
      setConfig(updated);
      syncForm(updated);
      setNotice('Master Admin runtime configuration saved.');
    } catch (err: any) {
      setError(err.message || 'Failed to save configuration');
    } finally {
      setSaving(false);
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
      </div>
    </div>
  );
}
