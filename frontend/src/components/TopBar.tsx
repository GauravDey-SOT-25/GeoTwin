import { Box, Globe, Layers, Sliders } from 'lucide-react';

export type AppView = 'map' | 'twin3d' | 'admin';

interface TopBarProps {
  activeView: AppView;
  onViewChange: (view: AppView) => void;
  hasModel: boolean;
  isModeling?: boolean;
}

export function TopBar({ activeView, onViewChange, hasModel, isModeling }: TopBarProps) {
  return (
    <header className="topbar">
      <div className="brand">
        <div className="brand-badge">
          <Globe size={18} color="#38bdf8" />
        </div>
        <div>
          <h1>GeoTwin</h1>
          <span>3D Building &amp; Complex Modeling</span>
        </div>
      </div>

      <nav className="view-tabs" aria-label="Primary Views">
        <button
          className={`view-tab ${activeView === 'map' ? 'active' : ''}`}
          onClick={() => onViewChange('map')}
        >
          <Layers size={14} /> Map &amp; Area Selection
        </button>
        <button
          className={`view-tab ${activeView === 'twin3d' ? 'active' : ''}`}
          onClick={() => onViewChange('twin3d')}
          disabled={!hasModel}
          title={hasModel ? 'View interactive 3D visual model' : 'Select a building or boundary first'}
        >
          <Box size={14} /> 3D Visual Model
        </button>
        <button
          className={`view-tab ${activeView === 'admin' ? 'active' : ''}`}
          onClick={() => onViewChange('admin')}
        >
          <Sliders size={14} /> Master Admin
        </button>
      </nav>

      <div className="status-pills">
        <span className="pill ok">
          {isModeling ? 'Generating 3D Model...' : hasModel ? '3D Model Ready' : 'System Ready'}
        </span>
      </div>
    </header>
  );
}
