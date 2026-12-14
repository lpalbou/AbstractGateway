### Added

- **A room's product can be tried in the browser, isolated from the gateway** (`previews.py`,
  `seam_api.RequestPlane.open_preview`, `GET /previews/{secret}/{path}`, `DELETE /api/gateway/previews/{id}`).
  The AbstractOffice package names a fixed copy of a room's result, file by file, in its own storage; the
  gateway checks each file's place (no link, never a seat's folder), size and SHA-256, and answers an address
  on its own address, so it works from any device the gateway is reachable from. The address is the credential
  (256 random bits, memory only, 20 minutes idle, 4 hours at most, 8 per account, ended by its owner, refused
  once the account is disabled). Every response sandboxes the page into an opaque origin (no
  `allow-same-origin`), so its scripts run but can never use the gateway's session, an app's cookies or
  another account's files; the web is off unless the person allowed it for that one preview. Each HTML page
  gets a short script keeping `localStorage`, `sessionStorage` and `document.cookie` in the page's memory,
  since an opaque origin has none.
