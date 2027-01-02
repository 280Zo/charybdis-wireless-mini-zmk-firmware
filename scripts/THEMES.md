# Operator theme creator

Run `python3 scripts/theme-tweak.py` from this repository (or invoke its absolute
path from anywhere). Python 3 and a compatible Prospector module checkout are
required; no Python packages are installed.

The theme files are laid out like this:

```text
scripts/
  theme-tweak.py       # launcher
  theme_editor/        # helper package
  theme-previews/      # generated images, backups and renderer cache (Git-ignored)
  tests/              # tests
```

The preview directory is created on first use after confirmation. Existing outputs
under `local-build/theme-previews/` are not moved or deleted.

The default module source is `prospector-zmk-module/`, which the local build fills
in. Use `--module PATH` to edit and preview with a different checkout. That does
**not** change the module used by the firmware builder.
Paths are displayed relative to the repository or with neutral aliases such as
`<module>`, never as personal home-directory paths. A checkout with older,
unsupported palette definitions is rejected.

## Flow

- Use **↑/↓ and Enter** to choose a theme or **New**. New themes start with an
  independent copy of Default.
- A table of colors and the elements they apply to appears above the edit controls.
- **Edit colour** makes that same table selectable: **↑/↓** moves rows,
  **←/→** moves columns and **Enter** edits the highlighted color. It scrolls
  within the terminal and drops to a single column on narrow screens.
  Line mode uses the numbers shown in the table. Background stays fixed black.
  After you change a color, the table stays open with the cursor where it was, so
  you can pick another. **s** opens the normal save confirmation; canceling it
  returns to the table at the same highlight. **q** leaves color editing while
  keeping pending changes for Save/Discard/Cancel.
  **p** generates a static Preview directly from this table, including unsaved
  edits; press Enter afterward to resume at the same highlighted color.
  Enter `#RRGGBB`, `0xRRGGBB` or `RRGGBB`; WPM bars and the WPM number are separate
  table entries.
- **Import JSON** applies a validated color set to the current pending theme.
- **Preview** generates a static image of the pending colors without saving the
  theme. It shows progress, then the image path, and waits for Enter so the result
  does not scroll away. **Save** shows the pending diff/preview and asks first.
