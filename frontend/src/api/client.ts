import type {
  AOI,
  AnalysisRun,
  AsyncJobStatus,
  AuthTokenResponse,
  GeocodeResult,
  GeoJSONPolygon,
  Project,
  UserInfo,
} from '../types/geospatial';

export const API_BASE =
  (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/$/, '') ||
  'http://127.0.0.1:8000';

const TOKEN_STORAGE_KEY = 'geotwin_token';
let onUnauthorizedCb: (() => void) | null = null;
let masterActivationPromise: Promise<AuthTokenResponse> | null = null;

export function getAuthToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setAuthToken(token: string | null): void {
  try {
    if (token) {
      localStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      localStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // ignore storage quota errors
  }
}

export function setUnauthorizedHandler(cb: (() => void) | null): void {
  onUnauthorizedCb = cb;
}

export function resolveAssetUrl(pathOrUrl: string | null | undefined): string {
  if (!pathOrUrl) return '';
  if (pathOrUrl.startsWith('http://') || pathOrUrl.startsWith('https://')) {
    return pathOrUrl;
  }
  return `${API_BASE}${pathOrUrl}`;
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const token = getAuthToken();
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((options?.headers as Record<string, string> | undefined) || {}),
  };
  if (token && !headers.Authorization) {
    headers.Authorization = `Bearer ${token}`;
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });
  if (!res.ok) {
    if (res.status === 401 && !path.startsWith('/api/auth/')) {
      setAuthToken(null);
      onUnauthorizedCb?.();
    }
    let detail = `HTTP ${res.status}`;
    try {
      const errBody = await res.json();
      detail = errBody.detail || JSON.stringify(errBody);
    } catch {
      detail = await res.text();
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => request<any>('/api/health'),
  getMetrics: () => request<any>('/api/metrics'),
  getAdminConfig: () => request<any>('/api/admin/config'),
  updateAdminConfig: (payload: Record<string, any>) =>
    request<any>('/api/admin/config', { method: 'PATCH', body: JSON.stringify(payload) }),

  activateMasterSession: async (): Promise<AuthTokenResponse> => {
    if (!masterActivationPromise) {
      masterActivationPromise = request<AuthTokenResponse>('/api/auth/master-session', {
        method: 'POST',
      })
        .then((res) => {
          setAuthToken(res.access_token);
          return res;
        })
        .finally(() => {
          masterActivationPromise = null;
        });
    }
    return masterActivationPromise;
  },
  me: () => request<UserInfo>('/api/auth/me'),
  signAsset: (scope: string, resource: string, base_path: string, extra_params?: Record<string, string>) =>
    request<{ signed_url: string; expires_in_seconds: number }>('/api/files/sign', {
      method: 'POST',
      body: JSON.stringify({ scope, resource, base_path, extra_params }),
    }),

  listProjects: () => request<Project[]>('/api/projects'),
  createProject: (data: { name: string; description?: string; center_lat?: number; center_lon?: number }) =>
    request<Project>('/api/projects', { method: 'POST', body: JSON.stringify(data) }),
  deleteProject: (id: string) => request<{ deleted: boolean }>(`/api/projects/${id}`, { method: 'DELETE' }),

  listProjectAois: (projectId: string) => request<AOI[]>(`/api/projects/${projectId}/aois`),
  createAoi: (data: {
    project_id: string;
    name: string;
    source: 'user_drawn' | 'osm_selected' | 'coordinate_box';
    geometry: GeoJSONPolygon;
    notes?: string;
  }) => request<AOI>('/api/aois', { method: 'POST', body: JSON.stringify(data) }),
  updateAoi: (aoiId: string, data: { name?: string; geometry?: GeoJSONPolygon; notes?: string }) =>
    request<AOI>(`/api/aois/${aoiId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  deleteAoi: (aoiId: string) => request<{ deleted: boolean }>(`/api/aois/${aoiId}`, { method: 'DELETE' }),

  searchPlaces: (q: string) =>
    request<{ query: string; results: GeocodeResult[] }>(`/api/geo/search?q=${encodeURIComponent(q)}`),
  validateCoords: (raw_input: string, boxRadiusM = 120) =>
    request<{
      valid: boolean;
      latitude: number;
      longitude: number;
      utm_epsg: number;
      suggested_aoi_polygon: GeoJSONPolygon;
    }>(`/api/geo/validate-coords?box_radius_m=${boxRadiusM}`, {
      method: 'POST',
      body: JSON.stringify({ raw_input }),
    }),
  getOsmContextAtPoint: (lat: number, lon: number, radiusM = 100) =>
    request<any>(`/api/geo/osm-context?lat=${lat}&lon=${lon}&radius_m=${radiusM}`),

  runAnalysis: (
    aoiId: string,
    opts: {
      zoom_level: number;
      probability_threshold: number;
      model_variant?: 'pretrained' | 'finetuned';
      reconstruction_mode?: 'footprint_extrusion' | 'lod2_roof_terrain';
      include_llm_report: boolean;
      user_query?: string;
    }
  ) => request<AnalysisRun>(`/api/analysis/${aoiId}/run`, { method: 'POST', body: JSON.stringify(opts) }),

  runAnalysisAsync: (
    aoiId: string,
    opts: {
      zoom_level: number;
      probability_threshold: number;
      model_variant?: 'pretrained' | 'finetuned';
      reconstruction_mode?: 'footprint_extrusion' | 'lod2_roof_terrain';
      include_llm_report: boolean;
      user_query?: string;
    }
  ) =>
    request<{ job_id: string; status: string; aoi_id: string }>(`/api/analysis/${aoiId}/run-async`, {
      method: 'POST',
      body: JSON.stringify(opts),
    }),

  getJob: (jobId: string) => request<AsyncJobStatus>(`/api/jobs/${jobId}`),
  listJobs: () => request<AsyncJobStatus[]>('/api/jobs'),
  cancelJob: (jobId: string) =>
    request<{ job_id: string; status: string; cancel_requested: boolean }>(`/api/jobs/${jobId}/cancel`, {
      method: 'POST',
    }),
  retryJob: (jobId: string) =>
    request<{ job_id: string; status: string; retry_of: string }>(`/api/jobs/${jobId}/retry`, {
      method: 'POST',
    }),
  listAoiRuns: (aoiId: string) => request<AnalysisRun[]>(`/api/analysis/${aoiId}/runs`),
  getRun: (runId: string) => request<AnalysisRun>(`/api/analysis/runs/${runId}`),

  updateBuilding: (
    buildingId: string,
    data: { label?: string; geometry?: GeoJSONPolygon; height_m?: number; roof_shape?: string }
  ) => request<any>(`/api/buildings/${buildingId}`, { method: 'PATCH', body: JSON.stringify(data) }),

  queryLlm: (aoiId: string, analysisRunId: string | undefined, question: string) =>
    request<any>('/api/analysis/llm-query', {
      method: 'POST',
      body: JSON.stringify({ aoi_id: aoiId, analysis_run_id: analysisRunId, question }),
    }),

  getMlStatus: () => request<any>('/api/ml/status'),
  preloadModel: () => request<any>('/api/ml/load-model', { method: 'POST' }),
  evaluateModel: (modelVariant: 'pretrained' | 'finetuned', maxSamples = 16) =>
    request<any>(`/api/ml/evaluate?model_variant=${modelVariant}&max_samples=${maxSamples}`, {
      method: 'POST',
    }),
  runFinetuneAsync: (payload: {
    max_train_samples: number;
    max_val_samples: number;
    epochs: number;
    batch_size: number;
    learning_rate: number;
    include_project_aois: boolean;
    project_id?: string;
    export_onnx: boolean;
  }) => request<{ job_id: string; status: string }>('/api/ml/finetune-async', { method: 'POST', body: JSON.stringify(payload) }),
};
