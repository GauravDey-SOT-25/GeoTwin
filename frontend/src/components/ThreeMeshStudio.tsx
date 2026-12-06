import { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';

import { resolveAssetUrl } from '../api/client';
import type { AnalysisRun } from '../types/geospatial';

interface ThreeMeshStudioProps {
  run: AnalysisRun;
}

export function ThreeMeshStudio({ run }: ThreeMeshStudioProps) {
  const mountRef = useRef<HTMLDivElement | null>(null);
  const [wireframe, setWireframe] = useState(false);
  const [autoRotate, setAutoRotate] = useState(false);
  const [meshStats, setMeshStats] = useState<{
    widthM: number;
    depthM: number;
    heightM: number;
    meshCount: number;
  } | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  const sceneGroupRef = useRef<THREE.Group | null>(null);
  const controlsRef = useRef<OrbitControls | null>(null);

  useEffect(() => {
    const el = mountRef.current;
    if (!el || !run.mesh_download_url) return;

    const width = el.clientWidth || 800;
    const height = el.clientHeight || 600;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color('#070d19');

    const camera = new THREE.PerspectiveCamera(48, width / height, 0.5, 5000);
    camera.position.set(110, 95, 110);

    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setSize(width, height);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    el.innerHTML = '';
    el.appendChild(renderer.domElement);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controlsRef.current = controls;

    // Lighting
    scene.add(new THREE.AmbientLight(0xffffff, 0.7));
    const dirLight = new THREE.DirectionalLight(0xffffff, 1.3);
    dirLight.position.set(120, 200, 90);
    scene.add(dirLight);
    const fillLight = new THREE.DirectionalLight(0x93c5fd, 0.4);
    fillLight.position.set(-100, 80, -100);
    scene.add(fillLight);

    // Metric scale grid (10 m spacing, 300 m span)
    const grid = new THREE.GridHelper(300, 30, 0x38bdf8, 0x1e293b);
    scene.add(grid);
    const axes = new THREE.AxesHelper(25);
    scene.add(axes);

    const loader = new GLTFLoader();
    setLoadError(null);
    loader.load(
      resolveAssetUrl(run.mesh_download_url),
      (gltf) => {
        const root = gltf.scene;
        // Trimesh exports Z-up ENU; rotate -90 deg around X to align with Three.js Y-up
        root.rotation.x = -Math.PI / 2;
        scene.add(root);
        sceneGroupRef.current = root;

        const box = new THREE.Box3().setFromObject(root);
        const size = new THREE.Vector3();
        const center = new THREE.Vector3();
        box.getSize(size);
        box.getCenter(center);

        let count = 0;
        root.traverse((obj) => {
          if ((obj as THREE.Mesh).isMesh) count += 1;
        });

        setMeshStats({
          widthM: Number(size.x.toFixed(2)),
          depthM: Number(size.z.toFixed(2)),
          heightM: Number(size.y.toFixed(2)),
          meshCount: count,
        });

        controls.target.copy(center);
        const span = Math.max(size.x, size.z, 40);
        camera.position.set(center.x + span * 0.9, center.y + span * 0.75, center.z + span * 0.9);
        controls.update();
      },
      undefined,
      (err: any) => {
        setLoadError(err?.message || 'Failed to load .glb mesh');
      }
    );

    const onResize = () => {
      if (!el) return;
      const w = el.clientWidth;
      const h = el.clientHeight;
      camera.aspect = w / Math.max(1, h);
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    };
    window.addEventListener('resize', onResize);

    let rafId = 0;
    const animate = () => {
      rafId = requestAnimationFrame(animate);
      controls.update();
      renderer.render(scene, camera);
    };
    animate();

    return () => {
      cancelAnimationFrame(rafId);
      window.removeEventListener('resize', onResize);
      controls.dispose();
      renderer.dispose();
    };
  }, [run.mesh_download_url]);

  useEffect(() => {
    const root = sceneGroupRef.current;
    if (!root) return;
    root.traverse((obj) => {
      const mesh = obj as THREE.Mesh;
      if (mesh.isMesh && mesh.material) {
        const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
        mats.forEach((m: any) => {
          if ('wireframe' in m) {
            m.wireframe = wireframe;
          }
        });
      }
    });
  }, [wireframe]);

  useEffect(() => {
    if (controlsRef.current) {
      controlsRef.current.autoRotate = autoRotate;
      controlsRef.current.autoRotateSpeed = 1.6;
    }
  }, [autoRotate]);

  return (
    <div style={{ width: '100%', height: '100%', position: 'relative' }}>
      <div ref={mountRef} style={{ width: '100%', height: '100%' }} />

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
        <div className="panel-title">Three.js Metric .GLB Studio</div>
        <div style={{ fontSize: 11, color: '#94a3b8', marginBottom: 8 }}>
          Method: <strong>{run.reconstruction_3d.reconstruction_method || 'LOD2'}</strong>
        </div>

        <label className="checkbox-row">
          <input type="checkbox" checked={wireframe} onChange={(e) => setWireframe(e.target.checked)} />
          <span>Wireframe Geometry</span>
        </label>
        <label className="checkbox-row">
          <input type="checkbox" checked={autoRotate} onChange={(e) => setAutoRotate(e.target.checked)} />
          <span>Auto-Orbit Scene</span>
        </label>

        {meshStats && (
          <div style={{ marginTop: 8, fontSize: 11, color: '#cbd5e1', borderTop: '1px solid rgba(148,163,184,0.2)', paddingTop: 8 }}>
            <div>Metric Span (UTM ENU):</div>
            <div>
              <strong>{meshStats.widthM} m</strong> × <strong>{meshStats.depthM} m</strong> ×{' '}
              <strong>{meshStats.heightM} m</strong>
            </div>
            <div style={{ color: '#94a3b8' }}>Sub-meshes: {meshStats.meshCount} · Grid: 10 m/div</div>
          </div>
        )}
        {loadError && <div className="error-banner">{loadError}</div>}
      </div>
    </div>
  );
}
