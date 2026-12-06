import { useState } from 'react';
import {
  Building2,
  Check,
  Compass,
  Crosshair,
  Edit3,
  MapPin,
  MousePointerClick,
  PenTool,
  Search,
  Square,
  Trash2,
} from 'lucide-react';
import { api } from '../api/client';
import type { GeocodeResult, GeoJSONPolygon } from '../types/geospatial';

export type DrawMode = 'static' | 'select' | 'polygon' | 'rectangle' | 'osm_pick' | 'edit_building';

interface CoordinateSearchPanelProps {
  onFlyTo: (lat: number, lon: number, zoom?: number) => void;
  drawMode: DrawMode;
  onDrawModeChange: (mode: DrawMode) => void;
  draftPolygon: GeoJSONPolygon | null;
  editingBuilding: { id: string; label: string } | null;
  onSaveDraftAoi: (
    name: string,
    source: 'user_drawn' | 'osm_selected' | 'coordinate_box',
    polygon: GeoJSONPolygon
  ) => Promise<void>;
  onSaveEditedBuilding: (buildingId: string, polygon: GeoJSONPolygon) => Promise<void>;
  onClearDraft: () => void;
  onCreateBoxFromCoords: (name: string, polygon: GeoJSONPolygon) => Promise<void>;
}

