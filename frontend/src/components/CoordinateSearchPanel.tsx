import { useState } from 'react';
import {
  Box,
  Crosshair,
  Loader2,
  MapPin,
  MousePointer,
  Navigation,
  Pentagon,
  Play,
  RotateCcw,
  Search,
  Square,
  Trash2,
  XCircle,
} from 'lucide-react';

import { api } from '../api/client';
import type { AOI, AsyncJobStatus, GeoJSONPolygon, GeocodeResult } from '../types/geospatial';

export type DrawMode = 'static' | 'polygon' | 'rectangle' | 'select' | 'osm_pick' | 'edit_building';

interface CoordinateSearchPanelProps {
  drawMode: DrawMode;
  onDrawModeChange: (mode: DrawMode) => void;
  onFlyTo: (lat: number, lon: number, zoom?: number) => void;
  onDraftPolygonChange: (poly: GeoJSONPolygon | null, suggestedName?: string, source?: 'user_drawn' | 'osm_selected' | 'coordinate_box') => void;
  draftPolygon: GeoJSONPolygon | null;
  aoiName: string;
  onAoiNameChange: (name: string) => void;
  aois: AOI[];
  selectedAoi: AOI | null;
  onSelectAoi: (aoi: AOI) => void;
  onDeleteAoi: (aoiId: string) => Promise<void>;
  onCreate3DModel: (nameOverride?: string, polyOverride?: GeoJSONPolygon, sourceOverride?: 'user_drawn' | 'osm_selected' | 'coordinate_box') => Promise<void>;
  modeling: boolean;
  modelJob: AsyncJobStatus | null;
  modelError: string | null;
  onCancelJob: () => Promise<void>;
  onRetryJob: () => Promise<void>;
  hasActiveModel: boolean;
  onOpen3DModel: () => void;
}

