### Changed

- **A room created with no budget has none** (`runtime_config.OFFICE_SETTINGS`). The office's two administrator
  ceilings `office.max_room_budget_tokens` and `office.max_room_budget_turns` default to 0 = no ceiling, and 0 is a
  value an administrator may store (minimum 0; the maximums are unchanged). Up to 0.30.0 they defaulted to
  20,000,000 tokens and 1,000 turns with minimums 10,000 and 1, and the room package reads a ceiling as the limit of
  a room created without one: every room created with no budget got those two limits, said at creation. A limit
  exists only when a person set it; a ceiling an administrator sets still stands in for a missing figure, said at
  creation. The admin route's rows say "0 = no ceiling". `tests/test_office_no_budget_by_default.py` creates a room
  through a real gateway with the office attached and no budget field, and reads both limits null and no hold.
