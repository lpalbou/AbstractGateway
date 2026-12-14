### Added

- **A person can run a room's program, one command at a time** (`seam_api.RequestPlane.try_folder`,
  `start_try_run`, `end_try_folder`). Each command the person types is one run of their own account through
  `POST /runs/start` itself, of one of the office's own bundles, in the try session's gateway-owned folder (a fresh
  copy of the room's result laid there by the package), confined to that folder, with the command tool as its only
  tool and the session's tool policy approving that tool only (the person's typing is the approval). The background
  plane offers none of it: the seam still schedules nothing by itself.
