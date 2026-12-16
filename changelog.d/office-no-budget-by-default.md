### Changed

- **A room created with no budget has none** (`runtime_config.OFFICE_SETTINGS`). The office's two administrator
  ceilings `office.max_room_budget_tokens` and `office.max_room_budget_turns` default to 0 = no ceiling, and 0 is a
  value an administrator may store (minimum 0; the maximums are unchanged). Up to 0.30.0 they defaulted to
  20,000,000 tokens and 1,000 turns with minimums 10,000 and 1, and the room package reads a ceiling as the limit of
  a room created without one: every room created with no budget got those two limits, said at creation. A limit
  exists only when a person set it; a ceiling an administrator sets still stands in for a missing figure, said at
  creation. The admin route's rows say "0 = no ceiling". `tests/test_office_no_budget_by_default.py` creates a room
  through a real gateway with the office attached and no budget field, and reads both limits null and no hold.
- **A floor meeting has no deadline unless an administrator set one** (`runtime_config.OFFICE_SETTINGS`,
  `office.floor_meeting_deadline_s`): default 0 = no deadline, minimum 0 (the maximum, 86,400 s, unchanged); up to
  0.30.0 it defaulted to 1,800 s with a minimum of 60, a thirty-minute timeout nobody set. The room package reads 0 as
  no deadline (abstractoffice 9666a4d): the meeting closes when every position is in, or when the person ends it with
  its new write `POST /api/gateway/office/floors/{floor}/meetings/{meeting}/end`, recorded as a person-level write of
  the office in the route authorization contract (no admin row gates it; a signed-in account reaches it).
