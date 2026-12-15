import { Box, Cpu, Globe, Image as ImageIcon, Layers, ShieldCheck, Sliders } from 'lucide-react';
import type { UserInfo } from '../types/geospatial';

interface TopBarProps {
  activeView: 'map' | 'imagery' | 'twin3d' | 'admin';
  onViewChange: (view: 'map' | 'imagery' | 'twin3d' | 'admin') => void;
  health: any;
  hasAnalysis: boolean;
  currentUser: UserInfo | null;
}

export function TopBar({
  activeView,
  onViewChange,
  health,
  hasAnalysis,
  currentUser,
}: TopBarProps) {
  const dbOk = health?.database?.status === 'connected';
  const mpsOk = health?.apple_silicon?.mps_available;

  return (
    <header className="topbar">
      <div className="brand">
        <span className="brand-badge">
          <Globe size={16} />
        </span>
        <div>
          <div>GeoTwin 3D</div>
          <div style={{ fontSize: 10, color: '#94a3b8', fontWeight: 500 }}>
            Geospatial Intelligence &amp; Building Digital Twin
          </div>
        </div>
      </div>

      <div className="view-switcher" role="tablist">
        <button
          className={`view-tab ${activeView === 'map' ? 'active' : ''}`}
          onClick={() => onViewChange('map')}
        >
          <Layers size={14} /> Interactive Map
        </button>
        <button
          className={`view-tab ${activeView === 'imagery' ? 'active' : ''}`}
          onClick={() => onViewChange('imagery')}
          disabled={!hasAnalysis}
          title={hasAnalysis ? 'Inspect satellite mosaic and segmentation masks' : 'Run an AOI analysis first'}
        >
          <ImageIcon size={14} /> Satellite &amp; CV Masks
        </button>
        <button
          className={`view-tab ${activeView === 'twin3d' ? 'active' : ''}`}
          onClick={() => onViewChange('twin3d')}
          disabled={!hasAnalysis}
          title={hasAnalysis ? 'Open CesiumJS 3D Digital Twin' : 'Run an AOI analysis first'}
        >
          <Box size={14} /> 3D Digital Twin
        </button>
        <button
          className={`view-tab ${activeView === 'admin' ? 'active' : ''}`}
          onClick={() => onViewChange('admin')}
          title="Open Master Admin Configuration & System Control Panel"
        >
          <Sliders size={14} /> Master Admin
        </button>
      </div>

      <div className="status-pills">
        <span className={`pill ${dbOk ? 'ok' : 'warn'}`}>
          MySQL InnoDB: {dbOk ? 'Connected' : 'Checking'}
        </span>
        <span className={`pill ${mpsOk ? 'ok' : ''}`}>
          <Cpu size={12} /> {mpsOk ? 'Apple MPS Ready' : 'CPU / ONNX'}
        </span>
        <span
          className="pill ok"
          title={currentUser ? `${currentUser.full_name} (${currentUser.email})` : 'Master System Operator'}
        >
          <ShieldCheck size={12} /> Master Admin: Active
        </span>
      </div>
    </header>
  );
}
