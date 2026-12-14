### Added

- **Three administrator settings for the office's "too small" threshold** (`runtime_config.OFFICE_SETTINGS`):
  `office.brownout_min_failures` (3, 1 to 1,000), `office.brownout_min_failure_percent` (20, 1 to 100) and
  `office.brownout_retry_after_s` (30 s, 1 to 86,400), read by the office through `admin_setting(...)` against the
  counts `GatewayPlane.model_service_load` serves. The gateway counts; the office applies the threshold.
