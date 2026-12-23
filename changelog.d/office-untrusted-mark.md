### Added

- **The untrusted-input mark is the occurrence resolver's fifth key** (`automation_workspace_resolver.py`; the room
  package's contract `web-reading.md` section 4, ask 1). An extension of the per-occurrence resolver (the office's seat
  stamp) may now write `_runtime.untrusted_input: true` beside the seat and its model settings: a room that has read
  the web marks every later turn of its seats, and the runtime builds that run's untrusted tool policy from the mark it
  reads in the resolver's answer (AbstractRuntime `automations/controller.py`). The runtime's own rule holds at the
  check: set to `true` only; any other value, or a mark cleared or changed once the input carried it, fails the
  occurrence as the other keys' overreach does (`occurrence_resolver_overreach`, naming the key). The same mark is one
  of the `_runtime` keys a client may set on an automation's target (`CLIENT_RUNTIME_KEYS`): it only narrows, a
  creation and a revision keep it, and `true` is the one value kept (another value is dropped at the door like a
  server-owned key; a workflow's `automation_defaults` carrying one is refused with the field).
