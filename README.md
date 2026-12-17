# Mirality

Local robotics workstation for the OpenArm 2.0 pedestal setup. The Next.js
frontend talks to the FastAPI backend in `backend/`; the backend runs inside
WSL2 Ubuntu 22.04 where the Linux robotics interfaces live.

## Main workflow

The primary navigation is organized around four pages:

1. **Dashboard** — workstation and robot status overview.
2. **Device Setup** — central readiness for KER, OpenArm follower, CAN-FD,
   cameras, and the follower controller, plus a measured-pose OpenArm viewport.
3. **Control Robot** — guarded MuJoCo/physical provider selection, simulation
   controls, measured physical telemetry, and teleoperation status.
4. **LeRobot Record** — fixed local save location, real camera previews,
   synchronized telemetry/camera recording, and LeRobot v2.1 dataset history.
5. **Recordings** — an explorer view of recorded datasets; open a dataset,
   pick an episode, and watch every camera's video in the browser.

Existing calibration, leader-device, dataset, AI, network, camera, admin and
API pages remain available under the sidebar's **Advanced** section. The former
standalone Simulation page has been consolidated into **Control Robot**. The
bottom-most **Guide** tab contains the in-app operator manual, workflow
instructions, safety notes, and troubleshooting.

## Run

Backend (inside WSL):

```powershell
cd C:\Users\Elitebook\HyperDesktop\CODES\mirality\backend
wsl -d Ubuntu-22.04 -- bash -lc "./run.sh serve"
```

Useful modes:

```powershell
wsl -d Ubuntu-22.04 -- bash -lc "MIRALITY_MODE=mujoco ./run.sh serve"
wsl -d Ubuntu-22.04 -- bash -lc "MIRALITY_MODE=hardware ./run.sh serve"
```

Frontend:

```powershell
cd C:\Users\Elitebook\HyperDesktop\CODES\mirality
npm install
npm run dev
```

Open <http://localhost:3000/dashboard>. The backend API defaults to
`http://127.0.0.1:8765`; override it with `NEXT_PUBLIC_MIRALITY_API_URL`.

## Verification

```powershell
cd backend
wsl -d Ubuntu-22.04 -- bash -lc "./run.sh test"

cd ..
npm test
npx tsc --noEmit
npm run lint
npm run build
```

See `backend/README.md` and `backend/docs/api.md` for hardware safety rules,
configuration, API contracts, and physical-verification status.

## Safety

The physical hardware path is read-only: it observes CAN STATE feedback,
device readiness, and camera frames. It does not enable torque, move motors,
zero joints, clear faults, write motor parameters, or start a competing CAN
reader. Physical teleoperation reports unavailable until a verified controller
owns the OpenArm follower.
