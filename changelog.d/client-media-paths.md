### Security

- **A client can no longer make a model call read a file of the gateway's machine** (`client_media.py`). Up to
  0.30.0, any signed-in account could put a path (`/etc/hosts`, `~/.ssh/id_rsa`, any file the gateway's
  operating-system user can read) in a run's `attachments`, `media`, `context.attachments`, `context.media` or
  `context.messages[].attachments|media` through `POST /runs/start` (also `/runs/schedule`, the entity summon and an
  automation's target): the gateway passed it on as media and AbstractCore read the file and sent it to the model.
  Every one of those doors, and the host's `start_run` that every start passes, now refuses a media item that is not
  an uploaded attachment's reference with 400 `media_not_an_attachment` and a sentence ("media must be an uploaded
  attachment: upload the file, or ingest it from your workspace, and send its reference"). A resume (`POST /commands`)
  that would hand a path to the next model call (a tool result's `output.media`) is refused the same way. Uploaded
  attachments (`POST /attachments/upload`, `/attachments/ingest`) are unchanged; every client the framework ships
  already sends their references. Existing data is not rewritten: an automation stored with a path as media fails
  its next occurrence with that sentence (the gateway's occurrence check); a schedule created before this keeps the
  payload it captured, and AbstractRuntime 0.27.0 refuses the path when its model call is made. Entity runs, which call
  the model through the gateway's own handler, apply AbstractRuntime's rule there: a visit declares its entity's
  workspace as its media folder (`_runtime.media_root`, host-written only, dropped from every client door) and reads
  nothing outside it.