export function CoordinateSearchPanel({
  drawMode,
  onDrawModeChange,
  onFlyTo,
  onDraftPolygonChange,
  draftPolygon,
  aoiName,
  onAoiNameChange,
  aois,
  selectedAoi,
  onSelectAoi,
  onDeleteAoi,
  onCreate3DModel,
  modeling,
  modelJob,
  modelError,
  onCancelJob,
  onRetryJob,
  hasActiveModel,
  onOpen3DModel,
}: CoordinateSearchPanelProps) {
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState<GeocodeResult[]>([]);
  const [searching, setSearching] = useState(false);

  const [latInput, setLatInput] = useState('37.422000');
  const [lonInput, setLonInput] = useState('-122.084100');
  const [coordError, setCoordError] = useState<string | null>(null);

  async function handleSearch(e: React.FormEvent) {
    e.preventDefault();
    if (!searchQuery.trim()) return;
    setSearching(true);
    setCoordError(null);
    try {
      const res = await api.searchPlaces(searchQuery.trim());
      setSearchResults(res.results);
      if (res.results.length === 0) {
        setCoordError('No matching locations found.');
      }
    } catch (err: any) {
      setCoordError(err.message || 'Search failed');
    } finally {
      setSearching(false);
    }
  }

  async function handleNavigate(createBoundary: boolean) {
    setCoordError(null);
    const raw = `${latInput.trim()}, ${lonInput.trim()}`;
    try {
      const res = await api.validateCoords(raw, 75);
      onFlyTo(res.latitude, res.longitude, 18.2);
      if (createBoundary) {
        onDraftPolygonChange(
          res.suggested_aoi_polygon,
          `Building Area (${res.latitude.toFixed(4)}, ${res.longitude.toFixed(4)})`,
          'coordinate_box'
        );
      }
    } catch (err: any) {
      setCoordError(err.message || 'Invalid latitude or longitude coordinates');
    }
  }

  async function handleSelectSearchResult(r: GeocodeResult) {
    setSearchResults([]);
    setLatInput(r.latitude.toFixed(6));
    setLonInput(r.longitude.toFixed(6));
    const shortName = r.display_name.split(',')[0].trim();
    onAoiNameChange(shortName);
    onFlyTo(r.latitude, r.longitude, 18.2);
    try {
      const res = await api.validateCoords(`${r.latitude}, ${r.longitude}`, 75);
      onDraftPolygonChange(res.suggested_aoi_polygon, shortName, 'coordinate_box');
    } catch {
      // Flying to location still works even if suggested polygon validation fails
    }
  }

  const activeBoundaryName = draftPolygon ? aoiName : selectedAoi?.name || aoiName;
  const canCreateModel = Boolean(draftPolygon || selectedAoi);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {/* 1. Location Search Bar */}
      <div className="panel-section">
        <h2 className="panel-title">Find Building or Location</h2>
        <form onSubmit={handleSearch} className="field-row">
          <input
            className="input"
            placeholder="Search building, apartment, address..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
          <button type="submit" className="btn btn-primary" disabled={searching} aria-label="Search location">
            <Search size={14} />
          </button>
        </form>

        {searchResults.length > 0 && (
          <div style={{ maxHeight: 145, overflowY: 'auto', marginBottom: 8 }}>
            {searchResults.map((r, idx) => (
              <div
                key={idx}
                className="card"
                style={{ cursor: 'pointer', padding: '7px 10px', marginBottom: 5 }}
                onClick={() => handleSelectSearchResult(r)}
              >
                <div style={{ fontSize: 12, fontWeight: 600 }}>{r.display_name.split(',')[0]}</div>
                <div style={{ fontSize: 10, color: '#94a3b8' }}>
                  {r.display_name} ({r.latitude.toFixed(4)}, {r.longitude.toFixed(4)})
                </div>
              </div>
            ))}
          </div>
        )}

        {/* 2. Latitude & Longitude Navigation */}
        <div className="field-row" style={{ marginTop: 4 }}>
          <div style={{ flex: 1 }}>
            <label style={{ fontSize: 10, color: '#94a3b8' }}>Latitude</label>
            <input
              className="input"
              aria-label="Latitude"
              value={latInput}
              onChange={(e) => setLatInput(e.target.value)}
              placeholder="e.g. 37.4220"
            />
          </div>
          <div style={{ flex: 1 }}>
            <label style={{ fontSize: 10, color: '#94a3b8' }}>Longitude</label>
            <input
              className="input"
              aria-label="Longitude"
              value={lonInput}
              onChange={(e) => setLonInput(e.target.value)}
              placeholder="e.g. -122.0841"
            />
          </div>
        </div>
        <div className="field-row" style={{ marginBottom: 0 }}>
          <button type="button" className="btn" style={{ flex: 1 }} onClick={() => handleNavigate(false)}>
            <Navigation size={13} /> Go to Coords
          </button>
          <button type="button" className="btn" style={{ flex: 1 }} onClick={() => handleNavigate(true)}>
            <Box size={13} /> Go &amp; Select Area
          </button>
        </div>
        {coordError && <div className="error-banner">{coordError}</div>}
      </div>

      {/* 3. Building Selection & Custom Boundary Tools */}
      <div className="panel-section">
        <h2 className="panel-title">Select Building or Boundary</h2>
        <div className="tool-grid" style={{ marginBottom: 10 }}>
          <button
            type="button"
            className={`btn ${drawMode === 'static' ? 'btn-active' : ''}`}
            onClick={() => onDrawModeChange('static')}
          >
            <MousePointer size={13} /> Move Map
          </button>
          <button
            type="button"
            className={`btn ${drawMode === 'osm_pick' ? 'btn-active' : ''}`}
            onClick={() => onDrawModeChange('osm_pick')}
            title="Click any building or apartment complex directly on the map"
          >
            <Crosshair size={13} /> Click Building
          </button>
          <button
            type="button"
            className={`btn ${drawMode === 'polygon' ? 'btn-active' : ''}`}
            onClick={() => onDrawModeChange('polygon')}
            title="Click points on the map to outline your building complex"
          >
            <Pentagon size={13} /> Draw Boundary
          </button>
          <button
            type="button"
            className={`btn ${drawMode === 'rectangle' ? 'btn-active' : ''}`}
            onClick={() => onDrawModeChange('rectangle')}
            title="Drag a box around the desired building area"
          >
            <Square size={13} /> Draw Box
          </button>
        </div>

        {/* Active Boundary -> Make 3D Visual Model */}
        {canCreateModel && (
          <div className="card selected" style={{ marginBottom: 0 }}>
            <div style={{ fontSize: 11, color: '#38bdf8', fontWeight: 700, marginBottom: 6 }}>
              {draftPolygon ? 'Boundary Ready for 3D Modeling' : 'Selected Building Area'}
            </div>
            <input
              className="input"
              style={{ marginBottom: 8 }}
              value={activeBoundaryName}
              onChange={(e) => onAoiNameChange(e.target.value)}
              placeholder="Name this building or complex..."
              disabled={modeling}
            />
            {selectedAoi && !draftPolygon && (
              <div style={{ fontSize: 10, color: '#94a3b8', marginBottom: 8 }}>
                Area: {Math.round(selectedAoi.area_sqm)} m² · {selectedAoi.centroid_lat.toFixed(5)},{' '}
                {selectedAoi.centroid_lon.toFixed(5)}
              </div>
            )}

            <div className="field-row" style={{ marginBottom: 0 }}>
              <button
                type="button"
                className="btn btn-primary"
                style={{ flex: 1 }}
                disabled={modeling}
                onClick={() => onCreate3DModel()}
              >
                {modeling ? (
                  <>
                    <Loader2 size={14} className="spin" /> Creating 3D Model...
                  </>
                ) : (
                  <>
                    <Play size={14} /> Create 3D Visual Model
                  </>
                )}
              </button>
              {draftPolygon && !modeling && (
                <button
                  type="button"
                  className="btn btn-danger"
                  onClick={() => onDraftPolygonChange(null)}
                  title="Clear draft boundary"
                >
                  Clear
                </button>
              )}
            </div>

            {hasActiveModel && !draftPolygon && !modeling && (
              <button
                type="button"
                className="btn"
                style={{ width: '100%', marginTop: 6 }}
                onClick={onOpen3DModel}
              >
                <Box size={13} /> Open Existing 3D Model
              </button>
            )}
          </div>
        )}

        {!canCreateModel && (
          <div style={{ fontSize: 11, color: '#94a3b8', lineHeight: 1.45 }}>
            Search a place, enter coordinates, click a building directly on the map, or draw a custom boundary around a complex to create its 3D model.
          </div>
        )}

        {modeling && modelJob && (
          <div className="card" style={{ marginTop: 10, marginBottom: 0 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, marginBottom: 4 }}>
              <span>{modelJob.message || 'Building 3D visual model...'}</span>
              <strong>{modelJob.progress_pct}%</strong>
            </div>
            <div style={{ height: 6, borderRadius: 99, background: '#1e293b', overflow: 'hidden', marginBottom: 8 }}>
              <div
                style={{
                  width: `${Math.max(8, modelJob.progress_pct)}%`,
                  height: '100%',
                  background: '#38bdf8',
                  transition: 'width 0.25s ease',
                }}
              />
            </div>
            <button type="button" className="btn btn-danger" style={{ width: '100%', fontSize: 11 }} onClick={onCancelJob}>
              <XCircle size={12} /> Cancel
            </button>
          </div>
        )}

        {modelError && (
          <div className="error-banner" style={{ marginTop: 8 }}>
            <div>{modelError}</div>
            {modelJob?.status === 'failed' && (
              <button type="button" className="btn" style={{ marginTop: 6, width: '100%', fontSize: 11 }} onClick={onRetryJob}>
                <RotateCcw size={12} /> Retry 3D Model
              </button>
            )}
          </div>
        )}
      </div>

      {/* 4. Saved Building Areas */}
      <div className="panel-section" style={{ borderBottom: 'none', flex: 1, overflowY: 'auto' }}>
        <h2 className="panel-title">Saved Buildings &amp; Areas ({aois.length})</h2>
        {aois.length === 0 ? (
          <div style={{ fontSize: 11, color: '#64748b' }}>No saved building areas yet.</div>
        ) : (
          aois.map((aoi) => (
            <div
              key={aoi.id}
              className={`card ${selectedAoi?.id === aoi.id ? 'selected' : ''}`}
              style={{ cursor: 'pointer', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}
              onClick={() => onSelectAoi(aoi)}
            >
              <div style={{ minWidth: 0 }}>
                <div style={{ fontWeight: 600, fontSize: 12, display: 'flex', alignItems: 'center', gap: 5 }}>
                  <MapPin size={12} color="#38bdf8" />
                  <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{aoi.name}</span>
                </div>
                <div style={{ fontSize: 10, color: '#94a3b8' }}>
                  {Math.round(aoi.area_sqm)} m² · {aoi.centroid_lat.toFixed(4)}, {aoi.centroid_lon.toFixed(4)}
                </div>
              </div>
              <button
                type="button"
                className="btn btn-danger"
                style={{ padding: '4px 7px' }}
                title="Delete area"
                onClick={(e) => {
                  e.stopPropagation();
                  onDeleteAoi(aoi.id);
                }}
              >
                <Trash2 size={12} />
              </button>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
