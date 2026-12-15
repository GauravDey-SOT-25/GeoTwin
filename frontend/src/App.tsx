import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { api, getAuthToken, setAuthToken, setUnauthorizedHandler } from './api/client';
import { AnalysisPanel } from './components/AnalysisPanel';
import { CoordinateSearchPanel, type DrawMode } from './components/CoordinateSearchPanel';
import { LayerControlPanel } from './components/LayerControlPanel';
import { MapCanvas, type MapCanvasHandle } from './components/MapCanvas';
import { MasterAdminPanel } from './components/MasterAdminPanel';
import { ProjectPanel } from './components/ProjectPanel';
import { TopBar } from './components/TopBar';
import type { AOI, AnalysisRun, GeoJSONPolygon, MapLayerState, Project, UserInfo } from './types/geospatial';

const DigitalTwinViewer = lazy(() =>
  import('./components/DigitalTwinViewer').then((m) => ({ default: m.DigitalTwinViewer }))
);
const ImageryViewerModal = lazy(() =>
  import('./components/ImageryViewerModal').then((m) => ({ default: m.ImageryViewerModal }))
);

export function App() {
  const mapRef = useRef<MapCanvasHandle | null>(null);

  const [currentUser, setCurrentUser] = useState<UserInfo | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [activationError, setActivationError] = useState<string | null>(null);

  const [health, setHealth] = useState<any>(null);
  const [activeView, setActiveView] = useState<'map' | 'imagery' | 'twin3d' | 'admin'>('map');
  const [drawMode, setDrawMode] = useState<DrawMode>('static');
  const [draftPolygon, setDraftPolygon] = useState<GeoJSONPolygon | null>(null);
  const [editingBuilding, setEditingBuilding] = useState<{ id: string; label: string } | null>(null);

  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null);
  const [aois, setAois] = useState<AOI[]>([]);
  const [selectedAoi, setSelectedAoi] = useState<AOI | null>(null);
  const [activeRun, setActiveRun] = useState<AnalysisRun | null>(null);

  const [layers, setLayers] = useState<MapLayerState>({
    basemap: 'satellite',
    terrain3d: true,
    buildings3d: true,
    buildingColorMode: 'provenance',
    showSegmentationOverlay: false,
    overlayOpacity: 0.65,
    showAois: true,
    showDetectedBuildings: true,
    showRoads: true,
    showEntrancesUtilities: true,
    showEvacuationRoutes: true,
  });

  async function activateSystem() {
    setActivationError(null);
    setAuthChecked(false);
    try {
      const existingToken = getAuthToken();
      if (existingToken) {
        try {
          const user = await api.me();
          if (user.role === 'admin') {
            setCurrentUser(user);
            return;
          }
        } catch {
          setAuthToken(null);
        }
      }
      const res = await api.activateMasterSession();
      setCurrentUser(res.user);
    } catch (err: any) {
      setActivationError(err.message || 'Unable to activate GeoTwin backend system');
      setCurrentUser(null);
    } finally {
      setAuthChecked(true);
    }
  }

  useEffect(() => {
    setUnauthorizedHandler(() => {
      api
        .activateMasterSession()
        .then((res) => setCurrentUser(res.user))
        .catch(() => {
          setCurrentUser(null);
          setActivationError('Session renewal failed. Click below to re-activate.');
        });
    });
    api.health().then(setHealth).catch(() => setHealth(null));
    activateSystem();
    return () => setUnauthorizedHandler(null);
  }, []);

  useEffect(() => {
    if (currentUser) {
      loadProjects();
    } else {
      setProjects([]);
      setSelectedProjectId(null);
      setAois([]);
      setSelectedAoi(null);
      setActiveRun(null);
    }
  }, [currentUser]);

  async function loadProjects() {
    const list = await api.listProjects();
    if (list.length === 0) {
      const created = await api.createProject({
        name: 'Default Geospatial Workspace',
        description: 'Primary building digital twin investigation workspace',
        center_lat: 37.422,
        center_lon: -122.0841,
      });
      setProjects([created]);
      setSelectedProjectId(created.id);
    } else {
      setProjects(list);
      setSelectedProjectId((prev) => prev || list[0].id);
    }
  }

  useEffect(() => {
    if (!selectedProjectId) return;
    api.listProjectAois(selectedProjectId).then((list) => {
      setAois(list);
      if (list.length > 0) {
        handleSelectAoi(list[0]);
      } else {
        setSelectedAoi(null);
        setActiveRun(null);
      }
    });
  }, [selectedProjectId]);

  async function handleSelectAoi(aoi: AOI) {
    setSelectedAoi(aoi);
    mapRef.current?.flyTo(aoi.centroid_lat, aoi.centroid_lon, 18.2);
    try {
      const runs = await api.listAoiRuns(aoi.id);
      setActiveRun(runs[0] || null);
    } catch {
      setActiveRun(null);
    }
  }

  async function handleCreateProject(name: string) {
    const proj = await api.createProject({ name });
    setProjects((prev) => [proj, ...prev]);
    setSelectedProjectId(proj.id);
  }

  async function handleSaveAoi(
    name: string,
    source: 'user_drawn' | 'osm_selected' | 'coordinate_box',
    polygon: GeoJSONPolygon
  ) {
    if (!selectedProjectId) return;
    const created = await api.createAoi({
      project_id: selectedProjectId,
      name,
      source,
      geometry: polygon,
    });
    setAois((prev) => [created, ...prev]);
    setSelectedAoi(created);
    setActiveRun(null);
    setDrawMode('static');
    setEditingBuilding(null);
    mapRef.current?.clearDrawings();
    loadProjects();
  }

  async function handleSaveEditedBuilding(buildingId: string, polygon: GeoJSONPolygon) {
    await api.updateBuilding(buildingId, { geometry: polygon });
    if (activeRun) {
      const refreshed = await api.getRun(activeRun.id);
      setActiveRun(refreshed);
    }
    setDrawMode('static');
    setEditingBuilding(null);
    setDraftPolygon(null);
    mapRef.current?.clearDrawings();
  }

  async function handleDeleteAoi(aoiId: string) {
    await api.deleteAoi(aoiId);
    setAois((prev) => prev.filter((a) => a.id !== aoiId));
    if (selectedAoi?.id === aoiId) {
      setSelectedAoi(null);
      setActiveRun(null);
    }
    loadProjects();
  }

  if (!authChecked) {
    return (
      <div className="app-shell" style={{ alignItems: 'center', justifyContent: 'center', color: '#94a3b8' }}>
        Activating GeoTwin Master System...
      </div>
    );
  }

  if (!currentUser) {
    return (
      <div className="app-shell" style={{ alignItems: 'center', justifyContent: 'center', gap: 12, color: '#cbd5e1' }}>
        <div>{activationError || 'GeoTwin Master System is offline.'}</div>
        <button type="button" className="btn btn-primary" onClick={activateSystem}>
          Activate GeoTwin System
        </button>
      </div>
    );
  }

  return (
    <div className="app-shell">
      <TopBar
        activeView={activeView}
        onViewChange={setActiveView}
        health={health}
        hasAnalysis={Boolean(activeRun)}
        currentUser={currentUser}
      />

      <main className="workspace">
        <aside className="sidebar-left">
          <CoordinateSearchPanel
            onFlyTo={(lat, lon, zoom) => {
              setActiveView('map');
              mapRef.current?.flyTo(lat, lon, zoom);
            }}
            drawMode={drawMode}
            onDrawModeChange={(m) => {
              setActiveView('map');
              setDrawMode(m);
              if (m !== 'edit_building') {
                setEditingBuilding(null);
              }
            }}
            draftPolygon={draftPolygon}
            editingBuilding={editingBuilding}
            onSaveDraftAoi={handleSaveAoi}
            onSaveEditedBuilding={handleSaveEditedBuilding}
            onClearDraft={() => {
              setDraftPolygon(null);
              setEditingBuilding(null);
              mapRef.current?.clearDrawings();
            }}
            onCreateBoxFromCoords={(name, poly) => handleSaveAoi(name, 'coordinate_box', poly)}
          />

          <ProjectPanel
            projects={projects}
            selectedProjectId={selectedProjectId}
            onSelectProject={setSelectedProjectId}
            onCreateProject={handleCreateProject}
            aois={aois}
            selectedAoiId={selectedAoi?.id || null}
            onSelectAoi={handleSelectAoi}
            onDeleteAoi={handleDeleteAoi}
          />
        </aside>

        <section className="stage-center">
          <div style={{ width: '100%', height: '100%', display: activeView === 'map' ? 'block' : 'none' }}>
            <MapCanvas
              ref={mapRef}
              layers={layers}
              drawMode={drawMode}
              aois={aois}
              selectedAoiId={selectedAoi?.id || null}
              activeRun={activeRun}
              onDraftPolygonChange={setDraftPolygon}
              onStartBuildingEdit={(b, poly) => {
                setEditingBuilding(b);
                setDraftPolygon(poly);
              }}
              onOsmBuildingPicked={async (name, poly) => {
                await handleSaveAoi(name, 'osm_selected', poly);
              }}
              onSelectAoi={handleSelectAoi}
            />
            <LayerControlPanel
              layers={layers}
              onChange={setLayers}
              onSetTilt={(pitch) => mapRef.current?.setPitch(pitch)}
              onResetNorth={() => mapRef.current?.resetNorth()}
              hasMaskOverlay={Boolean(activeRun?.mask_preview_url)}
            />
          </div>

          {activeView === 'imagery' && activeRun && (
            <Suspense fallback={<div style={{ padding: 24, color: '#94a3b8' }}>Loading imagery inspector...</div>}>
              <ImageryViewerModal run={activeRun} />
            </Suspense>
          )}
          {activeView === 'twin3d' && activeRun && (
            <Suspense fallback={<div style={{ padding: 24, color: '#94a3b8' }}>Loading CesiumJS &amp; Three.js 3D viewer...</div>}>
              <DigitalTwinViewer run={activeRun} />
            </Suspense>
          )}
          {activeView === 'admin' && <MasterAdminPanel />}
        </section>

        <AnalysisPanel
          selectedAoi={selectedAoi}
          activeRun={activeRun}
          userRole={currentUser.role}
          onAnalysisComplete={(run) => {
            setActiveRun(run);
          }}
          onOpenTwin={() => setActiveView('twin3d')}
          onOpenImagery={() => setActiveView('imagery')}
        />
      </main>
    </div>
  );
}

export default App;
