"use client";

import { Suspense, useRef } from "react";
import { Canvas } from "@react-three/fiber";
import { OrbitControls, Environment, Center, Html } from "@react-three/drei";
import { useGLTF } from "@react-three/drei";
import * as THREE from "three";

function GlbModel({ url }: { url: string }) {
  const { scene } = useGLTF(url);

  // 그리드에 맞게 Y축 중심으로
  scene.traverse((obj) => {
    if (obj instanceof THREE.Mesh) {
      obj.castShadow = true;
      obj.receiveShadow = true;
      if (obj.material instanceof THREE.MeshStandardMaterial) {
        obj.material.roughness = 0.7;
        obj.material.metalness = 0.1;
      }
    }
  });

  return (
    <Center>
      <primitive object={scene} />
    </Center>
  );
}

function LoadingSpinner() {
  return (
    <Html center>
      <div className="text-gray-400 text-sm">GLB 로드 중…</div>
    </Html>
  );
}

export default function Model3D({ url }: { url: string }) {
  return (
    <div className="w-full h-full">
      <Canvas
        shadows
        camera={{ position: [15, 15, 15], fov: 50, near: 0.1, far: 1000 }}
        style={{ background: "#0d0d1a" }}
      >
        <ambientLight intensity={0.4} />
        <directionalLight
          position={[20, 30, 20]}
          intensity={1.2}
          castShadow
          shadow-mapSize={[2048, 2048]}
        />
        <directionalLight position={[-10, 10, -10]} intensity={0.3} />

        <Suspense fallback={<LoadingSpinner />}>
          <GlbModel url={url} />
          <Environment preset="city" />
        </Suspense>

        {/* 그리드 헬퍼 */}
        <gridHelper args={[100, 100, "#1e2a4a", "#1e2a4a"]} position={[0, -0.01, 0]} />

        <OrbitControls
          enableDamping
          dampingFactor={0.05}
          minDistance={1}
          maxDistance={500}
        />
      </Canvas>
    </div>
  );
}
