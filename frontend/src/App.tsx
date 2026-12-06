import { useEffect, useRef, useState } from 'react';
import { api } from './api/client';
import { AnalysisPanel } from './components/AnalysisPanel';
import { CoordinateSearchPanel, type DrawMode } from './components/CoordinateSearchPanel';
import { DigitalTwinViewer } from './components/DigitalTwinViewer';
import { ImageryViewerModal } from './components/ImageryViewerModal';
import { LayerControlPanel } from './components/LayerControlPanel';
import { MapCanvas, type MapCanvasHandle } from './components/MapCanvas';
import { ProjectPanel } from './components/ProjectPanel';
import { TopBar } from './components/TopBar';
import type { AOI, AnalysisRun, GeoJSONPolygon, MapLayerState, Project } from './types/geospatial';

export function App() {
  const mapRef = useRef<MapCanvasHandle | null>(null);

  const [health, setHealth] = useState<any>(null);
  const [activeView, setActiveView] = useState<'map' | 'imagery' | 'twin3d'>('map');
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

  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth(null));
    loadProjects();
  }, []);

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

  return (
    <div className="app-shell">
      <TopBar
        activeView={activeView}
        onViewChange={setActiveView}
        health={health}
        hasAnalysis={Boolean(activeRun)}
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

          {activeView === 'imagery' && activeRun && <ImageryViewerModal run={activeRun} />}
          {activeView === 'twin3d' && activeRun && <DigitalTwinViewer run={activeRun} />}
        </section>

        <AnalysisPanel
          selectedAoi={selectedAoi}
          activeRun={activeRun}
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
