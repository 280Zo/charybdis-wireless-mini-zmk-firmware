# Local ZMK Firmware Builds (Dockerized)

This setup provides a fast, containerized build environment for [ZMK Firmware](https://zmk.dev), allowing you to compile firmware locally without pushing changes to GitHub or installing any toolchains on your system.

- Rapid feedback loop for keymap and overlay changes
- No GitHub Actions delay
- No toolchain installation required
- Cross-platform, reproducible builds
- Build list read from `build.yaml` by `scripts/build_matrix.py`, the same script the GitHub Actions build uses
- Builds run in a sandbox copy of the repository
- ZMK Studio USB-UART support on central shields
- Firmware published under `firmwares/`, in a folder that comes from the build entry's `name`, with one folder per keymap inside it
- Previous firmware is cleared only after the build list has been checked against the shield and keymap files


## Quick Start

### 1. Prerequisites

Make sure you have:

- [Docker](https://docs.docker.com/get-docker/)
- [Docker Compose](https://docs.docker.com/compose/install/)
- This repository cloned on your host machine


### 2. Start the Build Container

The build follows `build.yaml` at the root of the repo. To choose what it builds, run `python3 scripts/configure-build.py` first; the [main README](../README.md#choose-what-to-build) explains the options.

```bash
docker-compose -f local-build/docker-compose.yml run --rm builder
```

### 3. Flash the Firmware

Firmware files are placed under the `firmwares/` directory at the root of the repo, as `firmwares/<folder>/<keymap>/<shield>.uf2` (for a stacked shield such as `charybdis_dongle prospector_adapter`, the first word). The folder comes from the entry's `name` in `build.yaml`: `bt` builds into `charybdis_bt`, `dongle_standard_nano` into `charybdis_dongle`, the `dongle_prospector_...` names into `charybdis_dongle_prospector_<board>_<variant>`, and any other name is used as the folder name as it is. The settings reset firmware is `firmwares/settings_reset.uf2`.

Each run replaces the previous build output: `firmwares/charybdis_*` and `firmwares/settings_reset.*` are cleared, and nothing else under `firmwares/` is touched. A folder from a name of your own that does not start with `charybdis_` is not cleared; a new build overwrites the files in it that have the same names.

Before clearing anything, the script reads the build list, checks the files each build in it needs, and copies the repository into the sandbox. The file check covers:

- the shield's overlay, `boards/shields/<shield>/<shield>.overlay`. For a stacked shield only the first word is checked there (`charybdis_dongle prospector_adapter` needs `boards/shields/charybdis_dongle/charybdis_dongle.overlay`); the shields stacked on it are not checked. `settings_reset` is ZMK's own shield and is checked under `zmk/app/boards/shields/settings_reset/` instead.
- the keymap, `config/keymaps/<keymap>.keymap` (not for `settings_reset`, which has none).
- every file in `extra_conf_files` and `extra_dtc_overlay_files`, under `config/`. A bare `.conf` name may also be a file in `config/charybdis/`, because the build copies those to the top of its config folder. With `ENABLE_USB_LOGGING=true`, the `dongle_prospector_features/` files are left out of the build and are not checked.

If one of these steps fails, the script says what is wrong (for missing files, all of them at once), exits with an error and leaves the previous firmware in place. A build that fails later, while compiling, has already cleared the previous output.


## Troubleshooting

### Drop into a shell in the build container

This will give you an interactive bash prompt with all dependencies loaded, so you can run or debug the script manually:

```bash
docker-compose -f local-build/docker-compose.yml run --rm --entrypoint bash builder
```

Once inside the shell, you can manually test/troubleshoot or you can execute the script manually:

```bash
bash ./local-build/build_setup.sh
```

### Runtime USB Logging

Enable USB logging to troubleshoot the firmware while it's running on the keyboard. This is disabled by default due to the significant negative impact on battery life, but can easily be enabled for testing through an environment variable in the build command:

```bash
ENABLE_USB_LOGGING=true docker-compose -f local-build/docker-compose.yml run --rm builder
```

When USB logging is enabled, local Prospector builds automatically skip optional Prospector display feature configs under `config/dongle_prospector_features/`. The base Prospector display/layout still builds, but diagnostics, Keyboard Knight, and the hidden extra are left out to keep the logging firmware flashable on the nice!nano.

Follow instructions [here](https://zmk.dev/docs/development/usb-logging) to see the log stream on your computer.

Since this is a split keyboard you'll have to change the tty device depending on what you want log output from (e.g. `ttyACM0` for dongle, `ttyACM1` for right side, and `ttyACM2` for left side.

To enable PMW3610 sensor debug logging, also uncomment `CONFIG_PMW3610_ALT_LOG_LEVEL_DBG=y` in the relevant shield conf.

### Local Module Testing

When you deliberately want to build whatever is already checked out in your local module folders use the `SKIP_WEST_UPDATE=true` environment variable:

```bash
SKIP_WEST_UPDATE=true docker-compose -f local-build/docker-compose.yml run --rm builder
```

Normal builds should not use this so `west update` can retrieve the pinned module
revisions from `config/west.yml`. Upstream branch changes do not change those pins.

If you manually copy Prospector development sources into `prospector-zmk-module/`,
keep `SKIP_WEST_UPDATE=true` until you are ready to replace that copy with the
manifest-selected revision. This flag skips updates; it does not disable the
cleanup of previous firmware output.

### Building From Another Build List

The list of firmware images to build comes from `build.yaml` at the root of the repo. To build from another file with the same layout and leave `build.yaml` alone, use the `BUILD_YAML` environment variable. The path is the one inside the container, where the repo is mounted at `/workspaces/zmk`:

```bash
BUILD_YAML=/workspaces/zmk/local-build/my-build.yaml docker-compose -f local-build/docker-compose.yml run --rm builder
```

To build everything a release contains, use the release list:

```bash
BUILD_YAML=/workspaces/zmk/release-build.yaml docker-compose -f local-build/docker-compose.yml run --rm builder
```

If `scripts/build_matrix.py` refuses the file (for example a value that is not plain text, or YAML that does not parse), the build stops with its message, builds nothing and leaves the previous firmware in place.

### File Ownership

The container runs as your user (UID/GID 1000 by default), so checkouts and
firmware files stay owned by you and no permissions are widened. If your IDs
differ, pass them in:

```bash
LOCAL_UID=$(id -u) LOCAL_GID=$(id -g) docker-compose -f local-build/docker-compose.yml run --rm builder
```

Workspaces created by older versions of this setup (which ran as root) need a
one-time ownership fix before the first build:

```bash
sudo chown -R "$(id -u):$(id -g)" .west zmk zephyr modules optional zmk-pmw3610-driver prospector-zmk-module firmwares local-build
```

Before a normal update, the script sets `core.fileMode=false` in existing
West-managed repositories so execute-bit-only changes left by older builds do not
block checkout. Git still detects source-content changes.

### Patched APDS9960 Zephyr Driver

The Prospector APDS9960 sensor builds expect Zephyr's stock APDS9960 driver to be disabled and the Prospector module replacement driver to be enabled.

The build script does not print these settings. To see what a build resolved, run it with `PRESERVE_BUILD_ARTIFACTS=true`; the generated configuration is then copied to `local-build/preserved-artifacts/<folder>/<keymap>/<shield>/config.txt`.

### Known Build Warnings

Two warnings come from ZMK's own code. They are expected and don't affect the firmware:

```text
warning: Deprecated symbol KSCAN is enabled.
```

```text
behavior_tap_dance.c:269:22: warning: initialization discards 'const' qualifier from pointer target type [-Wdiscarded-qualifiers]
```

### Build Logs

Check the build script output for any warnings or errors. Most of the times it's a simple missing shield/keymaps, but sometimes it'll be a valid build failures. To save the output to a file for parsing and review:

  ```bash
  docker-compose -f local-build/docker-compose.yml run --rm builder > logs.txt 2>&1
  ```


## More Resources

- [ZMK Documentation](https://zmk.dev/docs)
- [ZMK Dev Container Setup](https://zmk.dev/docs/development/local-toolchain/setup/container)
