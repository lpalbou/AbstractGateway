"""An error from the layers below, as an answer may carry it: the sentence, without the paths of the directories
the gateway knows on this host, and without a credential it holds.

What it guarantees:

- A path that starts with one of these directories is written from that directory's label:
  the user's home, both `$HOME` and the account's own home directory (they differ when the gateway runs with
  another `HOME` while a cache stays in the account's home): `~`; the Hugging Face cache when it is not under a
  home: `<hf-cache>`; the gateway's data directory: `<data-dir>`; the Python installation (`sys.prefix`,
  `sys.base_prefix`): `<python>`; the temporary directory: `<tmp>`. Each directory is matched as given and
  resolved (`/var/...` and `/private/var/...`); the deepest one wins.
- Only a WHOLE path prefix matches: it starts at the start of the text or after whitespace, a quote, a bracket,
  `=`, `,`, `;`, `|`, `<`, `>` or a `:` that is not a drive letter's, never inside a longer path
  (`/Volumes/Backup/Users/a`, `docs/tmp`) or a URL (`https://host/tmp/x`); and it ends where the directory's last
  segment ends (`/`, the end, a space, punctuation; `/Users/a.bak` and `/Users/ab` are other directories).
- Where the file system ignores case (macOS, Windows) the spelling does not matter (`/users/a`). On Windows both
  separators match (`C:\\Users\\a`, `C:/Users/a`). A path written with JSON-escaped slashes (`\\/Users\\/a`)
  matches too.
- A secret the gateway holds (an API key the request carried, every credential in the process's environment, by
  the names `apps_manager._scrubbed_child_env` keeps out of an app's environment) reads `[redacted]`.

What it does not do: it is not a general path scrubber. A path under no known directory (another volume, another
user's home, a mount) stays as written, and a known directory written in another form (another machine's drive, a
relative path, a URL) is not recognised.

Used by the music routes' error bodies and by the run record (`service.run_summary`: `error`,
`error_details.message`).
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

_CREDENTIAL_ENV_SUFFIXES = ("_TOKEN", "_SECRET", "_API_KEY", "_PASSWORD", "_KEY")
# A path prefix starts at the start of the text or after one of these (or a `:` that is not a drive letter's).
_STARTS_AFTER = "\\s\"'`([{=,;|<>:"
# What continues a path segment: a directory matches only where its last segment ends. A period continues it
# only when a name character follows (`hub.cache`), not at the end of a sentence (`... the hub.`).
_NAME_CHAR = r"[A-Za-z0-9_~+@-]"
_SEGMENT_GOES_ON = r"(?:" + _NAME_CHAR + r"|\.+" + _NAME_CHAR + r")"


# The host facts, one function each (tests replace them to describe another host).
def _home() -> Optional[str]:
    return str(Path.home())


def _account_home() -> Optional[str]:
    try:
        import pwd

        return pwd.getpwuid(os.getuid()).pw_dir
    except Exception:  # noqa: BLE001 - no account database (Windows): $HOME stands alone
        return None


def _hf_cache() -> Optional[str]:
    try:
        from huggingface_hub import constants

        return str(constants.HF_HUB_CACHE)
    except Exception:  # noqa: BLE001 - no Hugging Face library: no cache to name
        return None


def _data_dir() -> Optional[str]:
    from .users import gateway_data_dir_from_env

    return str(gateway_data_dir_from_env())


def _python_prefixes() -> List[str]:
    return [sys.prefix, sys.base_prefix]


def _temp_dir() -> Optional[str]:
    return tempfile.gettempdir()


def _resolved(path: str) -> str:
    return os.path.realpath(path)


def _windows() -> bool:
    return os.name == "nt"


def _case_insensitive() -> bool:
    return _windows() or sys.platform == "darwin"


def _under(path: str, root: str, *, fold: bool) -> bool:
    p, r = (path.casefold(), root.casefold()) if fold else (path, root)
    r = r.rstrip("/\\")
    return p == r or p.startswith(r + "/") or p.startswith(r + "\\")


def _known_directories() -> List[Tuple[str, str]]:
    """(directory, label) for every form of every known directory, deepest first."""
    fold = _case_insensitive()
    homes = [h for h in (_home(), _account_home()) if h]
    labelled: Dict[str, str] = {}

    def add(path: Optional[str], label: str) -> None:
        if not path:
            return
        for form in {str(path), _resolved(str(path))}:
            form = form.rstrip("/\\")
            if len(form) <= 1 or re.fullmatch(r"[A-Za-z]:", form):
                continue  # a root (`/`, `C:`) is no directory to name
            forms = {form}
            if _windows():
                forms |= {form.replace("\\", "/"), form.replace("/", "\\")}
            for f in list(forms):
                forms.add(f.replace("/", "\\/"))  # JSON-escaped slashes
                if "\\" in f and "/" not in f:
                    forms.add(f.replace("\\", "\\\\"))  # JSON-escaped backslashes (Windows)
            for f in forms:
                labelled.setdefault(f, label)

    add(_data_dir(), "<data-dir>")
    for prefix in _python_prefixes():
        add(prefix, "<python>")
    add(_temp_dir(), "<tmp>")
    hf = _hf_cache()
    if hf and not any(_under(hf, h, fold=fold) for h in homes):
        add(hf, "<hf-cache>")
    for home in homes:
        add(home, "~")
    return sorted(labelled.items(), key=lambda item: len(item[0]), reverse=True)


def _label_paths(text: str) -> str:
    flags = re.IGNORECASE if _case_insensitive() else 0
    for directory, label in _known_directories():
        pattern = re.compile(
            r"(?<![^" + _STARTS_AFTER + r"])" + re.escape(directory) + r"(?!" + _SEGMENT_GOES_ON + r")", flags
        )

        def replace(match: "re.Match[str]", _label: str = label) -> str:
            start = match.start()
            before = match.string[max(0, start - 2):start]
            drive_letter = (
                len(before) == 2 and before[1] == ":" and before[0].isalpha()
                and (start - 2 == 0 or match.string[start - 3] in _STARTS_AFTER.replace("\\s", " \t\r\n"))
            )
            if drive_letter and not re.match(r"[A-Za-z]:", directory):
                return match.group(0)  # `C:/Users/a` is another machine's drive: not this directory
            return _label

        text = pattern.sub(replace, text)
    return text


def public_text(message: Any, *, keys: Iterable[Optional[str]] = ()) -> str:
    """`message` without the known directories' paths or credentials (see the module docstring); "" for none."""
    text = str(message or "")
    if not text:
        return text
    public = _label_paths(text)
    secrets_known = [str(k) for k in keys if k]
    secrets_known += [v for name, v in os.environ.items() if name.upper().endswith(_CREDENTIAL_ENV_SUFFIXES)]
    for secret in sorted({s.strip() for s in secrets_known if len(s.strip()) >= 8}, key=len, reverse=True):
        public = public.replace(secret, "[redacted]")
    return public


__all__ = ["public_text"]
