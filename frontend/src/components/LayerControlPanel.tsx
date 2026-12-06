import { Compass, Layers } from 'lucide-react';
import type { MapLayerState } from '../types/geospatial';

interface LayerControlPanelProps {
  layers: MapLayerState;
  onChange: (next: MapLayerState) => void;
  onSetTilt: (pitch: number) => void;
  onResetNorth: () => void;
  hasMaskOverlay: boolean;
}

export function LayerControlPanel({
  layers,
  onChange,
  onSetTilt,
  onResetNorth,
  hasMaskOverlay,
}: LayerControlPanelProps) {
  const toggle = (key: keyof Omit<MapLayerState, 'basemap' | 'buildingColorMode' | 'overlayOpacity'>) => {
    onChange({ ...layers, [key]: !layers[key] });
  };

  return (
    <div className="floating-layer-card">
      <div className="panel-title" style={{ marginBottom: 8 }}>
        <span>Map Layers &amp; 3D</span>
        <Layers size={13} />
      </div>

      <div style={{ display: 'flex', gap: 4, marginBottom: 8 }}>
        {(['satellite', 'hybrid', 'streets'] as const).map((bm) => (
          <button
            key={bm}
            className={`btn ${layers.basemap === bm ? 'btn-active' : ''}`}
            style={{ flex: 1, padding: '5px 4px', fontSize: 11, textTransform: 'capitalize' }}
            onClick={() => onChange({ ...layers, basemap: bm })}
          >
            {bm}
          </button>
        ))}
      </div>

      <div style={{ display: 'flex', gap: 4, marginBottom: 8 }}>
        <button className="btn" style={{ flex: 1, fontSize: 11 }} onClick={() => onSetTilt(55)}>
          3D Tilt
        </button>
        <button className="btn" style={{ flex: 1, fontSize: 11 }} onClick={() => onSetTilt(0)}>
          Top-Down
        </button>
        <button className="btn" style={{ fontSize: 11 }} onClick={onResetNorth} title="Reset North">
          <Compass size={13} />
        </button>
      </div>

      <div style={{ marginBottom: 8 }}>
        <div style={{ fontSize: 10, color: '#94a3b8', marginBottom: 4 }}>Building Shading Mode</div>
        <div style={{ display: 'flex', gap: 4 }}>
          <button
            className={`btn ${layers.buildingColorMode === 'provenance' ? 'btn-active' : ''}`}
            style={{ flex: 1, fontSize: 10, padding: '4px 6px' }}
            onClick={() => onChange({ ...layers, buildingColorMode: 'provenance' })}
          >
            Provenance
          </button>
          <button
            className={`btn ${layers.buildingColorMode === 'confidence' ? 'btn-active' : ''}`}
            style={{ flex: 1, fontSize: 10, padding: '4px 6px' }}
            onClick={() => onChange({ ...layers, buildingColorMode: 'confidence' })}
          >
            CV Confidence
          </button>
        </div>
      </div>

      <label className="checkbox-row">
        <input type="checkbox" checked={layers.terrain3d} onChange={() => toggle('terrain3d')} />
        <span>3D DEM Terrain Elevation</span>
      </label>
      <label className="checkbox-row">
        <input type="checkbox" checked={layers.buildings3d} onChange={() => toggle('buildings3d')} />
        <span>3D Extruded Footprints</span>
      </label>
      {hasMaskOverlay && (
        <div style={{ marginBottom: 6 }}>
          <label className="checkbox-row">
            <input
              type="checkbox"
              checked={layers.showSegmentationOverlay}
              onChange={() => toggle('showSegmentationOverlay')}
            />
            <span>CV Segmentation Mask Overlay</span>
          </label>
          {layers.showSegmentationOverlay && (
            <input
              type="range"
              min="0.1"
              max="1"
              step="0.05"
              value={layers.overlayOpacity}
              onChange={(e) => onChange({ ...layers, overlayOpacity: Number(e.target.value) })}
              style={{ width: '100%', accentColor: '#38bdf8' }}
            />
          )}
        </div>
      )}
      <label className="checkbox-row">
        <input type="checkbox" checked={layers.showAois} onChange={() => toggle('showAois')} />
        <span>Project AOI Boundaries</span>
      </label>
      <label className="checkbox-row">
        <input
          type="checkbox"
          checked={layers.showDetectedBuildings}
          onChange={() => toggle('showDetectedBuildings')}
        />
        <span>CV + OSM Building Polygons</span>
      </label>
      <label className="checkbox-row">
        <input type="checkbox" checked={layers.showRoads} onChange={() => toggle('showRoads')} />
        <span>Documented Road Network</span>
      </label>
      <label className="checkbox-row">
        <input
          type="checkbox"
          checked={layers.showEntrancesUtilities}
          onChange={() => toggle('showEntrancesUtilities')}
        />
        <span>Entrances, Stairs &amp; Utilities</span>
      </label>
      <label className="checkbox-row" style={{ marginBottom: 0 }}>
        <input
          type="checkbox"
          checked={layers.showEvacuationRoutes}
          onChange={() => toggle('showEvacuationRoutes')}
        />
        <span>Evacuation Connectivity Links</span>
      </label>
    </div>
  );
}
