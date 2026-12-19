#!/usr/bin/env bash
# Install StarkRapidStudy as a pinned Ubuntu (GNOME) dock app.
# Afterwards: click the icon in the dock — no terminal, no ./run.sh.
# The launcher starts the local server only if it is not already running,
# then opens the app in its own Chrome window (no tabs, no browser chrome).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP_ID="com.stark.StarkRapidStudy"
BIN="$HOME/.local/bin/starkrapidstudy"
DESKTOP="$HOME/.local/share/applications/$APP_ID.desktop"
STATE="$HOME/.local/state/starkrapidstudy"
PORT="${STARKRAPIDSTUDY_PORT:-8460}"

mkdir -p "$(dirname "$BIN")" "$(dirname "$DESKTOP")" "$STATE" \
         "$HOME/.local/share/icons/hicolor/scalable/apps" \
         "$HOME/.local/share/icons/hicolor/256x256/apps"

# Icon: the web icon as scalable SVG, plus a PNG when a converter is around.
cp "$ROOT/web/icon.svg" "$HOME/.local/share/icons/hicolor/scalable/apps/$APP_ID.svg"
if command -v magick >/dev/null 2>&1; then
  magick -background none "$ROOT/web/icon.svg" -resize 256x256 \
    "$HOME/.local/share/icons/hicolor/256x256/apps/$APP_ID.png" 2>/dev/null || true
fi

# Launcher generated for this checkout, so it keeps working wherever the repo lives.
cat > "$BIN" <<EOF
#!/usr/bin/env bash
set -euo pipefail
ROOT="$ROOT"
SPORT="$PORT"
STATE="$HOME/.local/state/starkrapidstudy"
mkdir -p "\$STATE"

url=""
for p in \$(seq \$SPORT \$((SPORT + 9))); do
  if curl -fsS --max-time 2 "http://127.0.0.1:\$p/api/engines" >/dev/null 2>&1; then url="http://127.0.0.1:\$p"; break; fi
done

if [ -z "\$url" ]; then
  cd "\$ROOT"
  [ -d .venv ] || uv sync --python 3.12 --no-dev >>"\$STATE/server.log" 2>&1
  nohup env PYTHONPATH= .venv/bin/python -m app.server --port "\$SPORT" >>"\$STATE/server.log" 2>&1 &
  for _ in \$(seq 1 40); do
    for p in \$(seq \$SPORT \$((SPORT + 9))); do
      if curl -fsS --max-time 2 "http://127.0.0.1:\$p/api/engines" >/dev/null 2>&1; then url="http://127.0.0.1:\$p"; break 2; fi
    done
    sleep 1
  done
fi

[ -n "\$url" ] || { echo "StarkRapidStudy did not start. See \$STATE/server.log" >&2; exit 1; }
if [ "\${STARKRAPIDSTUDY_SERVER_ONLY:-}" = "1" ]; then echo "\$url"; exit 0; fi

if command -v google-chrome >/dev/null 2>&1; then
  exec google-chrome --app="\$url" --class=StarkRapidStudy --no-first-run \\
    --user-data-dir="\$STATE/chrome-profile"
elif command -v chromium >/dev/null 2>&1; then
  exec chromium --app="\$url" --class=StarkRapidStudy --no-first-run \\
    --user-data-dir="\$STATE/chrome-profile"
else
  exec xdg-open "\$url"
fi
EOF
chmod +x "$BIN"

cat > "$DESKTOP" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=StarkRapidStudy
GenericName=PDF Lectures
Comment=Turns a PDF into a narrated lecture that highlights what it explains
Exec=$BIN
Icon=$APP_ID
Terminal=false
Categories=Education;
Keywords=pdf;lecture;study;flashcards;tts;
StartupNotify=true
StartupWMClass=StarkRapidStudy
EOF

if command -v desktop-file-validate >/dev/null 2>&1; then
  desktop-file-validate "$DESKTOP" || echo "warning: desktop entry validation reported problems above" >&2
fi
command -v update-desktop-database >/dev/null 2>&1 && \
  update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true

# Pin to the dock when GNOME settings are available; otherwise the icon
# appears in the app grid after the next login and can be pinned from there.
if command -v gsettings >/dev/null 2>&1 && gsettings list-schemas 2>/dev/null | grep -qx org.gnome.shell; then
  python3 - "$APP_ID" <<'PY'
import subprocess, sys, ast
app = sys.argv[1]
try:
    current = ast.literal_eval(subprocess.run(
        ["gsettings", "get", "org.gnome.shell", "favorite-apps"],
        capture_output=True, text=True, check=True).stdout.strip() or "[]")
except Exception:
    current = []
entry = app if app.endswith(".desktop") else app + ".desktop"
current = [entry if a in (app, entry) else a for a in current]
if entry not in current:
    current.append(entry)
value = "[" + ", ".join(repr(a) for a in current) + "]"
subprocess.run(["gsettings", "set", "org.gnome.shell", "favorite-apps", value], check=True)
print("pinned to dock")
PY
else
  echo "note: GNOME dock settings not found — open the app grid, find StarkRapidStudy, and choose Pin to Dock."
fi

echo "Installed: $BIN"
echo "Desktop entry: $DESKTOP"
echo "Click StarkRapidStudy in your dock to open it. Server log: $STATE/server.log"
