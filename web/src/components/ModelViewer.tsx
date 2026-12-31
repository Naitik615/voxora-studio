import React, { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { apiUrl } from '../api';

export function ModelViewer({
  source,
  productId,
  dots = false,
  refreshKey = 0,
  compact = false,
}: {
  source?: string;
  productId: string;
  dots?: boolean;
  refreshKey?: number;
  compact?: boolean;
}) {
  const mount = useRef<HTMLDivElement>(null);
  const [status, setStatus] = useState<'loading' | 'ready' | 'error'>('loading');

  useEffect(() => {
    const host = mount.current;
    if (!host) return;
    setStatus('loading');

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(compact ? '#181426' : '#f4f5f9');
    const camera = new THREE.PerspectiveCamera(40, 1, 0.005, 100);
    camera.position.set(2.2, 1.4, 2.8);

    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.1;
    host.appendChild(renderer.domElement);

    // Studio HDRI reflections so gold, silver, and UV-textured surfaces look rich and dimensional
    const pmrem = new THREE.PMREMGenerator(renderer);
    const envTex = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    scene.environment = envTex;

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.autoRotate = !dots;
    controls.autoRotateSpeed = 1.4;
    controls.minDistance = 0.6;
    controls.maxDistance = 10;

    scene.add(new THREE.AmbientLight(0xffffff, 0.9));
    scene.add(new THREE.HemisphereLight(0xffffff, 0xd8dce8, 0.7));
    const keyLight = new THREE.DirectionalLight(0xffffff, 0.9);
    keyLight.position.set(3, 5, 4);
    scene.add(keyLight);

    let disposed = false;
    const url = source || `${apiUrl(`/products/${productId}/model`)}?v=${refreshKey}`;

    function fitCameraToObject(obj: THREE.Object3D) {
      const box = new THREE.Box3().setFromObject(obj);
      if (box.isEmpty()) return;
      const center = box.getCenter(new THREE.Vector3());
      const size = box.getSize(new THREE.Vector3());
      const maxDim = Math.max(size.x, size.y, size.z, 1e-4);
      const norm = 2.0 / maxDim;
      obj.scale.multiplyScalar(norm);
      obj.position.sub(center.multiplyScalar(norm));
      camera.position.set(2.1, 1.35, 2.8);
      camera.near = 0.005;
      camera.far = 100;
      camera.updateProjectionMatrix();
      controls.target.set(0, 0, 0);
      controls.minDistance = 0.55;
      controls.maxDistance = 10;
      controls.update();
    }

    fetch(url, { credentials: 'include' })
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.arrayBuffer();
      })
      .then((buffer) => {
        if (disposed) return;
        new GLTFLoader().parse(
          buffer,
          '',
          (gltf) => {
            if (disposed) return;
            const group = new THREE.Group();
            if (dots) {
              gltf.scene.traverse((obj) => {
                if (obj instanceof THREE.Mesh) {
                  const pts = new THREE.Points(
                    obj.geometry,
                    new THREE.PointsMaterial({ color: 0x131b2e, size: 0.025, sizeAttenuation: true }),
                  );
                  pts.position.copy(obj.position);
                  pts.scale.copy(obj.scale);
                  group.add(pts);
                }
              });
            } else {
              gltf.scene.traverse((obj) => {
                if (obj instanceof THREE.Mesh) {
                  if (obj.geometry.getAttribute('color') && !(obj.material as THREE.MeshStandardMaterial)?.map) {
                    obj.material = new THREE.MeshBasicMaterial({
                      vertexColors: true,
                      side: THREE.DoubleSide,
                    });
                  } else if (obj.material && 'side' in obj.material) {
                    (obj.material as THREE.Material).side = THREE.DoubleSide;
                  }
                }
              });
              group.add(gltf.scene);
            }
            scene.add(group);
            fitCameraToObject(group);
            setStatus('ready');
          },
          () => {
            if (!disposed) setStatus('error');
          },
        );
      })
      .catch(() => {
        if (!disposed) setStatus('error');
      });

    let frame = 0;
    function draw() {
      if (disposed) return;
      frame = requestAnimationFrame(draw);
      const w = host!.clientWidth || 320;
      const h = host!.clientHeight || 320;
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      controls.update();
      renderer.render(scene, camera);
    }
    draw();

    return () => {
      disposed = true;
      cancelAnimationFrame(frame);
      controls.dispose();
      envTex.dispose();
      pmrem.dispose();
      renderer.dispose();
      if (renderer.domElement.parentNode === host) {
        host.removeChild(renderer.domElement);
      }
    };
  }, [source, productId, dots, refreshKey]);

  if (compact) {
    return (
      <div
        ref={mount}
        aria-label="3D Product Model Preview"
        style={{ width: '100%', height: '100%', position: 'relative' }}
      />
    );
  }

  return (
    <div>
      <div className="model-view" ref={mount} aria-label="3D Product Model Viewer" />
      {status === 'loading' && <small className="hint">Loading 3D preview…</small>}
      {status === 'ready' && <small className="hint">Drag to rotate · Scroll to zoom · 3D preview</small>}
      {status === 'error' && <small className="hint">Could not load 3D model yet.</small>}
    </div>
  );
}
