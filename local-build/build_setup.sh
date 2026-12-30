#!/usr/bin/env bash
# build_zmk_locally.sh - Build ZMK firmware locally based on the matrix created from build.yaml

set -euo pipefail
START_TIME=$(date +%s)

# --- CONFIGURABLE SETTINGS ---
ENABLE_USB_LOGGING="${ENABLE_USB_LOGGING:-false}" # Set to "true" to enable USB logging in the firmware
SKIP_WEST_UPDATE="${SKIP_WEST_UPDATE:-false}"     # Set to "true" to build with current local module checkouts
REPO_ROOT="${REPO_ROOT:-$PWD}"                     # path to original repo root
BUILD_YAML="${BUILD_YAML:-$REPO_ROOT/build.yaml}"  # build list to expand; another file with the same layout also works
# Where firmwares/ and local-build/preserved-artifacts/ are written. The
# container mounts the repo at the default; the tests point it at a temporary tree.
OUTPUT_ROOT="${OUTPUT_ROOT:-/workspaces/zmk}"
SHIELD_PATH="${SHIELD_PATH:-boards/shields}"       # where shield folders live relative to repo root
CONFIG_PATH="${CONFIG_PATH:-config}"               # where configs live
FALLBACK_BINARY="${FALLBACK_BINARY:-bin}"          # fallback firmware extension
# Set to "true" to copy generated zephyr.dts/.config out of Docker /tmp before
# the --rm container exits. These copies land in the mounted repo under
# local-build/preserved-artifacts.
PRESERVE_BUILD_ARTIFACTS="${PRESERVE_BUILD_ARTIFACTS:-${PRESERVE_BUILD_DIRS:-false}}"

# The builds run from inside the sandbox, so a relative output root would point
# into it, and the new firmware would be removed with the sandbox.
if [[ "$OUTPUT_ROOT" != /* ]]; then
  echo "[ERROR] OUTPUT_ROOT must be an absolute path, not \"$OUTPUT_ROOT\"" >&2
  exit 1
fi

# --- ZMK WORKSPACE ---
echo ""
echo "=== SETUP ZMK WORKSPACE ==="
printf 'Build options:\n'
printf '  Build list                 : %s\n' "$BUILD_YAML"
printf '  USB logging                : %s\n' "$ENABLE_USB_LOGGING"
printf '  Skip west update           : %s\n' "$SKIP_WEST_UPDATE"
printf '  Preserve build artifacts   : %s\n' "$PRESERVE_BUILD_ARTIFACTS"

# Only init if not already initialized (i.e., .west folder doesn't exist)
if [ ! -d ".west" ]; then
    echo "    Initializing west workspace..."
    west init -l config
fi

# Update to fetch all modules and dependencies
if [[ "$SKIP_WEST_UPDATE" == "true" ]]; then
    echo "Skipping west update; using current local module checkouts."
else
    # Workspaces from older builds had execute bits changed by chmod; ignore them.
    west forall -c 'git config core.fileMode false' 2>/dev/null || true
    echo "Updating west modules..."
    west update
fi

# Set environment variables in the current shell
echo "Preparing Zephyr build environment..."
west zephyr-export

# # Debug: confirm checkout
# echo "    West workspace ready. Project structure:"
# west list

# Read the build list with the script the GitHub Actions build also uses.
# Its output goes through a variable: a process substitution would hide the
# exit status, and a build.yaml the script refuses must stop the build here.
echo "Generating build matrix for each board, shield, and keymap combination in build.yaml..."
if ! matrix_lines=$(python3 "$REPO_ROOT/scripts/build_matrix.py" --file "$BUILD_YAML" --format lines); then
  echo "[ERROR] Could not read the build list from $BUILD_YAML" >&2
  exit 1
fi

build_records=()
if [[ -n "$matrix_lines" ]]; then
  mapfile -t build_records <<<"$matrix_lines"
fi

if [ ${#build_records[@]} -eq 0 ]; then
  echo "[WARN] No build entries defined in build.yaml"
  exit 0
fi

# One record per build. The fields are separated by the unit separator, so
# an empty one (no keymap, no extra files) keeps its place.
read_record() {
  IFS=$'\x1f' read -r entry_format entry_board shield target entry_keymap conf_joined overlay_joined <<<"$1"

  # The two file lists arrive joined with ";". An empty list gives an empty array.
  IFS=';' read -r -a entry_extra_conf_files <<<"$conf_joined"
  IFS=';' read -r -a entry_extra_dtc_overlay_files <<<"$overlay_joined"
}

# With USB logging, the optional Prospector feature configs are left out of the build.
dropped_for_usb_logging() {
  [[ "$ENABLE_USB_LOGGING" == "true" && "$1" == dongle_prospector_features/* ]]
}

# Whether a build will find an extra file: in the config folder, or, for a bare
# *.conf name, among the charybdis/ files install_configs copies to its top level.
config_file_exists() {
  if [ -f "$REPO_ROOT/$CONFIG_PATH/$1" ]; then
    return 0
  fi
  [[ "$1" != */* && "$1" == *.conf && -f "$REPO_ROOT/$CONFIG_PATH/charybdis/$1" ]]
}

