### Added

- **Three administrator settings for the office's floor meetings** (`runtime_config.OFFICE_SETTINGS`):
  `office.floor_meeting_deadline_s` (1,800 s, 60 to 86,400: a meeting closes with the positions that are in),
  `office.floor_meeting_max_seats` (8, 2 to 20: the representatives one meeting wakes) and
  `office.floor_meetings_per_day` (2, 1 to 24, called or scheduled). The office reads them through
  `admin_setting(...)`; a value out of bounds is refused and nothing is saved.