- **Build**, inside a theme, opens the full inclusion checklist, with **Select all**
  and **Clear**. At least one theme is required. **Done** confirms startup/selection
  before generating build input, then offers to start the local build (see
  [Building firmware](#building-firmware)). Excluded themes remain saved.
- **q** quits a clean session. Unsaved edits offer **Save / Discard / Cancel**;
  **Back** returns to theme selection. Choosing Build with unsaved edits asks about them first.
- Non-TTY input/output uses numbered line-mode menus. NO_COLOR disables color
  escapes; narrow terminals use a single color/description column pair.

Themes live in `config/dongle_prospector_operator_themes/themes.json`. Each custom
theme has a stable identity separate from its name. Built-in edits are stored as
overrides: source palettes are never rewritten. The final confirmed selection
generates `operator_themes.generated.h` beside the JSON; this build-required asset
must travel with your config. Do not edit the generated header by hand.

Each build starts on the theme chosen for it in `build.yaml`, if that theme is
included. Otherwise it starts on Default, or on another included theme when
Default is left out. Saved choices survive recoloring and reordering; removing
the saved theme falls back to startup. The first flash with identity-based storage
ignores old positional preferences once, without requiring a settings reset.

Names can be 1–24 ASCII letters, digits, spaces, hyphens or underscores. The black
background and box styling can't be edited. Editing Ember preserves its
rounded/translucent boxes; new themes copy Default's metadata as well as colors.

## Preview and safety

The script asks before creating its preview/backup directory (default:
`scripts/theme-previews/`, ignored by Git). Preview writes a normal image file: **no server,
localhost address, browser connection or background live updates**. The editor
prints the full image path and an encoded `file://` link; open either one in an
image viewer or browser, since nothing opens automatically. These paths are not
stored in source or saved theme data. The image stays after the editor exits.
Choose Preview again after edits to generate a new one.

With a compatible module, local CMake/compiler and the repository's LVGL
checkout, Preview generates a PNG from the real 280x240 firmware widgets and
fonts at 2x scale, including stats and the system-layer modifier row.
The first render compiles the host harness; later previews reuse LVGL and rebuild
only the palette-dependent object. Editing alone never runs the renderer. The
renderer never prepares/downloads dependencies or changes saved firmware input. This is
an LVGL screenshot, not a calibrated simulation of the physical panel.

If dependencies are unavailable, Preview makes an approximate SVG instead and
labels it as such. If rendering fails, it says so and does not save the theme.
Source/backup messages use neutral aliases; only the generated image location is
printed in full.

Each save backs up the previous input. Canceling before saving changes no theme
data; preview files may remain. If the files changed in the meantime, the save stops
rather than overwrite them. If writing the final library/header fails, the editor
rolls back its own writes.

## JSON import

Import accepts either a complete palette object in the same shape as a `custom[]` entry,
or a complete version-1 `themes.json` library (choose a theme from that library).
Only its colors are applied to the current pending theme: current ID, name,
box styling, other themes and build selection are preserved. Review and confirm
the import, then save separately. Importing never merges or replaces a library on its own.

Inputs must be regular UTF-8 JSON files, at most 1 MiB, with at most 16 nesting
levels and 256 themes/selected IDs. Duplicate keys, unknown fields, nonstandard
numbers, invalid types/IDs/colors and non-black backgrounds are rejected. URLs,
symlinks, pipes/devices and sensitive credential filenames are not read. Paths are
not expanded as shell commands or environment variables. YAML is not supported;
no YAML package is required.

## Building firmware

After the selection is confirmed and the build input is saved, the editor asks:

```text
Build firmware now with the local Docker build? Existing firmware under firmwares/ is kept in a dated folder. [y/N]:
```

Any answer other than `y` or `yes` starts nothing and moves nothing. The saved
themes and generated header stay ready for a build you start yourself later with
the steps in `local-build/README.md`.

If you answer yes, the editor does this, in order:

1. Moves existing firmware out of the way. Everything named `firmwares/charybdis_*`,
   `firmwares/settings_reset.*` or `firmwares/settings_reset_xiao.*` (the names the
   local build clears before it builds) goes into a new folder, `firmwares/before-theme-build-<YYYYMMDD-HHMMSS>/`,
   and that folder's name is printed. Nothing else under `firmwares/` is touched,
   and an existing folder is never reused. If the firmware cannot be moved, the
   editor says why, says whether anything was moved, and starts no build.
2. Runs the existing local build, `local-build/docker-compose.yml` →
   `local-build/build_setup.sh`, with this command and `SKIP_WEST_UPDATE=true`:

   ```text
   docker compose -f local-build/docker-compose.yml run --rm --pull never builder
   ```

   It builds everything listed in `build.yaml`, unless a `BUILD_YAML` setting in
   your environment selects another list (see `local-build/README.md`). Its output
   appears in the terminal as it runs.
3. Reports the result. On success the new firmware is in `firmwares/`. If the build
   fails, is interrupted or Docker could not be started, the editor says so and
   names the dated folder that holds the previous firmware, if anything was moved.

Once the question has been asked, the editor's exit status is:

- 0 if you answer no;
- 2 if the firmware could not be moved, the dated folder already exists, or Docker
  could not be started;
- 130 if you stop it with Ctrl-C, at the question or during the build, or if input
  ends at the question;
- otherwise the build's own exit status, which is 0 on success.

The build is offline. `--pull never` stops Docker from downloading the build image,
and `SKIP_WEST_UPDATE=true` makes the build use the module checkouts already on
this computer instead of updating them. A normal local build (see
`local-build/README.md`) therefore has to have run here once first; it downloads
both. The editor itself never downloads, commits, flashes or publishes firmware.

The editor does not ask and builds nothing (exit status 2) when:

- Docker is not installed. Build with the steps in `local-build/README.md` instead.
- The checkout in `prospector-zmk-module/` is too old to load generated themes.
  Run a normal local build once to update it.

The build always uses `prospector-zmk-module/`. Choosing another checkout with
`--module` changes editing and previews only.

Unit tests: `python3 -B -m unittest discover -s scripts/tests`.
Optional compile checks: set `OPERATOR_THEME_TEST_MODULE` to a compatible module
checkout and rerun that command with a local C compiler available.
For real screenshot pixel checks, also set `OPERATOR_THEME_RENDER_LVGL` to the local
LVGL checkout. Renderer output is generated and private; don't commit it.
