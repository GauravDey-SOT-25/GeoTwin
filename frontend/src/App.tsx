import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { ArrowLeft } from 'lucide-react';

import { api } from './api/client';
import { CoordinateSearchPanel, type DrawMode } from './components/CoordinateSearchPanel';
import { LayerControlPanel } from './components/LayerControlPanel';
import { MapCanvas, type MapCanvasHandle } from './components/MapCanvas';
import { getMasterPipelinePrefs, MasterAdminPanel } from './components/MasterAdminPanel';
import { TopBar, type AppView } from './components/TopBar';
import type { AOI, AnalysisRun, AsyncJobStatus, GeoJSONPolygon, MapLayerState, Project } from './types/geospatial';

const DigitalTwinViewer = lazy(() =>
  import('./components/DigitalTwinViewer').then((m) => ({ default: m.DigitalTwinViewer }))
);

export default function App() {
  const mapRef = useRef<MapCanvasHandle | null>(null);

  const [activeView, setActiveView] = useState<AppView>('map');
  const [systemReady, setSystemReady] = useState<boolean>(false);
  const [activationError, setActivationError] = useState<string | null>(null);

  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string>('');
  const [aois, setAois] = useState<AOI[]>([]);
  const [selectedAoi, setSelectedAoi] = useState<AOI | null>(null);

  const [drawMode, setDrawMode] = useState<DrawMode>('static');
  const [draftPolygon, setDraftPolygon] = useState<GeoJSONPolygon | null>(null);
  const [draftSource, setDraftSource] = useState<'user_drawn' | 'osm_selected' | 'coordinate_box'>('user_drawn');
  const [aoiName, setAoiName] = useState<string>('Selected Building');
  const [activeRun, setActiveRun] = useState<AnalysisRun | null>(null);

  const [modeling, setModeling] = useState(false);
  const [modelJob, setModelJob] = useState<AsyncJobStatus | null>(null);
  const [modelError, setModelError] = useState<string | null>(null);

  const [layers, setLayers] = useState<MapLayerState>({
    basemap: 'hybrid',
    terrain3d: true,
    buildings3d: true,
    buildingColorMode: 'provenance',
    showSegmentationOverlay: false,
    overlayOpacity: 0.55,
    showAois: true,
    showDetectedBuildings: true,
    showRoads: false,
    showEntrancesUtilities: false,
    showEvacuationRoutes: false,
  });

  async function loadProjects() {
    let list = await api.listProjects();
    if (list.length === 0) {
      const created = await api.createProject({
        name: 'Default Geospatial Workspace',
        description: 'Single-operator 3D building modeling workspace',
        center_lat: 37.422,
        center_lon: -122.0841,
      });
      list = [created];
    }
    setProjects(list);
    setSelectedProjectId((prev) => prev || list[0].id);
  }

  async function activateSystem() {
    setActivationError(null);
    try {
      await api.activateMasterSession();
      setSystemReady(true);
      await loadProjects();
    } catch (err: any) {
      setActivationError(err?.message || 'Unable to connect to GeoTwin backend');
    }
  }

  useEffect(() => {
    activateSystem();
  }, []);

  useEffect(() => {
    if (!selectedProjectId || !systemReady) {
      setAois([]);
      return;
    }
    api
      .listProjectAois(selectedProjectId)
      .then((list) => {
        setAois(list);
        if (list.length > 0 && !selectedAoi) {
          setSelectedAoi(list[0]);
          api
            .listAoiRuns(list[0].id)
            .then((runs) => {
              if (runs.length > 0) setActiveRun(runs[0]);
            })
            .catch(() => {});
        }
      })
      .catch(() => {});
  }, [selectedProjectId, systemReady]);

  async function pollJobUntilDone(jobId: string): Promise<AsyncJobStatus> {
    while (true) {
      const job = await api.getJob(jobId);
      setModelJob(job);
      if (job.status === 'completed' || job.status === 'failed' || job.status === 'cancelled') {
        return job;
      }
      await new Promise((resolve) => setTimeout(resolve, 1400));
    }
  }

  async function run3DModelPipeline(targetAoi: AOI) {
    setModeling(true);
    setModelError(null);
    try {
      let zoomLevel = 18;
      let probThreshold = 0.4371;
      try {
        const cfg = await api.getAdminConfig();
        zoomLevel = cfg?.geospatial?.default_tile_zoom ?? 18;
        probThreshold = cfg?.ml_and_llm?.cv_probability_threshold ?? 0.4371;
      } catch {
        // Fallback to safe defaults if config lookup is unavailable
      }
      const prefs = getMasterPipelinePrefs();
      const queued = await api.runAnalysisAsync(targetAoi.id, {
        zoom_level: zoomLevel,
        probability_threshold: probThreshold,
        model_variant: prefs.modelVariant,
        reconstruction_mode: prefs.reconstructionMode,
        include_llm_report: true,
      });
      setModelJob({
        job_id: queued.job_id,
        job_type: 'aoi_analysis',
        target_id: targetAoi.id,
        status: 'queued',
        stage: 'queued',
        progress_pct: 5,
        message: 'Queued 3D visual model generation...',
        cancel_requested: false,
        result: null,
        error: null,
      });
      const finalJob = await pollJobUntilDone(queued.job_id);
      if (finalJob.status === 'cancelled') {
        setModelError('3D model generation was cancelled.');
        return;
      }
      if (finalJob.status === 'failed') {
        throw new Error(finalJob.message || finalJob.error || '3D model generation failed');
      }
      const run = finalJob.result as AnalysisRun;
      setActiveRun(run);
      setActiveView('twin3d');
    } catch (err: any) {
      setModelError(err?.message || 'Unable to generate 3D visual model');
    } finally {
      setModeling(false);
    }
  }

  async function handleCreate3DModel(
    nameOverride?: string,
    polyOverride?: GeoJSONPolygon,
    sourceOverride?: 'user_drawn' | 'osm_selected' | 'coordinate_box'
  ) {
    setModelError(null);
    const polyToSave = polyOverride || draftPolygon;

    if (polyToSave) {
      let projectId = selectedProjectId || projects[0]?.id;
      if (!projectId) {
        await loadProjects();
        return;
      }
      const cleanName = (nameOverride || aoiName || 'Selected Building').trim();
      const created = await api.createAoi({
        project_id: projectId,
        name: cleanName,
        source: sourceOverride || draftSource,
        geometry: polyToSave,
      });
      setAois((prev) => [created, ...prev]);
      setSelectedAoi(created);
      setDraftPolygon(null);
      setDrawMode('static');
      mapRef.current?.clearDrawings();
      mapRef.current?.flyTo(created.centroid_lat, created.centroid_lon, 18.2);
      await run3DModelPipeline(created);
      return;
    }

    if (selectedAoi) {
      await run3DModelPipeline(selectedAoi);
    }
  }

  async function handleCancelJob() {
    if (!modelJob?.job_id) return;
    try {
      await api.cancelJob(modelJob.job_id);
      setModelJob((prev) => (prev ? { ...prev, cancel_requested: true, message: 'Cancelling...' } : prev));
    } catch (err: any) {
      setModelError(err?.message || 'Failed to cancel job');
    }
  }

  async function handleRetryJob() {
    if (!modelJob?.job_id) return;
    setModeling(true);
    setModelError(null);
    try {
      const retried = await api.retryJob(modelJob.job_id);
      const finalJob = await pollJobUntilDone(retried.job_id);
      if (finalJob.status === 'failed') {
        throw new Error(finalJob.message || finalJob.error || 'Retry failed');
      }
      if (finalJob.status === 'completed') {
        setActiveRun(finalJob.result as AnalysisRun);
        setActiveView('twin3d');
      }
    } catch (err: any) {
      setModelError(err?.message || 'Retry failed');
    } finally {
      setModeling(false);
    }
  }

  async function handleDeleteAoi(aoiId: string) {
    await api.deleteAoi(aoiId);
    setAois((prev) => prev.filter((a) => a.id !== aoiId));
    if (selectedAoi?.id === aoiId) {
      setSelectedAoi(null);
      setActiveRun(null);
    }
  }

  function handleSelectAoi(aoi: AOI) {
    setSelectedAoi(aoi);
    setDraftPolygon(null);
    setAoiName(aoi.name);
    mapRef.current?.flyTo(aoi.centroid_lat, aoi.centroid_lon, 18);
    api
      .listAoiRuns(aoi.id)
      .then((runs) => {
        setActiveRun(runs.length > 0 ? runs[0] : null);
      })
      .catch(() => setActiveRun(null));
  }

  if (!systemReady) {
    return (
      <div
        style={{
          height: '100vh',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          background: '#050811',
          color: '#e2e8f0',
          padding: 24,
        }}
      >
        <div className="card" style={{ maxWidth: 420, padding: 24, textAlign: 'center' }}>
          <h2 style={{ margin: '0 0 8px 0', fontSize: 18 }}>GeoTwin 3D Building Studio</h2>
          {activationError ? (
            <>
              <div className="error-banner" style={{ marginBottom: 14 }}>
                {activationError}
              </div>
              <button className="btn btn-primary" onClick={activateSystem}>
                Retry Connection
              </button>
            </>
          ) : (
            <div style={{ fontSize: 13, color: '#94a3b8' }}>Starting GeoTwin workspace...</div>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="app-shell">
      <TopBar
        activeView={activeView}
        onViewChange={setActiveView}
        hasModel={Boolean(activeRun)}
        isModeling={modeling}
      />

      <main className="workspace">
        {activeView === 'map' && (
          <aside className="sidebar-left">
            <CoordinateSearchPanel
              drawMode={drawMode}
              onDrawModeChange={setDrawMode}
              onFlyTo={(lat, lon, z) => mapRef.current?.flyTo(lat, lon, z)}
              onDraftPolygonChange={(poly, suggestedName, src) => {
                setDraftPolygon(poly);
                if (suggestedName) setAoiName(suggestedName);
                if (src) setDraftSource(src);
                if (!poly) mapRef.current?.clearDrawings();
              }}
              draftPolygon={draftPolygon}
              aoiName={aoiName}
              onAoiNameChange={setAoiName}
              aois={aois}
              selectedAoi={selectedAoi}
              onSelectAoi={handleSelectAoi}
              onDeleteAoi={handleDeleteAoi}
              onCreate3DModel={handleCreate3DModel}
              modeling={modeling}
              modelJob={modelJob}
              modelError={modelError}
              onCancelJob={handleCancelJob}
              onRetryJob={handleRetryJob}
              hasActiveModel={Boolean(activeRun)}
              onOpen3DModel={() => setActiveView('twin3d')}
            />
          </aside>
        )}

        <section className="stage-center">
          <div style={{ width: '100%', height: '100%', display: activeView === 'map' ? 'block' : 'none' }}>
            <MapCanvas
              ref={mapRef}
              layers={layers}
              drawMode={drawMode}
              aois={aois}
              selectedAoiId={selectedAoi?.id || null}
              draftPolygon={draftPolygon}
              activeRun={activeRun}
              onDraftPolygonChange={(poly) => {
                setDraftPolygon(poly);
                if (poly) setDraftSource('user_drawn');
              }}
              onStartBuildingEdit={(_b, poly) => {
                if (poly) {
                  setDraftPolygon(poly);
                  setDraftSource('user_drawn');
                }
              }}
              onOsmBuildingPicked={(name, poly) => {
                setDraftPolygon(poly);
                setDraftSource('osm_selected');
                setAoiName(name);
                setDrawMode('static');
                void handleCreate3DModel(name, poly, 'osm_selected');
              }}
              onSelectAoi={handleSelectAoi}
            />
            <LayerControlPanel
              layers={layers}
              onChange={setLayers}
              onResetNorth={() => mapRef.current?.resetNorth()}
              onTilt3D={() => mapRef.current?.setPitch(55)}
              onTopDown={() => mapRef.current?.setPitch(0)}
            />
          </div>

          {activeView === 'twin3d' && activeRun && (
            <div style={{ width: '100%', height: '100%', position: 'relative' }}>
              <button
                type="button"
                className="btn"
                onClick={() => setActiveView('map')}
                style={{
                  position: 'absolute',
                  top: 14,
                  right: 16,
                  zIndex: 20,
                  background: 'rgba(15, 23, 42, 0.92)',
                }}
              >
                <ArrowLeft size={14} /> Back to Map
              </button>
              <Suspense fallback={<div style={{ padding: 24, color: '#94a3b8' }}>Loading 3D Visual Model...</div>}>
                <DigitalTwinViewer run={activeRun} />
              </Suspense>
            </div>
          )}

          {activeView === 'admin' && <MasterAdminPanel />}
        </section>
      </main>
    </div>
  );
}
