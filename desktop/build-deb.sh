#!/bin/sh
# Builds dist/starkrapidstudy_<version>_all.deb. It holds the code only: no PDFs, lectures or keys.
set -eu
cd "$(dirname "$0")/.."
version=$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml)

root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
chmod 755 "$root"
share="$root/usr/share/starkrapidstudy"
icons="$root/usr/share/icons/hicolor"
install -Dm755 desktop/starkrapidstudy.py "$root/usr/bin/starkrapidstudy"
install -Dm644 desktop/starkrapidstudy-lock@.service -t "$root/usr/lib/systemd/system"
install -Dm644 desktop/starkrapidstudy-lock.pam "$root/etc/pam.d/starkrapidstudy-lock"
install -Dm644 desktop/50-starkrapidstudy.rules -t "$root/usr/share/polkit-1/rules.d"
install -Dm644 desktop/starkrapidstudy.desktop "$root/usr/share/applications/com.stark.StarkRapidStudy.desktop"
install -Dm644 web/icon.svg "$icons/scalable/apps/com.stark.StarkRapidStudy.svg"
mkdir -p "$share" "$root/DEBIAN" dist
cp -r app web pyproject.toml uv.lock "$share"
find "$share" -name __pycache__ -prune -exec rm -rf {} +
chmod -R u=rwX,go=rX "$share"

cat > "$root/DEBIAN/control" <<EOF
Package: starkrapidstudy
Version: $version
Architecture: all
Maintainer: StarkRapidStudy <noreply@github.com>
Depends: cage, kbd, python3-gi, gir1.2-gtk-3.0, gir1.2-webkit2-4.1, gstreamer1.0-plugins-good, polkitd, libpam-systemd, mupdf-tools, ffmpeg
Section: education
Priority: optional
Description: Turns a PDF into a narrated lecture
 An AI teacher explains each page by voice while the lines it talks about light up,
 with cards to revise and a timed mode that locks the computer to studying.
EOF
echo /etc/pam.d/starkrapidstudy-lock > "$root/DEBIAN/conffiles"
printf '#!/bin/sh\nset -e\nsystemctl daemon-reload || true\n' > "$root/DEBIAN/postinst"
cp "$root/DEBIAN/postinst" "$root/DEBIAN/postrm"
chmod 755 "$root/DEBIAN/postinst" "$root/DEBIAN/postrm"
dpkg-deb --build --root-owner-group "$root" "dist/starkrapidstudy_${version}_all.deb"