export function CoordinateSearchPanel({
  onFlyTo,
  drawMode,
  onDrawModeChange,
  draftPolygon,
  editingBuilding,
  onSaveDraftAoi,
  onSaveEditedBuilding,
  onClearDraft,
  onCreateBoxFromCoords,
}: CoordinateSearchPanelProps) {
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState<GeocodeResult[]>([]);
  const [searching, setSearching] = useState(false);

  const [latInput, setLatInput] = useState('37.4220');
  const [lonInput, setLonInput] = useState('-122.0841');
  const [dmsOrPair, setDmsOrPair] = useState('');
  const [coordError, setCoordError] = useState<string | null>(null);
  const [coordSuccess, setCoordSuccess] = useState<string | null>(null);

  const [aoiName, setAoiName] = useState('Complex Boundary 1');
  const [saving, setSaving] = useState(false);

  async function handlePlaceSearch(e: React.FormEvent) {
    e.preventDefault();
    if (searchQuery.trim().length < 2) return;
    setSearching(true);
    setCoordError(null);
    try {
      const res = await api.searchPlaces(searchQuery.trim());
      setSearchResults(res.results);
    } catch (err: any) {
      setCoordError(err.message || 'Search failed');
    } finally {
      setSearching(false);
    }
  }

  async function handleNavigateLatLon(createBox = false) {
    setCoordError(null);
    setCoordSuccess(null);
    const raw = dmsOrPair.trim() ? dmsOrPair.trim() : `${latInput.trim()}, ${lonInput.trim()}`;
    try {
      const validated = await api.validateCoords(raw, 110);
      setLatInput(String(validated.latitude));
      setLonInput(String(validated.longitude));
      setCoordSuccess(`Valid WGS84 (UTM EPSG:${validated.utm_epsg})`);
      onFlyTo(validated.latitude, validated.longitude, 18.2);
      if (createBox) {
        await onCreateBoxFromCoords(
          `AOI @ ${validated.latitude.toFixed(4)}, ${validated.longitude.toFixed(4)}`,
          validated.suggested_aoi_polygon
        );
      }
    } catch (err: any) {
      setCoordError(err.message || 'Invalid coordinates');
    }
  }

  async function handleSavePolygon() {
    if (!draftPolygon) return;
    setSaving(true);
    setCoordError(null);
    try {
      if (editingBuilding) {
        await onSaveEditedBuilding(editingBuilding.id, draftPolygon);
      } else {
        await onSaveDraftAoi(aoiName.trim() || 'Custom Boundary', 'user_drawn', draftPolygon);
      }
      onClearDraft();
    } catch (err: any) {
      setCoordError(err.message || 'Failed to save boundary');
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <div className="panel-section">
        <div className="panel-title">
          <span>Geographic Search</span>
          <Search size={13} />
        </div>
        <form onSubmit={handlePlaceSearch} className="field-row">
          <input
            className="input"
            placeholder="Search city, campus, address..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
          <button className="btn btn-primary" type="submit" disabled={searching}>
            {searching ? '...' : 'Go'}
          </button>
        </form>
        {searchResults.length > 0 && (
          <div className="search-dropdown">
            {searchResults.map((r, i) => (
              <div
                key={i}
                className="search-item"
                onClick={() => {
                  setLatInput(r.latitude.toFixed(6));
                  setLonInput(r.longitude.toFixed(6));
                  onFlyTo(r.latitude, r.longitude, 18.0);
                  setSearchResults([]);
                }}
              >
                <div style={{ fontWeight: 600 }}>{r.display_name.split(',')[0]}</div>
                <div style={{ fontSize: 11, color: '#94a3b8' }}>
                  {r.display_name} ({r.latitude.toFixed(4)}, {r.longitude.toFixed(4)})
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="panel-section">
        <div className="panel-title">
          <span>Coordinate Navigation (WGS84)</span>
          <Compass size={13} />
        </div>
        <div className="field-row">
          <div style={{ flex: 1 }}>
            <label style={{ fontSize: 10, color: '#94a3b8' }}>Latitude (-90..90)</label>
            <input
              className="input"
              value={latInput}
              onChange={(e) => {
                setLatInput(e.target.value);
                setDmsOrPair('');
              }}
              placeholder="e.g. 28.6139"
            />
          </div>
          <div style={{ flex: 1 }}>
            <label style={{ fontSize: 10, color: '#94a3b8' }}>Longitude (-180..180)</label>
            <input
              className="input"
              value={lonInput}
              onChange={(e) => {
                setLonInput(e.target.value);
                setDmsOrPair('');
              }}
              placeholder="e.g. 77.2090"
            />
          </div>
        </div>
        <div className="field-row">
          <input
            className="input"
            value={dmsOrPair}
            onChange={(e) => setDmsOrPair(e.target.value)}
            placeholder="Or paste DMS / pair: 48°51'30&quot;N 2°17'40&quot;E"
          />
        </div>
        {coordError && <div className="error-banner">{coordError}</div>}
        {coordSuccess && (
          <div style={{ fontSize: 11, color: '#34d399', marginBottom: 8 }}>{coordSuccess}</div>
        )}
        <div className="field-row" style={{ marginBottom: 0 }}>
          <button className="btn btn-primary" style={{ flex: 1 }} onClick={() => handleNavigateLatLon(false)}>
            <Crosshair size={13} /> Fly To Coords
          </button>
          <button className="btn" style={{ flex: 1 }} onClick={() => handleNavigateLatLon(true)}>
            <MapPin size={13} /> Fly + Box AOI
          </button>
        </div>
      </div>

      <div className="panel-section">
        <div className="panel-title">
          <span>Boundary &amp; Footprint Tools</span>
          <PenTool size={13} />
        </div>
        <div className="tool-grid" style={{ marginBottom: 8 }}>
          <button
            className={`btn ${drawMode === 'polygon' ? 'btn-active' : ''}`}
            onClick={() => onDrawModeChange(drawMode === 'polygon' ? 'static' : 'polygon')}
          >
            <PenTool size={13} /> Draw Polygon
          </button>
          <button
            className={`btn ${drawMode === 'rectangle' ? 'btn-active' : ''}`}
            onClick={() => onDrawModeChange(drawMode === 'rectangle' ? 'static' : 'rectangle')}
          >
            <Square size={13} /> Draw Box
          </button>
          <button
            className={`btn ${drawMode === 'select' ? 'btn-active' : ''}`}
            onClick={() => onDrawModeChange(drawMode === 'select' ? 'static' : 'select')}
          >
            <Edit3 size={13} /> Edit AOI
          </button>
          <button
            className={`btn ${drawMode === 'osm_pick' ? 'btn-active' : ''}`}
            onClick={() => onDrawModeChange(drawMode === 'osm_pick' ? 'static' : 'osm_pick')}
          >
            <MousePointerClick size={13} /> Pick Building
          </button>
          <button
            className={`btn ${drawMode === 'edit_building' ? 'btn-active' : ''}`}
            style={{ gridColumn: 'span 2' }}
            onClick={() => onDrawModeChange(drawMode === 'edit_building' ? 'static' : 'edit_building')}
          >
            <Building2 size={13} /> Edit Detected Building Footprint
          </button>
        </div>

        <div style={{ fontSize: 11, color: '#94a3b8', marginBottom: 8 }}>
          {drawMode === 'polygon' && 'Click map vertices to draw custom boundary; double-click to finish.'}
          {drawMode === 'rectangle' && 'Click two corners on the map to create a rectangular boundary.'}
          {drawMode === 'select' && 'Click your drawn boundary to drag vertices or move it.'}
          {drawMode === 'osm_pick' && 'Click any building on the map to fetch and select its OSM footprint.'}
          {drawMode === 'edit_building' && 'Click a detected building polygon on the map to edit its vertices in MySQL.'}
          {drawMode === 'static' && 'Choose a tool above or select an existing AOI below.'}
        </div>

        {draftPolygon && (
          <div className="card" style={{ borderColor: '#38bdf8' }}>
            <div style={{ fontSize: 11, fontWeight: 700, color: '#38bdf8', marginBottom: 6 }}>
              {editingBuilding ? `Editing Footprint: ${editingBuilding.label}` : 'Unsaved Boundary Ready'}
            </div>
            {!editingBuilding && (
              <input
                className="input"
                style={{ marginBottom: 8 }}
                value={aoiName}
                onChange={(e) => setAoiName(e.target.value)}
                placeholder="Boundary / Complex name"
              />
            )}
            <div className="field-row" style={{ marginBottom: 0 }}>
              <button className="btn btn-primary" style={{ flex: 1 }} onClick={handleSavePolygon} disabled={saving}>
                <Check size={13} /> {saving ? 'Saving...' : editingBuilding ? 'Save Building Edit' : 'Save AOI'}
              </button>
              <button className="btn btn-danger" onClick={onClearDraft}>
                <Trash2 size={13} />
              </button>
            </div>
          </div>
        )}
      </div>
    </>
  );
}