# --- BUILD LIST CHECK ---
# Runs before the sandbox copy and before the previous firmware is cleared: a
# list that cannot be built must leave the old files in place. Every problem
# is listed, not only the first.
build_problems=()

note_problem() {
  local known
  for known in "${build_problems[@]}"; do
    if [[ "$known" == "$1" ]]; then
      return 0
    fi
  done
  build_problems+=("$1")
}

for record in "${build_records[@]}"; do
  read_record "$record"

  if [[ "$shield" == "settings_reset" ]]; then
    # Upstream ZMK shield; it has no keymap of ours.
    if [ ! -f "$REPO_ROOT/zmk/app/boards/shields/settings_reset/settings_reset.overlay" ]; then
      note_problem "Shield \"$shield\": no overlay at zmk/app/boards/shields/settings_reset/settings_reset.overlay"
    fi
  else
    # The target is the first word of the shield; any further words are stacked
    # on it (e.g. "charybdis_dongle prospector_adapter"). It needs its own overlay.
    if [ ! -f "$REPO_ROOT/boards/shields/$target/$target.overlay" ]; then
      note_problem "Shield \"$shield\": no overlay at boards/shields/$target/$target.overlay"
    fi

    if [ ! -f "$REPO_ROOT/$CONFIG_PATH/keymaps/${entry_keymap}.keymap" ]; then
      note_problem "Keymap \"$entry_keymap\": no file at $CONFIG_PATH/keymaps/${entry_keymap}.keymap"
    fi
  fi

  for conf_file in "${entry_extra_conf_files[@]}"; do
    if dropped_for_usb_logging "$conf_file"; then
      continue
    fi
    if ! config_file_exists "$conf_file"; then
      note_problem "Extra conf file \"$conf_file\": no file at $CONFIG_PATH/$conf_file"
    fi
  done

  for overlay_file in "${entry_extra_dtc_overlay_files[@]}"; do
    if ! config_file_exists "$overlay_file"; then
      note_problem "Extra overlay file \"$overlay_file\": no file at $CONFIG_PATH/$overlay_file"
    fi
  done
done

