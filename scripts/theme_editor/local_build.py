"""Start the offline local firmware build, keeping existing firmware (stdlib only)."""

from datetime import datetime
import os
from pathlib import Path
import shutil
import subprocess
import sys


def module_loads_generated_themes(firmware: Path) -> bool:
    shield = "prospector-zmk-module/boards/shields/prospector_adapter/CMakeLists.txt"
    try:
        text = (firmware / shield).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return "operator_themes.generated.h" in text


def set_aside_firmware(firmware: Path, now):
    """Move what the local build would delete into a new dated folder.

    Returns the folder as shown to the user, or None when nothing had to move.
    """
    firmwares = firmware / "firmwares"
    name = "firmwares/before-theme-build-" + now().strftime("%Y%m%d-%H%M%S")
    try:
        if firmwares.is_symlink():
            raise RuntimeError("firmwares/ is a link, not a folder; it was left alone.")
        if not firmwares.is_dir():
            return None
        # The same names local-build/build_setup.sh clears before it builds.
        old = sorted(
            entry
            for entry in firmwares.iterdir()
            if entry.name.startswith(("charybdis_", "settings_reset.", "settings_reset_xiao."))
        )
        if not old:
            return None
        (firmware / name).mkdir()
    except FileExistsError:
        raise RuntimeError(
            name + " already exists, so existing firmware was not moved. Try again."
        ) from None
    except OSError as error:
        raise RuntimeError(
            "Existing firmware could not be moved to "
            + name
            + " ("
            + (error.strerror or "unknown error")
            + "). Nothing was moved."
        ) from None
    try:
        for entry in old:
            # A rename moves a link itself, never what it points to.
            entry.rename(firmware / name / entry.name)
    except OSError as error:
        raise RuntimeError(
            "Existing firmware could not all be moved to "
            + name
            + " ("
            + (error.strerror or "unknown error")
            + "). Anything already moved is in that folder."
        ) from None
    return name


def run_build(
    firmware: Path,
    run=subprocess.run,
    which=shutil.which,
    ask=input,
    now=datetime.now,
):
    """Ask, then build with local-build/docker-compose.yml in `firmware`.

    Returns the builder's exit code, 0 when the answer was no, and 2 when
    the build could not be started.
    """
    if which("docker") is None:
        print("Docker was not found. Build with the steps in local-build/README.md.")
        return 2
    if not module_loads_generated_themes(firmware):
        print(
            "The module checkout in prospector-zmk-module/ does not load generated "
            "themes. Run a normal local build once to update it."
        )
        return 2
    if ask(
        "Build firmware now with the local Docker build? Existing firmware under "
        "firmwares/ is kept in a dated folder. [y/N]: "
    ).strip().lower() not in ("y", "yes"):
        print("No build was started.")
        return 0
    try:
        kept = set_aside_firmware(firmware, now)
    except RuntimeError as problem:
        print(problem)
        print("No build was started.")
        return 2
    if kept:
        print("Existing firmware was moved to " + kept + ".")
    sys.stdout.flush()
    try:
        # SKIP_WEST_UPDATE and --pull never keep the build from downloading.
        code = run(
            [
                "docker",
                "compose",
                "-f",
                str(firmware / "local-build/docker-compose.yml"),
                "run",
                "--rm",
                "--pull",
                "never",
                "builder",
            ],
            cwd=firmware,
            env={**os.environ, "SKIP_WEST_UPDATE": "true"},
        ).returncode
    except OSError:
        print("Docker could not be started.")
        if kept:
            print("No build was started; the previous firmware is in " + kept + ".")
        else:
            print("No build was started.")
        return 2
    except BaseException:
        # Ctrl-C included: the caller reports the stop, this says where things are.
        if kept:
            print(
                "\nThe build did not finish; the previous firmware is in " + kept + "."
            )
        raise
    if code == 0:
        print("Firmware is in firmwares/.")
    elif kept:
        print("The build failed; the previous firmware is in " + kept + ".")
    else:
        print("The build failed.")
    return code
