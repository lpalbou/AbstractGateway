### Added

- The automation scope commands pass the door:
`automation.scope_pause` and `automation.scope_resume` are accepted at the
command door, forwarded to AbstractRuntime's applier like every other
automation command, and advertised by the capabilities route. They act on a
scope, not on one automation, so they do not appear in an automation
summary's per-automation capability list.
