import { useState } from 'react';
import { FolderPlus, MapPin, Trash2 } from 'lucide-react';
import type { AOI, Project } from '../types/geospatial';

interface ProjectPanelProps {
  projects: Project[];
  selectedProjectId: string | null;
  onSelectProject: (id: string) => void;
  onCreateProject: (name: string) => Promise<void>;
  aois: AOI[];
  selectedAoiId: string | null;
  onSelectAoi: (aoi: AOI) => void;
  onDeleteAoi: (aoiId: string) => Promise<void>;
}

export function ProjectPanel({
  projects,
  selectedProjectId,
  onSelectProject,
  onCreateProject,
  aois,
  selectedAoiId,
  onSelectAoi,
  onDeleteAoi,
}: ProjectPanelProps) {
  const [newProjName, setNewProjName] = useState('');
  const [creating, setCreating] = useState(false);

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    if (!newProjName.trim()) return;
    setCreating(true);
    try {
      await onCreateProject(newProjName.trim());
      setNewProjName('');
    } finally {
      setCreating(false);
    }
  }

  return (
    <div className="panel-section" style={{ flex: 1 }}>
      <div className="panel-title">
        <span>Projects &amp; Saved Boundaries</span>
        <FolderPlus size={13} />
      </div>

      <select
        className="select"
        style={{ marginBottom: 8 }}
        value={selectedProjectId || ''}
        onChange={(e) => onSelectProject(e.target.value)}
      >
        {projects.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name} ({p.aoi_count} AOIs)
          </option>
        ))}
      </select>

      <form onSubmit={handleCreate} className="field-row">
        <input
          className="input"
          placeholder="New project name..."
          value={newProjName}
          onChange={(e) => setNewProjName(e.target.value)}
        />
        <button className="btn" type="submit" disabled={creating}>
          + Add
        </button>
      </form>

      <div style={{ marginTop: 8 }}>
        {aois.length === 0 ? (
          <div style={{ fontSize: 11, color: '#64748b', padding: '6px 0' }}>
            No boundaries saved in this project yet. Draw a polygon, pick a building, or use Fly + Box AOI.
          </div>
        ) : (
          aois.map((aoi) => (
            <div
              key={aoi.id}
              className={`card ${selectedAoiId === aoi.id ? 'selected' : ''}`}
              style={{ cursor: 'pointer' }}
              onClick={() => onSelectAoi(aoi)}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <div style={{ fontWeight: 600, display: 'flex', alignItems: 'center', gap: 6 }}>
                  <MapPin size={12} color="#38bdf8" />
                  <span>{aoi.name}</span>
                </div>
                <button
                  className="btn btn-danger"
                  style={{ padding: '3px 6px' }}
                  onClick={(e) => {
                    e.stopPropagation();
                    onDeleteAoi(aoi.id);
                  }}
                  title="Delete AOI"
                >
                  <Trash2 size={11} />
                </button>
              </div>
              <div style={{ fontSize: 11, color: '#94a3b8', marginTop: 4 }}>
                {(aoi.area_sqm / 1000).toFixed(2)}k m² · {aoi.centroid_lat.toFixed(4)}, {aoi.centroid_lon.toFixed(4)}
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
