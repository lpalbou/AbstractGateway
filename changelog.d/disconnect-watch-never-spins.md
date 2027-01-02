### Fixed

- The disconnect watch survives a channel that answers without suspending:
The security middleware's disconnect watcher (the slot-reclamation piece of the
429 fix) drained its channel with a loop that had no guaranteed suspension
point. A `receive` that answers every call immediately with an end-of-body
message — the shape hand-rolled test replays use — turned the watch into a busy
loop that monopolized the event loop; one such request froze everything behind
it. The watch now ends, with no verdict, at the second end-of-body message
(after end-of-body a conforming channel may only report the client leaving) and
yields to the loop on every message, so a non-suspending channel can no longer
starve the process. A handler whose watch ends early still releases its slot on
completion, exactly as before the watch existed.
