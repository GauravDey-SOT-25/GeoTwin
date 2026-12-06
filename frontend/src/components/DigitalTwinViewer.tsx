import { useEffect, useRef, useState } from 'react';
import * as Cesium from 'cesium';
import 'cesium/Build/Cesium/Widgets/widgets.css';
import { Box, Download, Globe } from 'lucide-react';

import { resolveAssetUrl } from '../api/client';
import type { AnalysisRun, ProvenanceType, TwinBuilding } from '../types/geospatial';
import { ThreeMeshStudio } from './ThreeMeshStudio';

interface DigitalTwinViewerProps {
  run: AnalysisRun;
}

function ProvenancePill({ type }: { type: ProvenanceType }) {
  return <span className={`prov-badge prov-${type}`}>{type}</span>;
}

export function DigitalTwinViewer({ run }: DigitalTwinViewerProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const viewerRef = useRef<Cesium.Viewer | null>(null);

  const [engine, setEngine] = useState<'cesium' | 'threejs'>('cesium');
  const [selectedBuilding, setSelectedBuilding] = useState<TwinBuilding | null>(
    run.reconstruction_3d.buildings[0] || null
  );
  const [showEgress, setShowEgress] = useState(true);
  const [showFeatures, setShowFeatures] = useState(true);

  const twin = run.reconstruction_3d;

  useEffect(() => {
    setSelectedBuilding(run.reconstruction_3d.buildings[0] || null);
  }, [run.id]);

  useEffect(() => {
    if (engine !== 'cesium' || !containerRef.current) return;

    const satProvider = new Cesium.UrlTemplateImageryProvider({
      url: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
      maximumLevel: 19,
      credit: 'Esri World Imagery',
    });

    const viewer = new Cesium.Viewer(containerRef.current, {
      baseLayer: new Cesium.ImageryLayer(satProvider),
      baseLayerPicker: false,
      geocoder: false,
      homeButton: false,
      sceneModePicker: true,
      navigationHelpButton: false,
      animation: false,
      timeline: false,
      fullscreenButton: false,
      infoBox: false,
      selectionIndicator: true,
    });

    viewer.scene.globe.depthTestAgainstTerrain = false;

    const handler = new Cesium.ScreenSpaceEventHandler(viewer.scene.canvas);
    handler.setInputAction((movement: { position: Cesium.Cartesian2 }) => {
      const picked = viewer.scene.pick(movement.position);
      if (Cesium.defined(picked) && picked.id?.properties?.buildingData) {
        const bData = picked.id.properties.buildingData.getValue();
        setSelectedBuilding(bData);
      }
    }, Cesium.ScreenSpaceEventType.LEFT_CLICK);

    viewerRef.current = viewer;
    return () => {
      handler.destroy();
      viewer.destroy();
      viewerRef.current = null;
    };
  }, [engine]);

  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || engine !== 'cesium') return;

    viewer.entities.removeAll();

    if (run.aoi?.geometry?.coordinates?.[0]) {
      const flat = run.aoi.geometry.coordinates[0].flatMap((pt) => [pt[0], pt[1]]);
      viewer.entities.add({
        name: run.aoi.name,
        polyline: {
          positions: Cesium.Cartesian3.fromDegreesArray(flat),
          width: 3,
          material: Cesium.Color.CYAN,
          clampToGround: true,
        },
      });
    }

    for (const b of twin.buildings || []) {
      const flatCoords = b.footprint_lonlat.flatMap((pt) => [pt[0], pt[1]]);
      const color =
        b.source_type === 'fused'
          ? Cesium.Color.fromCssColorString('#38bdf8').withAlpha(0.82)
          : b.source_type === 'osm_documented'
            ? Cesium.Color.fromCssColorString('#34d399').withAlpha(0.82)
            : Cesium.Color.fromCssColorString('#fbbf24').withAlpha(0.8);

      viewer.entities.add({
        name: b.label,
        properties: { buildingData: b },
        polygon: {
          hierarchy: Cesium.Cartesian3.fromDegreesArray(flatCoords),
          height: 0,
          extrudedHeight: b.extruded_height_m,
          material: color,
          outline: true,
          outlineColor: Cesium.Color.WHITE.withAlpha(0.8),
        },
      });
    }

    for (const r of twin.roads || []) {
      const flat = r.geometry.coordinates.flatMap((pt) => [pt[0], pt[1]]);
      viewer.entities.add({
        name: r.name,
        polyline: {
          positions: Cesium.Cartesian3.fromDegreesArray(flat),
          width: 3,
          material: Cesium.Color.LIGHTGRAY.withAlpha(0.75),
          clampToGround: true,
        },
      });
    }

    if (showEgress) {
      for (const link of twin.evacuation_links || []) {
        const flat = link.geometry.coordinates.flatMap((pt) => [pt[0], pt[1]]);
        viewer.entities.add({
          name: `Egress: ${link.building_label} -> ${link.target_road}`,
          polyline: {
            positions: Cesium.Cartesian3.fromDegreesArray(flat),
            width: 4,
            material: new Cesium.PolylineDashMaterialProperty({
              color: Cesium.Color.LIME,
            }),
            clampToGround: true,
          },
        });
      }
    }

    if (showFeatures) {
      for (const ent of twin.entrances_exits || []) {
        const [lon, lat] = ent.geometry.coordinates;
        viewer.entities.add({
          name: ent.label,
          position: Cesium.Cartesian3.fromDegrees(lon, lat, 2.5),
          point: {
            pixelSize: 10,
            color: ent.category === 'exit' ? Cesium.Color.CORAL : Cesium.Color.SPRINGGREEN,
            outlineColor: Cesium.Color.BLACK,
            outlineWidth: 2,
          },
        });
      }
      for (const u of twin.utilities || []) {
        if (u.geometry.type !== 'Point') continue;
        const [lon, lat] = u.geometry.coordinates;
        viewer.entities.add({
          name: u.label,
          position: Cesium.Cartesian3.fromDegrees(lon, lat, 2.0),
          point: {
            pixelSize: 9,
            color: Cesium.Color.GOLD,
            outlineColor: Cesium.Color.BLACK,
            outlineWidth: 2,
          },
        });
      }
    }

    viewer.camera.flyTo({
      destination: Cesium.Cartesian3.fromDegrees(
        twin.aoi_centroid.lon,
        twin.aoi_centroid.lat - 0.0014,
        195
      ),
      orientation: {
        heading: Cesium.Math.toRadians(0),
        pitch: Cesium.Math.toRadians(-38),
        roll: 0,
      },
      duration: 1.1,
    });
  }, [run, twin, showEgress, showFeatures, engine]);

  const setCameraPreset = (preset: 'oblique' | 'nadir' | 'low') => {
    const viewer = viewerRef.current;
    if (!viewer) return;
    const dist = preset === 'nadir' ? 280 : preset === 'low' ? 120 : 195;
    const latOffset = preset === 'nadir' ? 0 : preset === 'low' ? 0.0009 : 0.0014;
    const pitchDeg = preset === 'nadir' ? -89 : preset === 'low' ? -25 : -38;
    viewer.camera.flyTo({
      destination: Cesium.Cartesian3.fromDegrees(
        twin.aoi_centroid.lon,
        twin.aoi_centroid.lat - latOffset,
        dist
      ),
      orientation: {
        heading: 0,
        pitch: Cesium.Math.toRadians(pitchDeg),
        roll: 0,
      },
      duration: 0.8,
    });
  };

  return (
    <div style={{ width: '100%', height: '100%', position: 'relative' }}>
      {/* Engine Switcher Pill */}
      <div
        style={{
          position: 'absolute',
          top: 12,
          left: 14,
          zIndex: 20,
          display: 'flex',
          gap: 4,
          background: 'rgba(15, 23, 42, 0.94)',
          border: '1px solid rgba(148, 163, 184, 0.28)',
          borderRadius: 8,
          padding: 3,
        }}
      >
        <button
          className={`btn ${engine === 'cesium' ? 'btn-active' : ''}`}
          style={{ padding: '4px 10px', fontSize: 11 }}
          onClick={() => setEngine('cesium')}
        >
          <Globe size={12} /> CesiumJS Georeferenced
        </button>
        <button
          className={`btn ${engine === 'threejs' ? 'btn-active' : ''}`}
          style={{ padding: '4px 10px', fontSize: 11 }}
          onClick={() => setEngine('threejs')}
        >
          <Box size={12} /> Three.js .GLB Studio
        </button>
      </div>

      {engine === 'cesium' ? (
        <>
          <div ref={containerRef} style={{ width: '100%', height: '100%' }} />

          <div
            style={{
              position: 'absolute',
              top: 56,
              left: 14,
              background: 'rgba(15, 23, 42, 0.92)',
              border: '1px solid rgba(148, 163, 184, 0.25)',
              borderRadius: 10,
              padding: 12,
              width: 270,
              zIndex: 10,
            }}
          >
            <div className="panel-title">CesiumJS 3D Digital Twin</div>
            <div style={{ fontSize: 10, color: '#94a3b8', marginBottom: 8 }}>
              Mode: <strong>{twin.reconstruction_mode || 'lod2_roof_terrain'}</strong>
            </div>
            <div style={{ display: 'flex', gap: 4, marginBottom: 10 }}>
              <button className="btn" style={{ flex: 1, fontSize: 11 }} onClick={() => setCameraPreset('oblique')}>
                45° Orbit
              </button>
              <button className="btn" style={{ flex: 1, fontSize: 11 }} onClick={() => setCameraPreset('low')}>
                Low Angle
              </button>
              <button className="btn" style={{ flex: 1, fontSize: 11 }} onClick={() => setCameraPreset('nadir')}>
                Top-Down
              </button>
            </div>

            <label className="checkbox-row">
              <input type="checkbox" checked={showEgress} onChange={(e) => setShowEgress(e.target.checked)} />
              <span>Evacuation Connectivity Links</span>
            </label>
            <label className="checkbox-row">
              <input type="checkbox" checked={showFeatures} onChange={(e) => setShowFeatures(e.target.checked)} />
              <span>Documented Entrances &amp; Utilities</span>
            </label>

            {run.mesh_download_url && (
              <a
                href={resolveAssetUrl(run.mesh_download_url)}
                className="btn btn-primary"
                style={{ width: '100%', marginTop: 8, textDecoration: 'none' }}
              >
                <Download size={13} /> Download 3D glTF (.glb)
              </a>
            )}
          </div>
        </>
      ) : (
        <ThreeMeshStudio run={run} />
      )}

      {/* Provenance & Selected Structure Inspector */}
      <div
        style={{
          position: 'absolute',
          bottom: 16,
          right: 16,
          background: 'rgba(15, 23, 42, 0.94)',
          border: '1px solid rgba(56, 189, 248, 0.35)',
          borderRadius: 10,
          padding: 12,
          width: 340,
          maxHeight: '62vh',
          overflowY: 'auto',
          zIndex: 10,
        }}
      >
        <div className="panel-title" style={{ marginBottom: 6 }}>
          <span>3D Twin Provenance Inspector</span>
        </div>
        {selectedBuilding ? (
          <div style={{ fontSize: 12 }}>
            <div style={{ fontWeight: 700, fontSize: 14, marginBottom: 6 }}>{selectedBuilding.label}</div>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr auto', gap: '6px 8px', alignItems: 'center' }}>
              <span>Footprint Area: {selectedBuilding.area_sqm} m²</span>
              <ProvenancePill type={selectedBuilding.source_type === 'osm_documented' ? 'documented' : 'measured'} />

              {selectedBuilding.metric_bounds_m && (
                <>
                  <span>
                    Metric Box: {selectedBuilding.metric_bounds_m.width_m}×{selectedBuilding.metric_bounds_m.depth_m} m
                  </span>
                  <ProvenancePill type="measured" />
                </>
              )}

              <span>Extruded Height: {selectedBuilding.extruded_height_m} m</span>
              <ProvenancePill type={selectedBuilding.height_provenance} />

              <span>Ground Elevation: {selectedBuilding.ground_elevation_m} m</span>
              <ProvenancePill type={selectedBuilding.elevation_provenance} />

              <span>Roof Shape: {selectedBuilding.roof_shape}</span>
              <ProvenancePill type={selectedBuilding.roof_provenance} />

              <span>Accessibility: {selectedBuilding.documented_details.wheelchair}</span>
              <ProvenancePill
                type={selectedBuilding.documented_details.wheelchair === 'unavailable' ? 'unavailable' : 'documented'}
              />
            </div>
            <div style={{ marginTop: 8, fontSize: 11, color: '#94a3b8' }}>
              {selectedBuilding.height_methodology}
            </div>
            {twin.external_3d_datasets && (
              <div style={{ marginTop: 8, paddingTop: 6, borderTop: '1px solid rgba(148,163,184,0.2)', fontSize: 10, color: '#94a3b8' }}>
                <div>LiDAR: {twin.external_3d_datasets.lidar_point_cloud}</div>
                <div>BIM/CAD: {twin.external_3d_datasets.bim_cad}</div>
              </div>
            )}
          </div>
        ) : (
          <div style={{ fontSize: 12, color: '#94a3b8' }}>
            Click any 3D structure in the twin to inspect measured, documented, inferred, and unavailable fields.
          </div>
        )}
      </div>
    </div>
  );
}
