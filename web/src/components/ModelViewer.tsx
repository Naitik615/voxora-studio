import React, { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { apiUrl } from '../api';

export function ModelViewer({
  productId,
  dots = false,
  refreshKey = 0,
}: {
  productId: string;
  dots?: boolean;
  refreshKey?: number;
}) {
  const mount = useRef<HTMLDivElement>(null);
  const [status, setStatus] = useState<'loading' | 'ready' | 'error'>('loading');

  useEffect(() => {
    const host = mount.current;
    if (!host) return;
    setStatus('loading');

    const scene = new THREE.Scene();
    scene.background = new THREE.Color('#f1f2f7');
    const camera = new THREE.PerspectiveCamera(45, 1, 0.1, 100);
    camera.position.set(2.4, 1.4, 3.1);

    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    host.appendChild(renderer.domElement);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    scene.add(new THREE.HemisphereLight(0xffffff, 0x777777, 2.0));

    let disposed = false;
    const url = `${apiUrl(`/products/${productId}/model`)}?v=${refreshKey}`;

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
            if (dots) {
              gltf.scene.traverse((obj) => {
                if (obj instanceof THREE.Mesh) {
                  const pts = new THREE.Points(
                    obj.geometry,
                    new THREE.PointsMaterial({ color: 0x131b2e, size: 0.02, sizeAttenuation: true }),
                  );
                  pts.position.copy(obj.position);
                  pts.scale.copy(obj.scale);
                  scene.add(pts);
                }
              });
            } else {
              scene.add(gltf.scene);
            }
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
      const w = host!.clientWidth || 300;
      const h = host!.clientHeight || 300;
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
      renderer.dispose();
      if (renderer.domElement.parentNode === host) {
        host.removeChild(renderer.domElement);
      }
    };
  }, [productId, dots, refreshKey]);

  return (
    <div>
      <div className="model-view" ref={mount} aria-label="3D Product Model Viewer" />
      {status === 'loading' && <small className="hint">Loading 3D preview…</small>}
      {status === 'error' && <small className="hint">Could not load 3D model yet.</small>}
    </div>
  );
}
