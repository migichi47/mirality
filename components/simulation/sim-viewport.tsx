"use client";

/**
 * Interactive 3D viewport of the real OpenArm 2.0 URDF.
 *
 * Rendering only — joint angles come from backend telemetry; physics stays in
 * MuJoCo on the backend. Right arm joints are driven by J1-J8 telemetry; the
 * left arm is held at the model's "home" keyframe pose, matching what the
 * simulation does with the uncontrolled arm.
 */

import { getTelemetryState, subscribeTelemetry } from "@/lib/telemetry-store";
import { useEffect, useRef, useState } from "react";

const URDF_URL = "/models/openarm_v20_mirality.urdf";
const PACKAGE_ROOT = "/models/openarm_description";

// The sim holds the uncontrolled arm at the scene's "home" keyframe.
const OTHER_ARM_HOME: Record<string, number> = {
  openarm_left_joint4: Math.PI / 2,
};

const JOINT_NAMES = Array.from({ length: 7 }, (_, i) => `openarm_right_joint${i + 1}`);
const FINGER_JOINT = "openarm_right_finger_joint1";

type LoadState = "loading" | "ready" | "error";

export function SimViewport() {
  const containerRef = useRef<HTMLDivElement>(null);
  const [loadState, setLoadState] = useState<LoadState>("loading");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    let cancelled = false;
    let dispose = () => {};
    let unsubscribe = () => {};

    async function init() {
      const THREE = await import("three");
      const { OrbitControls } = await import("three/addons/controls/OrbitControls.js");
      const URDFLoader = (await import("urdf-loader")).default;
      if (cancelled || !container) return;

      const width = container.clientWidth;
      const height = container.clientHeight;

      const renderer = new THREE.WebGLRenderer({ antialias: true });
      renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
      renderer.setSize(width, height);
      container.appendChild(renderer.domElement);

      const scene = new THREE.Scene();
      scene.background = new THREE.Color(0x0b1013);
      scene.add(new THREE.AmbientLight(0xffffff, 0.55));
      const key = new THREE.DirectionalLight(0xffffff, 1.6);
      key.position.set(2.5, 4, 2);
      scene.add(key);
      const fill = new THREE.DirectionalLight(0x9fd8cf, 0.5);
      fill.position.set(-2, 1.5, -2);
      scene.add(fill);

      const grid = new THREE.GridHelper(2.4, 24, 0x2c3a3f, 0x1a2225);
      scene.add(grid);

      const camera = new THREE.PerspectiveCamera(42, width / height, 0.01, 50);
      camera.position.set(1.35, 1.35, 1.35);
      const controls = new OrbitControls(camera, renderer.domElement);
      controls.target.set(0, 0.55, 0);
      controls.enableDamping = true;
      controls.dampingFactor = 0.08;
      controls.maxDistance = 6;
      controls.minDistance = 0.4;

      let robot: import("urdf-loader").URDFRobot | null = null;
      const loader = new URDFLoader();
      loader.packages = { openarm_description: PACKAGE_ROOT };
      try {
        robot = await loader.loadAsync(URDF_URL);
      } catch (err) {
        if (!cancelled) {
          setLoadState("error");
          setError(err instanceof Error ? err.message : "URDF failed to load");
        }
        return;
      }
      if (cancelled) return;
      // URDF is Z-up, three.js is Y-up.
      robot.rotation.x = -Math.PI / 2;
      scene.add(robot);
      for (const [name, value] of Object.entries(OTHER_ARM_HOME)) {
        robot.setJointValue(name, value);
      }
      setLoadState("ready");

      const applyTelemetry = () => {
        const telemetry = getTelemetryState().telemetry;
        if (!robot || !telemetry) return;
        telemetry.motors.slice(0, 7).forEach((motor, i) => {
          if (motor.position_rad !== null) {
            robot!.setJointValue(JOINT_NAMES[i], motor.position_rad);
          }
        });
        const gripper = telemetry.motors[7];
        if (gripper?.position_rad !== null && gripper?.position_rad !== undefined) {
          // J8 = finger_joint1; finger_joint2 mimics it automatically.
          robot.setJointValue(FINGER_JOINT, gripper.position_rad);
        }
      };
      applyTelemetry();
      unsubscribe = subscribeTelemetry(applyTelemetry);

      const resizeObserver = new ResizeObserver(() => {
        const w = container.clientWidth;
        const h = container.clientHeight;
        if (w === 0 || h === 0) return;
        camera.aspect = w / h;
        camera.updateProjectionMatrix();
        renderer.setSize(w, h);
      });
      resizeObserver.observe(container);

      let frame = 0;
      const render = () => {
        frame = requestAnimationFrame(render);
        controls.update();
        renderer.render(scene, camera);
      };
      render();

      dispose = () => {
        cancelAnimationFrame(frame);
        resizeObserver.disconnect();
        controls.dispose();
        renderer.dispose();
        renderer.domElement.remove();
        scene.traverse((obj) => {
          const mesh = obj as import("three").Mesh;
          if (mesh.geometry) mesh.geometry.dispose();
        });
      };
    }

    init().catch((err) => {
      setLoadState("error");
      setError(err instanceof Error ? err.message : "viewport failed to start");
    });

    return () => {
      cancelled = true;
      unsubscribe();
      dispose();
    };
  }, []);

  return (
    <div className="relative overflow-hidden rounded-xl border border-border bg-[#0b1013]">
      <div ref={containerRef} className="aspect-[16/10] w-full sm:aspect-[16/9]" />
      {loadState === "loading" && (
        <div className="absolute inset-0 flex items-center justify-center text-sm text-muted">
          Loading OpenArm 2.0 model…
        </div>
      )}
      {loadState === "error" && (
        <div className="absolute inset-0 flex items-center justify-center px-6 text-center text-sm text-danger">
          Failed to load the robot model: {error}
        </div>
      )}
      <div className="pointer-events-none absolute bottom-2 left-3 text-[10px] uppercase tracking-widest text-muted/70">
        OpenArm 2.0 · MuJoCo simulation
      </div>
    </div>
  );
}
