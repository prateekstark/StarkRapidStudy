#!/usr/bin/env bash
# Builds StarkRapidStudy as an Ubuntu package, installs it and pins it to the dock.
# Run it again after changing the code. It asks for your password once, to install the package.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
APP_ID="com.stark.StarkRapidStudy"
HOME_DATA="${XDG_DATA_HOME:-$HOME/.local/share}/starkrapidstudy"

desktop/build-deb.sh
version=$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml)
sudo apt-get install --reinstall -y "./dist/starkrapidstudy_${version}_all.deb"

# Lectures made from this folder stay where they are. The installed app uses the same ones.
mkdir -p "$HOME_DATA"
if [ -f data/study.db ] && [ ! -e "$HOME_DATA/data" ]; then
  ln -s "$ROOT/data" "$HOME_DATA/data"
  echo "Using the lectures in $ROOT/data"
fi
voice="${STARKTTS_DIR:-$ROOT/../StarkTTS}"
if [ -d "$voice" ] && [ ! -e "$HOME_DATA/StarkTTS" ]; then
  ln -s "$(realpath "$voice")" "$HOME_DATA/StarkTTS"
fi

# Stop servers that run older code. Finished pages are stored; a build goes on from its first missing page.
/usr/bin/starkrapidstudy --stop
for pid in $(pgrep -u "$(id -u)" -f 'python -m app\.server' || true); do
  if [ "$(readlink "/proc/$pid/cwd")" = "$ROOT" ]; then kill "$pid"; fi
done

# The Chrome shortcut that earlier versions of this script made would hide the installed app.
rm -f "$HOME/.local/bin/starkrapidstudy" \
      "$HOME/.local/share/applications/$APP_ID.desktop" \
      "$HOME/.local/share/icons/hicolor/scalable/apps/$APP_ID.svg" \
      "$HOME/.local/share/icons/hicolor/256x256/apps/$APP_ID.png"

echo "Installing the Python packages. The first time takes a few minutes."
/usr/bin/starkrapidstudy --setup

if gsettings list-schemas 2>/dev/null | grep -qx org.gnome.shell; then
  python3 - "$APP_ID.desktop" <<'PY'
import ast, subprocess, sys
get = subprocess.run(["gsettings", "get", "org.gnome.shell", "favorite-apps"], capture_output=True, text=True, check=True)
pinned = ast.literal_eval(get.stdout.strip().removeprefix("@as "))
if sys.argv[1] not in pinned:
    subprocess.run(["gsettings", "set", "org.gnome.shell", "favorite-apps", str([*pinned, sys.argv[1]])], check=True)
PY
fi
echo "Done. Open StarkRapidStudy from the dock or the app grid."
