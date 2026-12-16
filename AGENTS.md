<!-- BEGIN:nextjs-agent-rules -->

## This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

<!-- BEGIN:nextjs-agent-upgrade -->

## Next.js upgrade reminders

Upgrade reminders emitted by this project's installed Next.js CLI during `next dev` or `next build` are part of the `experimental.agentUpgrade` workflow. Follow these reminders' instructions while respecting user instructions declining upgrades.

<!-- END:nextjs-agent-upgrade -->

## Mirality Core backend (`backend/`)

- Python 3.12 / FastAPI service, runs inside WSL2 Ubuntu 22.04 with `uv`; see `backend/README.md`.
- Start: `cd backend; wsl -d Ubuntu-22.04 -- bash -lc "./run.sh serve"` (port 8765, simulation mode by default).
- Tests: `cd backend; wsl -d Ubuntu-22.04 -- bash -lc "./run.sh test"`. Frontend checks: `npm run lint`, `npx tsc --noEmit`, `npm run build`.
- `$` inside a `wsl -- bash -lc '...'` string is expanded by the outer WSL shell; pipe a script with `bash -s` instead.
- Hardware monitoring must stay read-only. `openarm-can-cli monitor` and `diagnose` enable motor torque; `discover` and `can_configure` reconfigure the CAN interface. None may run automatically.
- `MIRALITY_MODE=mujoco` runs the MuJoCo simulation (openarm-mujoco package, pedestal scene). `/api/simulation/*` endpoints 409 in other modes; sim commands never reach CAN.
- Frontend tests: `npm test` (vitest, node env). Robot model assets for the 3D viewport live in `public/models/`.
- Frontend talks to the backend only through `lib/mirality-api.ts`, `lib/hardware-store.ts`, `lib/telemetry-store.ts` and `lib/simulation-store.ts`.
- Keep the `/guide` page (`components/guide/user-guide.tsx`) current whenever user-facing workflows, navigation, APIs, hardware capabilities, safety constraints, or limitations change. Guide is the final sidebar tab and must break down how to use the app in plain operator language, including what is available, what is read-only, and what is not supported yet.
