<picture>
  <source media="(prefers-color-scheme: dark)" srcset="keymap-drawer/stacked/stacked-combos-animated-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="keymap-drawer/stacked/stacked-combos-animated-light.png">
  <img alt="QWERTY keymap with all layers and combos" src="keymap-drawer/stacked/stacked-combos-animated-dark.png">
</picture>

[![.github/workflows/build.yml](https://github.com/280Zo/charybdis-wireless-mini-zmk-firmware/actions/workflows/build.yml/badge.svg)](https://github.com/280Zo/charybdis-wireless-mini-zmk-firmware/actions/workflows/build.yml)
[![GitHub stars](https://img.shields.io/github/stars/280Zo/charybdis-wireless-mini-zmk-firmware?style=social)](https://github.com/280Zo/charybdis-wireless-mini-zmk-firmware)

## Intro

This repository offers pre-configured ZMK firmware. It's designed for the [Wireless Charybdis keyboards](https://github.com/280Zo/charybdis-wireless-mini-3x6-build-guide?tab=readme-ov-file), but is easy to adapt to other platforms. It supports Bluetooth/USB split and dongle builds, including Prospector dongles with displays, and uses ZMK's input listeners and processors for pointer and scroll behavior.

To get access to the latest Zephyr features in v4.1.0, the firmware currently uses a pinned ZMK development revision from the main branch. Once ZMK v0.4.0 is released and tested here, the firmware will be pinned to that release.

### Pinned versions

The versions every build uses are set in [config/west.yml](config/west.yml):

| Component | Pinned commit |
| --- | --- |
| ZMK development snapshot | [`4dd95d7`](https://github.com/zmkfirmware/zmk/commit/4dd95d7840eb3d5a3f59bb29fbf1ab054715ef85) |
| Zephyr 4.1.0 + ZMK fixes | [`10ba6d0`](https://github.com/zmkfirmware/zephyr/commit/10ba6d0cb38bc3d258775d27982f707599320085) |
| PMW3610 trackball driver ([280Zo/zmk-pmw3610-driver](https://github.com/280Zo/zmk-pmw3610-driver)) | [`f6e2343`](https://github.com/280Zo/zmk-pmw3610-driver/commit/f6e234367b22508b5c0a6bcc82437c64f320089b) |
| Prospector screen module | [`b1c512b`](https://github.com/280Zo/prospector-zmk-module/commit/b1c512b5ccee5b242ab56af1297e30ec9b5e442b) |

> **Why not the latest official Zephyr release?** ZMK doesn't support upstream
> Zephyr 4.4.x yet. A test build against Zephyr v4.4.2 failed before compiling:
> Zephyr 4.4 requires a `full_name` field in every board definition, and ZMK's own
> boards (including the nice!nano) don't have one. ZMK, including its latest `main`,
> builds with its own Zephyr branch, `v4.1.0+zmk-fixes`. The Zephyr commit above is
> the head of that branch and the version tested on hardware here. It will be
> reviewed when ZMK v0.4.0 is released or ZMK moves to a newer Zephyr.

The local build container is pinned by digest in
[local-build/docker-compose.yml](local-build/docker-compose.yml). Builds download
these exact versions, never newer ones. Pins are changed by hand after testing.

The setup tested on hardware is the Colemak layout with both dongle-connected
halves and a nice!nano Prospector dongle, with and without the light sensor
(Operator, diagnostics, Keyboard Knight and hidden extra enabled). The standard
dongle and the XIAO dongles were only checked by compiling them.

## Overview & Usage

The picture at the top shows the QWERTY keymap and its combos. To see all the layers check out the [full render](keymap-drawer/all_layers/all_layers.svg).


**Keyboard Layers**
| # | Layer      | Purpose                                                          |
| - | ---------- | ---------------------------------------------------------------- |
| 0 | **BASE**   | Standard typing with timeless home-row mods                      |
| 1 | **NUM**    | Combined digits + F-keys (tap for numbers, shift for functions)  |
| 2 | **NAV**    | Arrow keys, paging, Zellij controls, mouse pointer               |
| 3 | **SYM**    | Symbols, punctuation, and a couple of helpers                    |
| 4 | **GAME**   | Gaming layer (just key-codes, no mods)                           |
| 5 | **EXTRAS** | Shortcuts, functions & snippets                                  |
| 6 | **SLOW**   | Slower pointer for precise work                                  |
| 7 | **SCROLL** | Trackball scrolls vertically and horizontally                    |


**Home-Row Mods**
| Side                | Hold = Modifier              | Tap = Letter / Key  |
| ------------------- | ---------------------------- | ------------------- |
| Left                | **Gui / Alt / Shift / Ctrl** | `A S D F`           |
| Right               | **Ctrl / Shift / Alt / Gui** | `J K L ;`           |


**Combos**
| Trigger Keys              | Result                                  |
| ------------------------- | --------------------------------------  |
| `K17 + K18`                | **Caps Word** (one-shot words in CAPS) |
| `K12 + K23`                | Switch between **USB** and **Bluetooth** output |
| `K25 + K26`                | **Left Mouse Button**                  |
| `K26 + K27`                | **Middle Mouse Button**                |
| `K27 + K28`                | **Right Mouse Button**                 |
| `K38 + K39` (thumb cluster)| Hold for **EXTRAS**, double-tap for **BASE** |


**Prospector Display Dongle**

This repo includes builds for the **[Prospector ZMK screen dongle](https://github.com/280Zo/prospector-zmk-module)**.

<a href="https://github.com/280Zo/prospector-zmk-module"><img src="images/prospector-tour.png" width="400" alt="Prospector screen showing modifiers, Caps Word, brightness, and diagnostics"></a>

- The dongle can be a nice!nano v2 or a XIAO BLE.
- The Prospector case has been adapted in [OnShape](https://cad.onshape.com/documents/1ab8632c0729c14a80991694/w/0a5575e0aa91142d15642877/e/053f9ce9786904291254a911) to fit the nice!nano v2.
  There are also versions for the smaller APDS9960 ambient light sensor and for a lower-cost Waveshare non-touch screen (SKU 24382).
- APDS9960 sensor builds use the Prospector module's own driver, which reads ambient light only and works with the various APDS9960 sensor types.


**Other Highlights**
- **Timeless-inspired home row mods:** Based on [urob's](https://github.com/urob/zmk-config#timeless-homerow-mods) work and configured on the BASE layer.
- **Thumb-scroll mode:** Hold the left-most thumb button (K36) while moving the trackball to turn motion into scroll.
- **Precision cursor mode:** Double-tap, then hold K36 to drop the pointer speed, release to return to normal speed.
- **K37 - Multifunction**
  - Tap: Left mouse click
  - Tap & Hold: Layer 3 (symbols) while the key is held
  - Double-Tap & Hold: holds the left mouse button
  - Triple-Tap: Double mouse click
- **K38 - Multifunction**
  - Tap: Backspace
  - Hold: Layer 1 (numbers) while the key is held
  - Quick tap, then hold: Repeats Backspace instead of dropping into Layer 1
- **K11 - Ask an agent:** Types a request for Claude Code or OpenCode and leaves Enter to you. Tap for the `/wait-what` skill, double tap for the `second-opinion` agent, hold for the `evaluator` agent. Both agents come from [280Zo/second-opinion](https://github.com/280Zo/second-opinion). To change the text, edit [macros.dtsi](config/keymap_features/macros.dtsi).
- **Bluetooth profile quick-swap:** Jump to the EXTRAS layer and tap the BT-select keys to pair or switch among up to four saved hosts. To forget the selected host, press K00 and K11 together on the BASE layer.
- **Prospector display brightness controls:** Prospector builds can toggle between ambient-light and manual brightness control from the EXTRAS layer. On Colemak-DH, K04 brightens, K15 toggles auto/manual, and K16 dims.
- **PMW3610 low-power trackball sensor driver:** [280Zo/zmk-pmw3610-driver](https://github.com/280Zo/zmk-pmw3610-driver), a fork of [badjeff's driver](https://github.com/badjeff/zmk-pmw3610-driver)
  - Patched to prevent cursor jump on wake
- **Hold-tap side-aware triggers:** Each HRM key only becomes a modifier if the opposite half is active, preventing accidental holds while one-handed.
- **Timeless HRM with selective exceptions:** Base home-row mods use the timeless-style `balanced + hold-trigger-on-release` setup, while A, I, and O (on a Colemak-DH layout) keep tap-preferred variants to reduce accidental mod triggers during fast rolls.
- **ZMK Studio:** Supported on Bluetooth and the standard no-screen dongle builds for quick keymap adjustments. Prospector screen builds disable it to preserve RAM.


## Flash the Firmware

Download your choice of firmware from the [Releases page](https://github.com/280Zo/charybdis-wireless-mini-zmk-firmware/releases). Each release has `settings_reset.uf2`, `settings_reset_xiao.uf2` and one zip per combination, named `firmware-<set>-<keymap>.zip`. The keymap is `qwerty` or `colemak_dh`, and the set is one of these:

| Set | Hardware |
| --- | --- |
| `bt` | Two halves over Bluetooth, no dongle |
| `dongle_standard_nano` | nice!nano dongle without a screen |
| `dongle_prospector_nano_no_sensor` | Prospector dongle with a nice!nano |
| `dongle_prospector_nano_sensor` | Prospector dongle with a nice!nano and the APDS9960 light sensor |
| `dongle_prospector_xiao_no_sensor` | Prospector dongle with a XIAO BLE |
| `dongle_prospector_xiao_sensor` | Prospector dongle with a XIAO BLE and the APDS9960 light sensor |

The Prospector zips use the Operator layout with the Synthwave theme, and have the diagnostics page, Keyboard Knight and the hidden extra turned on. For anything else, [choose what to build](#choose-what-to-build) and build it yourself.

> [!IMPORTANT]
> On a nice!nano Prospector dongle, the clock (SCL) wire of the light sensor and the touch screen goes to D21. The module's [Hardware Wiring](https://github.com/280Zo/prospector-zmk-module#hardware-wiring) section has the full pin list.

Then flash it to your keyboard:

1. Unzip the firmware bundle
2. One at a time, plug the devices into the computer through USB
3. Double press the reset button on the board
4. The board will mount as a removable storage device
5. Copy the matching uf2 file into the storage device
6. It will take a moment, then it will unmount and restart itself
7. Repeat these steps for all devices

If your computer reports a failed copy, see ZMK's [Flashing Issues](https://zmk.dev/docs/troubleshooting/flashing-issues#file-transfer-error) page.

With a Prospector dongle on the Operator layout, you can power on the halves in any order. Each half tells the dongle which side it is, so the battery widget shows them on the correct side.

> [!NOTE]
> If you are flashing the firmware for the first time, or switching between the dongle and the Bluetooth/USB configuration, flash the reset firmware to all the devices first. Use `settings_reset.uf2` on a nice!nano and `settings_reset_xiao.uf2` on a XIAO BLE.


## Customization

### Change Keys With ZMK Studio

[ZMK Studio](https://zmk.studio/) changes the keymap while the keyboard is running, without a new build. It works with Bluetooth builds and the standard no-screen dongle build. The [ZMK documentation](https://zmk.dev/docs/features/studio) explains how to use it.

> [!NOTE]
> Prospector screen builds disable ZMK Studio to preserve RAM and improve stability with the display stack.

### Change Keys in the Keymap Files

Each key gets a behavior and, for most behaviors, a parameter such as a keycode. ZMK's [Keymaps & Behaviors](https://zmk.dev/docs/features/keymaps) page explains how they fit together, and there is a [list of all keycodes](https://zmk.dev/docs/codes).

Edit your keymap in [config/keymaps](config/keymaps), or the behaviors, combos, and macros that all keymaps share in [config/keymap_features](config/keymap_features). Then follow the instructions below to build and flash the firmware.

### Change the Trackball

Trackball settings live in three places:

- **Pointer speed and scrolling:** [charybdis_pointer.dtsi](config/trackball/charybdis_pointer.dtsi) holds the ZMK input processors for normal speed, the SLOW layer, and the SCROLL layer's speed and direction.
- **The sensor itself:** [charybdis_pmw3610.dtsi](boards/shields/charybdis_trackball/charybdis_pmw3610.dtsi) sets the CPI, the axis swap and inversion, and whether the sensor stays awake while the keyboard is active.
- **Report interval and power saving:** the `CONFIG_PMW3610_ALT_*` lines in the right half's conf file, [charybdis_right_bt.conf](boards/shields/charybdis_right_bt/charybdis_right_bt.conf) for Bluetooth builds or [charybdis_right_dongle.conf](boards/shields/charybdis_right_dongle/charybdis_right_dongle.conf) for dongle builds.

Rebuild and flash the firmware after a change.

### Make Your Own Theme

You can make your own color themes for the Operator layout of the Prospector dongle. See [scripts/THEMES.md](scripts/THEMES.md).


## Choose What to Build

[build.yaml](build.yaml) lists the firmware to build. The local build and a push to `main` on GitHub both follow it. You can fill it in from a menu or edit it by hand.

### Use the Build Menu

```bash
python3 scripts/configure-build.py
```

![The build menu in a terminal: the firmware sets on the left, the options of the highlighted set on the right](images/build-menu.svg)

It needs Python 3 and nothing else. Everything is on one screen:

- On the left are the seven sets of firmware, each on or off: a Prospector dongle on a nice!nano or a XIAO, each with or without the light sensor, the standard dongle, Bluetooth without a dongle, and the settings reset.
- On the right are the options of the highlighted set: its keymaps and, for a Prospector dongle, the layout, theme, texture and extras. Only the options that apply are shown.

| Key | What it does |
| --- | --- |
| Up, Down | Move |
| Space | Turn a set or an option on or off |
| Right, Enter | Open the options of a set |
| Left, Right | Change a value in the options |
| Tab | Switch sides |
| Esc | Go back to the sets |
| S | Save |
| B | Save, then run the local build |
| Q | Quit, asking first if there are unsaved changes |

Saving writes your choices to [build-options.json](build-options.json) and generates `build.yaml` from them. If you edited `build.yaml` by hand, the menu asks before overwriting it.

B builds offline with what is already on your computer, so run a [normal local build](local-build/README.md) once before you use it. Firmware from earlier builds is moved to a dated folder under `firmwares/` first.

### Use the Script Without the Menu

- `python3 scripts/configure-build.py --show` prints the saved choices.
- `python3 scripts/configure-build.py --check` says whether `build.yaml` matches `build-options.json`.
- `python3 scripts/configure-build.py --from-file` generates `build.yaml` from `build-options.json`. It doesn't ask before overwriting hand edits.

### Options in `build-options.json`

The menu fills in this file for you. If you edit it yourself, these are the values it accepts:

| Option | Values | Applies to |
| --- | --- | --- |
| `settings_reset` | `true`, `false` | The whole file |
| `kind` | `bt`, `dongle`, `prospector` | Every setup |
| `keymaps` | One or more file names from [config/keymaps](config/keymaps), without `.keymap` | Every setup |
| `dongle_board` | `nice_nano`, `xiao_ble` | Prospector |
| `sensor` | `none`, `apds9960` | Prospector |
| `layout` | `operator`, `classic`, `radii`, `field` | Prospector |
| `theme` | `ember`, `glacier`, `synthwave`, `sea_shells`, `github` | Operator layout, or `null` for its default colors |
| `theme` | `blue`, `green`, `red`, `purple` | Radii layout, or `null` for its default colors |
| `texture` | `dots`, `fine_grid`, `hatch` | Operator layout, or `null` for a plain background |
| `features` | `diagnostics`, `keyboard_knight`, `hidden_extra` | Prospector. `hidden_extra` needs `keyboard_knight` |

### Edit `build.yaml` by Hand

Each entry under `include:` is one set of firmware, built once for every keymap it lists. [release-build.yaml](release-build.yaml) has a complete entry for every set, including the XIAO ones.

#### Bluetooth

```yaml
  - name: bt
    board: nice_nano//zmk
    shield:
      - charybdis_left_bt
      - charybdis_right_bt
    keymap:
      - qwerty
      - colemak_dh
```

#### Standard Dongle Without a Screen

```yaml
  - name: dongle_standard_nano
    board: nice_nano//zmk
    shield:
      - charybdis_left_dongle
      - charybdis_right_dongle
      - charybdis_dongle
    keymap:
      - qwerty
      - colemak_dh
```

#### Prospector Dongle

This one is a nice!nano without the light sensor:

```yaml
  - name: dongle_prospector_nano_no_sensor
    board: nice_nano//zmk
    keymap:
      - qwerty
      - colemak_dh
    builds:
      - shield: charybdis_left_dongle
      - shield: charybdis_right_dongle
      - shield: "charybdis_dongle prospector_adapter"
        extra_conf_files:
          - dongle_prospector/dongle_prospector_common.conf
          - dongle_prospector_layouts/dongle_prospector_layout_operator.conf
          - dongle_prospector_operator_themes/dongle_prospector_operator_theme_synthwave.conf
          - dongle_prospector_features/dongle_prospector_feature_diagnostics.conf
          - dongle_prospector_features/dongle_prospector_feature_keyboard_knight.conf
          - dongle_prospector_features/dongle_prospector_feature_hidden_extra.conf
          - dongle_prospector/dongle_prospector_no_sensor.conf
        extra_dtc_overlay_files:
          - dongle_prospector/dongle_prospector_no_sensor.overlay
```

#### Prospector Options

The files under a Prospector dongle's `extra_conf_files` and `extra_dtc_overlay_files` select its options. Paths start from `config/`:

| Option | Where the files are | List them under |
| --- | --- | --- |
| Layout (exactly one) | [config/dongle_prospector_layouts](config/dongle_prospector_layouts) | `extra_conf_files` |
| Operator theme (one at most) | [config/dongle_prospector_operator_themes](config/dongle_prospector_operator_themes) | `extra_conf_files` |
| Operator texture (one at most) | [config/dongle_prospector_operator_textures](config/dongle_prospector_operator_textures) | `extra_conf_files` |
| Radii theme (one at most) | [config/dongle_prospector_themes](config/dongle_prospector_themes) | `extra_dtc_overlay_files` |
| Features | [config/dongle_prospector_features](config/dongle_prospector_features) | `extra_conf_files` |
| No light sensor | [dongle_prospector_no_sensor.conf](config/dongle_prospector/dongle_prospector_no_sensor.conf) and [dongle_prospector_no_sensor.overlay](config/dongle_prospector/dongle_prospector_no_sensor.overlay) | The `.conf` under `extra_conf_files`, the `.overlay` under `extra_dtc_overlay_files` |
| Light sensor | [dongle_prospector_sensor.conf](config/dongle_prospector/dongle_prospector_sensor.conf) | `extra_conf_files` |

If you switch from Operator to another layout, remove the Operator theme and texture lines too, or the build stops.

#### Prospector Features

- `diagnostics`: a diagnostics page you reach by swiping or with a key.
- `keyboard_knight`: an animated knight that sleeps at rest, guards during normal typing, and charges during fast typing.
- `hidden_extra`: the optional hidden display extra.

> [!NOTE]
> Local builds with `ENABLE_USB_LOGGING=true` leave these three features out so the logging firmware still fits on the nice!nano. The layout itself still builds.

#### Light Sensor Driver

Builds with the APDS9960 light sensor turn off Zephyr's own driver and use the one in the Prospector module, which handles the differences between APDS9960 sensors. [dongle_prospector_sensor.conf](config/dongle_prospector/dongle_prospector_sensor.conf) sets this:

```conf
CONFIG_APDS9960=n
CONFIG_PROSPECTOR_APDS9960=y
```


## Build the Firmware

Build it on your own computer or on GitHub.

### Build on Your Computer

1. Clone this repo
2. Change the keymap or settings you want, and [choose what to build](#choose-what-to-build)
3. Follow the instructions in the [local-build README](local-build/README.md)
4. The firmware will be in the `firmwares` folder

### Build on GitHub

1. Fork this repo. If it's useful to you, please star it too. Stars help other Charybdis builders find it.
2. Change the keymap or settings you want, and [choose what to build](#choose-what-to-build)
3. Push the changes to `main` and confirm the workflows are running
4. The firmware will be in the artifacts of the workflow run


## Build a Release

Releases have their own list, so your choice in `build.yaml` doesn't change what a release contains:

| File | Generated from | Built by |
| --- | --- | --- |
| [build.yaml](build.yaml) | [build-options.json](build-options.json) | The local build and pushes to `main` |
| [release-build.yaml](release-build.yaml) | [release-options.json](release-options.json) | Tags that start with `v` |

This works the same way in a fork.

### Change What a Release Contains

Open the menu on the release files:

```bash
python3 scripts/configure-build.py --options release-options.json --build-yaml release-build.yaml
```

You can also edit `release-options.json` and run the same command with `--from-file` at the end. `--check` at the end says whether the two files match. Commit both files.

### Start a Build by Hand on GitHub

1. Open the Actions tab and select **Build and Release ZMK Firmware**
2. Select **Run workflow** and pick a branch
3. Pick `build.yaml` or `release-build.yaml` as the build list, and start the run

A run on a branch only makes artifacts, so you can try the release list before you tag it. A run on a tag always builds `release-build.yaml` and publishes a release, whichever list you pick.


## Credits

- [badjeff](https://github.com/badjeff) for the PMW3610 ZMK driver used as the basis for the trackball sensor integration
- [carrefinho](https://github.com/carrefinho) for the original [Prospector](https://github.com/carrefinho/prospector) hardware and the [Prospector ZMK module](https://github.com/carrefinho/prospector-zmk-module/tree/feat/new-status-screens) this repo adapts for Charybdis dongles
- [eigatech](https://github.com/eigatech) for prior Charybdis dongle work and useful reference patterns around split trackball/input-listener integration
- [nickcoutsos](https://github.com/nickcoutsos/keymap-editor) for the browser-based keymap editor workflow
- [caksoylar](https://github.com/caksoylar/keymap-drawer) for the keymap rendering workflow and physical layout conversion tooling
- [urob](https://github.com/urob/zmk-config#timeless-homerow-mods) for the timeless home-row mod approach this keymap builds on and the stacked layer SVG inspiration
