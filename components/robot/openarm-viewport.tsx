"use client";

/**
 * Reusable interactive OpenArm 2.0 URDF viewport.
 *
 * The renderer is independent of where joint measurements come from. Its
 * driver imperatively supplies J1-J8 positions, so 10 Hz telemetry updates do
 * not re-render React. Null positions leave the joint at its last valid pose;
 * if no measurement ever arrives the model stays in its neutral URDF pose.
 */

import {
  ARM_JOINT_NAMES,
  FINGER_JOINT,
  OTHER_ARM_HOME,
  type RobotViewportDriver,
  type RobotVisualizationSource,
} from "@/lib/robot-visualization";
import { RotateCcw } from "lucide-react";
import { useEffect, useRef, useState } from "react";

const URDF_URL = "/models/openarm_v20_mirality.urdf";
const PACKAGE_ROOT = "/models/openarm_description";

type LoadState = "loading" | "ready" | "error";

export type OpenArmViewportProps = {
  driver: RobotViewportDriver;
  source: RobotVisualizationSource | "unknown";
  connected: boolean;
  stale: boolean;
  statusMessage?: string | null;
  label?: string;
};

export function OpenArmViewport({
  driver,
  source,
  connected,
  stale,
  statusMessage,
  label,
}: OpenArmViewportProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const resetCameraRef = useRef<() => void>(() => {});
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
      controls.update();
      controls.saveState();
      resetCameraRef.current = () => controls.reset();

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

      const applyPositions = () => {
        const positions = driver.read();
        if (!robot || !positions) return;
        positions.slice(0, 7).forEach((position, index) => {
          if (position !== null) {
            robot!.setJointValue(ARM_JOINT_NAMES[index], position);
          }
        });
        const gripper = positions[7];
        if (gripper !== null && gripper !== undefined) {
          // J8 = finger_joint1; finger_joint2 mimics it automatically.
          robot.setJointValue(FINGER_JOINT, gripper);
        }
      };
      applyPositions();
      unsubscribe = driver.subscribe(applyPositions);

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
      resetCameraRef.current = () => {};
      unsubscribe();
      dispose();
    };
  }, [driver]);

  const overlay = stale
    ? "Telemetry stale — showing last measured pose"
    : !connected
      ? statusMessage ?? "Robot disconnected — showing last valid pose"
      : null;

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

      <div className="absolute left-3 top-3 flex max-w-[calc(100%-8rem)] flex-wrap items-center gap-2">
        <span className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider ${
          source === "hardware"
            ? "border-primary/60 bg-primary/10 text-foreground"
            : source === "simulation"
              ? "border-gold/50 bg-gold/10 text-foreground"
              : "border-border bg-black/50 text-muted"
        }`}>
          {source === "hardware" ? "Physical measurements" : source === "simulation" ? "Simulated state" : "Source unavailable"}
        </span>
        {overlay && (
          <span className="rounded border border-gold/60 bg-black/60 px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider text-foreground">
            {overlay}
          </span>
        )}
      </div>

      <button
        type="button"
        onClick={() => resetCameraRef.current()}
        className="absolute right-3 top-3 inline-flex items-center gap-1.5 rounded-lg border border-border bg-black/50 px-2 py-1 text-xs font-medium text-foreground backdrop-blur transition-colors hover:bg-black/70"
      >
        <RotateCcw className="size-3.5" aria-hidden="true" />
        Reset camera
      </button>

      <div className="pointer-events-none absolute bottom-2 left-3 text-[10px] uppercase tracking-widest text-muted/70">
        {label ?? "OpenArm 2.0"} · 3D model, not camera imagery
      </div>
    </div>
  );
}
