### Fixed

- **Creating automations and the mail ticks no longer rebuild AbstractCore's configuration on each read**
  (`mail/accounts.py`). Every read of a mailbox's settings built a fresh `ConfigurationManager`, and each build seeds
  and judges the recommended capability defaults. That happened on every automation creation (the run's "self"
  address) and every mail tick: an office room of 3-4 seats took more than 30 s to create. The account store now
  keeps one manager per config file for reads, keyed by the file's modification time, size and inode, and builds a
  new one when the file changes. Writes still use a fresh manager, which merges with the file on disk, and a write
  through the store drops the kept one.
