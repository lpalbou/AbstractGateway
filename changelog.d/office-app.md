### Added

- **The Office app is one of the gateway's apps** (`apps_manager.APPS`, catalog id `office`, `@abstractframework/office`,
  port 3010, page title `AbstractOffice`, cookies `office_gateway_*`). It is not published on the npm registry yet:
  started outside the gateway (`node web/bin/cli.js --gateway-url <gateway> --port 3010` in an `abstractoffice`
  checkout), it is found by its title, listed as running, served at `/apps/office/` and opened signed in with the
  console's session, so nobody pastes a gateway token. Its card offers no Install and says so in one sentence.

### Changed

- **An app whose package is not on the npm registry says so** (`apps_manager.NotPublished`, reason `not_published`).
  The registry's 404 for a package used to read as "The npm registry is not reachable: Not found: …" on the card and
  in a failed install, and counted as an unreachable registry. Now the card says the app is not published yet and how
  it runs meanwhile, and the registry still reads as reachable.
