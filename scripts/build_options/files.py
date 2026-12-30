"""Reading and replacing the files the configurator writes (stdlib only)."""

from __future__ import annotations

from collections.abc import Mapping
import os
from pathlib import Path
import stat
import tempfile

from .model import OptionsError

UNREADABLE = object()


def read(path: Path):
    """The file's bytes; None when there is no file; UNREADABLE otherwise."""
    try:
        # Anything but a regular file is left alone: reading a named pipe
        # would wait for someone to write to it.
        if not stat.S_ISREG(os.stat(path).st_mode):
            return UNREADABLE
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError:
        return UNREADABLE


def check_target(path: Path) -> None:
    """Refuse to write where there is a link or anything else but a file."""
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        return
    except OSError as error:
        raise OptionsError(
            f"{path.name}: cannot be reached ({error.strerror}); nothing written"
        ) from None
    if stat.S_ISLNK(mode):
        raise OptionsError(
            f"{path.name}: is a link to another file, and this tool will not"
            " write through a link; nothing written"
        )
    if not stat.S_ISREG(mode):
        raise OptionsError(f"{path.name}: is not a file; nothing written")


def replace_files(contents: Mapping[Path, str]) -> None:
    """Replace each file with its new text, in the order given.

    Every new text is first written in full to a temporary file beside its
    target, so a failure before the first replacing leaves all the files as
    they were, and only the replacing itself is left to go wrong after it.
    """
    temporaries = []
    replaced = []
    path = None
    try:
        for path, text in contents.items():
            check_target(path)
            descriptor, temporary = tempfile.mkstemp(
                prefix=f".{path.name}-", dir=path.parent
            )
            temporaries.append(temporary)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(text.encode("utf-8"))
                stream.flush()
                os.fsync(stream.fileno())
            # mkstemp makes the file private; keep the mode the target had,
            # but let its owner read what was just written.
            mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
            os.chmod(temporary, mode | 0o400)
        for path, temporary in zip(contents, temporaries):
            os.replace(temporary, path)
            replaced.append(path)
    except OSError as error:
        if replaced:
            raise OptionsError(
                f"{replaced[0].name} was saved, but {path.name} was not"
                f" ({error.strerror}); run python3 scripts/configure-build.py"
                " --from-file to write it"
            ) from None
        raise OptionsError(
            f"{path.name}: cannot save ({error.strerror}); nothing written"
        ) from None
    finally:
        for temporary in temporaries:
            if os.path.exists(temporary):
                os.unlink(temporary)