if [ ${#build_problems[@]} -gt 0 ]; then
  for problem in "${build_problems[@]}"; do
    echo "[ERROR] $problem" >&2
  done
  echo "[ERROR] $BUILD_YAML asks for builds whose files are missing. Nothing was built and the previous firmware was left in place." >&2
  exit 1
fi


# --- SANDBOX SETUP FUNCTION ---
# One sandbox serves every build of this run; the EXIT trap removes it.
SANDBOX_ROOT=""

cleanup_sandbox() {
  # Keep the status the script is ending with: cleanup must not change it.
  local status=$?
  trap - EXIT

  # SANDBOX_ROOT is empty until mktemp has made the directory, and rm only
  # ever gets that directory.
  if [[ -n "$SANDBOX_ROOT" && -d "$SANDBOX_ROOT" ]]; then
    echo "Cleaning up sandbox..."
    rm -rf -- "$SANDBOX_ROOT" || echo "[WARN] Could not remove sandbox: $SANDBOX_ROOT" >&2
  fi

  exit "$status"
}
trap cleanup_sandbox EXIT

setup_sandbox() {
  # Copy in zmk base repo to the sandbox
  echo ""
  echo "=== PREPARING SANDBOX ==="

  SANDBOX_ROOT=$(mktemp -d)
  echo "Copying repository into sandbox root"

  # Copy in the files from the original repo to the sandbox for modules and
  # imports, without the top-level folders no build reads. --anchored and the
  # ./ prefix tie each exclude to the top level: tar patterns match at any
  # depth by default, which would also strip the .git and docs folders inside
  # zephyr/, zmk/ and modules/. --anchored only applies to the excludes after it.
  tar -C "$REPO_ROOT" --anchored \
    --exclude=./.git \
    --exclude=./firmwares \
    --exclude=./docs \
    --exclude=./node_modules \
    --exclude=./venv \
    --exclude=./local-build \
    --exclude=./.superpowers \
    --exclude=./keymap-drawer \
    --exclude=./.github \
    --exclude=./.pmb \
    --exclude=./.claude \
    --exclude=./.ruff_cache \
    -cf - . | tar -C "$SANDBOX_ROOT" -xf -

  cd "$SANDBOX_ROOT/zmk"
}

# --- CONFIG INSTALL FUNCTION ---
install_configs() {
  # Copy all configs to the sandboxed zmk app path
  # This will allow #include directives to be the same as they are in the repo.
  # Done afresh for every build, so no build sees a keymap copied in for an earlier one.
  printf 'Installing configs\n'
  NEW_CONFIG_PATH="$SANDBOX_ROOT/zmk/app/config"
  rm -rf "$NEW_CONFIG_PATH"
  mkdir -p "$NEW_CONFIG_PATH"
  cp -r "$SANDBOX_ROOT/$CONFIG_PATH"/* "$NEW_CONFIG_PATH/"

  # Copy charybdis/ conf files to top-level config location so ZMK finds them.
  for f in "$SANDBOX_ROOT/$CONFIG_PATH/charybdis/"*.conf; do
    # An if, not "[ -f ] && cp": as the last command here, a false test would
    # become the function's status and stop the script.
    if [ -f "$f" ]; then
      cp "$f" "$NEW_CONFIG_PATH/$(basename "$f")"
    fi
  done
}

# Copy first, clear second: a copy that fails must not cost the previous firmware.
setup_sandbox

# Clear previous firmware output only (other folders under firmwares/ are kept).
# Nothing above this line removes firmware.
rm -rf "$OUTPUT_ROOT"/firmwares/charybdis_* "$OUTPUT_ROOT"/firmwares/settings_reset.*
rm -rf "$OUTPUT_ROOT"/firmwares/settings_reset_xiao.*


# --- BUILD FIRMWARE FUNCTION ---
build_firmware() {
  local shield="$1"
  local target="$2"
  local board="$3"
  local keymap="${4:-}"

  local build_dir
  build_dir=$(mktemp -d)

  printf '\n=== BUILDING FIRMWARE ===\n'
  printf 'Build Context:\n'
  printf '  Shield : %s\n' "$shield"
  printf '  Target : %s\n' "$target"
  if [[ -n "$keymap" ]]; then
    printf '  Keymap : %s\n' "$keymap"
  fi
  printf '  Board  : %s\n' "$board"
  printf "\n"

  printf 'Build Directory:\n'
  printf '  %s\n' "$build_dir"

  # Apply studio-rpc-usb-uart to USB central shields only.
  # charybdis_right_bt is the central in BT split mode.
  # charybdis_dongle is the central in dongle mode.
  # Skip when USB logging is enabled since both use USB CDC and conflict.
  local extra_snippet=""
  if [[ "$ENABLE_USB_LOGGING" != "true" ]] && [[ "$target" == "charybdis_right_bt" || "$target" == "charybdis_dongle" ]]; then
    extra_snippet="-S studio-rpc-usb-uart"
  fi

  # Enable USB logging if specified at the top of this script
  local usb_logging_snippet=""
  if [[ "$ENABLE_USB_LOGGING" == "true" ]]; then
    usb_logging_snippet="-S zmk-usb-logging"
  fi

  # Pass the boards/ module so ZMK can discover the custom shields,
  # and the pmw3610 driver module.
  local zmk_load_arg="-DZMK_EXTRA_MODULES=$SANDBOX_ROOT/boards;$SANDBOX_ROOT/zmk-pmw3610-driver;$SANDBOX_ROOT/prospector-zmk-module"
  local extra_conf_arg=()
  local extra_dtc_overlay_arg=()

  if [ ${#entry_extra_conf_files[@]} -gt 0 ]; then
    local extra_conf_paths=()
    local conf_file
    for conf_file in "${entry_extra_conf_files[@]}"; do
      extra_conf_paths+=("$NEW_CONFIG_PATH/$conf_file")
    done
    extra_conf_arg=("-DEXTRA_CONF_FILE=$(IFS=';'; echo "${extra_conf_paths[*]}")")
  fi

  if [ ${#entry_extra_dtc_overlay_files[@]} -gt 0 ]; then
    local extra_dtc_overlay_paths=()
    local overlay_file
    for overlay_file in "${entry_extra_dtc_overlay_files[@]}"; do
      extra_dtc_overlay_paths+=("$NEW_CONFIG_PATH/$overlay_file")
    done
    extra_dtc_overlay_arg=("-DEXTRA_DTC_OVERLAY_FILE=$(IFS=';'; echo "${extra_dtc_overlay_paths[*]}")")
  fi

  # For stacked shields (space-separated, e.g. "charybdis_dongle prospector_adapter"),
  # -DSHIELD must be the full stacked string. Substitute the discovered target overlay
  # name in place of the primary shield token in case they differ.
  local dshield
  if [[ "$shield" == *" "* ]]; then
    local primary="${shield%% *}"
    dshield="${shield/$primary/$target}"
  else
    dshield="$target"
  fi

  # Run the build
  west build --pristine -s "$SANDBOX_ROOT/zmk/app" \
    -d "$build_dir" \
    -b "$board" \
    $extra_snippet \
    $usb_logging_snippet \
    -- \
      -DZMK_CONFIG="$NEW_CONFIG_PATH" \
      -DSHIELD="$dshield" \
      "${extra_conf_arg[@]}" \
      "${extra_dtc_overlay_arg[@]}" \
      $zmk_load_arg \

  echo ""

  # Determine the artifact type to copy (prefer .uf2, fallback to specified binary type)
  local artifact_src=""
  local artifact_ext=""
  if [ -f "$build_dir/zephyr/zmk.uf2" ]; then
    artifact_src="$build_dir/zephyr/zmk.uf2"
    artifact_ext="uf2"
  elif [ -f "$build_dir/zephyr/zmk.${FALLBACK_BINARY}" ]; then
    artifact_src="$build_dir/zephyr/zmk.${FALLBACK_BINARY}"
    artifact_ext="$FALLBACK_BINARY"
  else
    echo "[WARN] No firmware artifact found for ${target}-${keymap}-${board}"
    return 1
  fi

  echo "=== PUBLISHING ARTIFACT & CLEANING UP ==="
  # Map the entry format to the correct directory name:
  # "bt"                - use charybdis_bt
  # "dongle_standard_nano" - use charybdis_dongle
  # Prospector entries  - use charybdis_dongle_prospector_<board>_<variant>
  # anything else       - just use the original format name
  case "$entry_format" in
    bt)                format_dir="charybdis_bt" ;;
    dongle_standard_nano)   format_dir="charybdis_dongle" ;;
    dongle_prospector_no_sensor|dongle_prospector_nano_no_sensor)
      format_dir="charybdis_dongle_prospector_nice_nanov2_no_sensor"
      ;;
    dongle_prospector_sensor|dongle_prospector_nano_sensor)
      format_dir="charybdis_dongle_prospector_nice_nanov2_sensor"
      ;;
    dongle_prospector_xiao_no_sensor)
      format_dir="charybdis_dongle_prospector_xiao_no_sensor"
      ;;
    dongle_prospector_xiao_sensor)
      format_dir="charybdis_dongle_prospector_xiao_sensor"
      ;;
    *)                 format_dir="$entry_format" ;;
  esac

  # Publish the firmware artifact to the correct directory and set permissions
  local dest
  local firmwares_format_dir
  # Set for every build: the preserved artifacts below use it for settings_reset too.
  local dir_suffix="${keymap:-${shield}_no_keymap}"

  if [[ "$shield" == "settings_reset" ]]; then
    # Reset firmware goes at top-level (no folder)
    firmwares_dir="$OUTPUT_ROOT/firmwares"
    mkdir -p "$firmwares_dir"
    if [[ "$board" == xiao_ble* ]]; then
      dest="$firmwares_dir/settings_reset_xiao.${artifact_ext}"
    else
      dest="$firmwares_dir/settings_reset.${artifact_ext}"
    fi
  else
    # Normal builds are structured by format/keymap
    local firmwares_format_dir="$OUTPUT_ROOT/firmwares/${format_dir}"
    firmwares_dir="${firmwares_format_dir}/${dir_suffix}"

    mkdir -p "$firmwares_dir"
    dest="$firmwares_dir/${target}.${artifact_ext}"
  fi
  
  printf 'Source: %s\n' "$artifact_src"
  printf 'Destination: %s\n' "$dest"
  cp "$artifact_src" "$dest"

  if [[ "$PRESERVE_BUILD_ARTIFACTS" == "true" ]]; then
    local debug_dir="$OUTPUT_ROOT/local-build/preserved-artifacts/${format_dir}/${dir_suffix}/${target}"

    printf 'Preserving generated build artifacts for troubleshooting...\n'
    rm -rf "$debug_dir"
    mkdir -p "$debug_dir"

    cp "$build_dir/zephyr/zephyr.dts" "$debug_dir/zephyr.dts"
    cp "$build_dir/zephyr/.config" "$debug_dir/config.txt"

    if [ -f "$build_dir/zephyr/include/generated/zephyr/devicetree_generated.h" ]; then
      cp "$build_dir/zephyr/include/generated/zephyr/devicetree_generated.h" "$debug_dir/devicetree_generated.h"
    fi

    if [ -f "$build_dir/zephyr/dts.cmake" ]; then
      cp "$build_dir/zephyr/dts.cmake" "$debug_dir/dts.cmake"
    fi

    printf 'Preserved build artifacts: %s\n' "$debug_dir"
  fi
}

for record in "${build_records[@]}"; do
  read_record "$record"

  if [[ "$ENABLE_USB_LOGGING" == "true" ]]; then
    filtered_extra_conf_files=()
    for conf_file in "${entry_extra_conf_files[@]}"; do
      if dropped_for_usb_logging "$conf_file"; then
        printf '[INFO] USB logging enabled; skipping Prospector feature config: %s\n' "$conf_file"
      else
        filtered_extra_conf_files+=("$conf_file")
      fi
    done
    entry_extra_conf_files=("${filtered_extra_conf_files[@]}")
  fi

  install_configs

  if [[ "$shield" == "settings_reset" ]]; then
    echo "Using upstream settings_reset shield"

    # Patch the settings_reset overlay mock kscan with a single entry so GCC stops warning about zero length.
    # Only the settings_reset shield reads this file, so the other builds in the same sandbox are not affected.
    reset_overlay="$SANDBOX_ROOT/zmk/app/boards/shields/settings_reset/settings_reset.overlay"
    sed -i 's/rows = <0>;/rows = <1>;/' "$reset_overlay"
    sed -i 's/events = <>;/events = <0>;/' "$reset_overlay"

    # Build once without a keymap for settings_reset shield (upstream ZMK shield).
    build_firmware "$shield" "$target" "$entry_board"
  else
    # Copy the keymap named after the shield so ZMK's cmake finds it by exact match.
    # The build list check above has already found the shield's overlay and this file.
    cp "$NEW_CONFIG_PATH/keymaps/${entry_keymap}.keymap" "$NEW_CONFIG_PATH/${target}.keymap"
    build_firmware "$shield" "$target" "$entry_board" "$entry_keymap"
  fi

  echo ""
done

# --- CALCULATE EXECUTION TIME ---
END_TIME=$(date +%s)
ELAPSED=$(( END_TIME - START_TIME ))
MINUTES=$(( ELAPSED / 60 ))
SECONDS=$(( ELAPSED % 60 ))
echo "=== BUILD COMPLETE ==="
echo "${MINUTES}m ${SECONDS}s @ $(date '+%Y-%m-%d %H:%M:%S')"
echo ""
