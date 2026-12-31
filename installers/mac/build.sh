#!/bin/sh
# Builds "Scroll Builder.app" as Scroll-Builder-mac.zip and, on a Mac, as Scroll-Builder-mac.dmg.
# Double-click opens the setup window (no Terminal); once installed it only opens the app in the
# browser. Not notarized: macOS will ask.
#
#   installers/mac/build.sh [output folder]     (default: dist)
set -eu
umask 022
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"
out="${1:-$root/dist}"
version="$(sed -n 's/^version = "\(.*\)"$/\1/p' "$root/pyproject.toml" | head -n 1)"
[ -n "$version" ] || { echo "no version in pyproject.toml" >&2; exit 1; }

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
stage="$work/stage"
app="$stage/Scroll Builder.app/Contents"
mkdir -p "$app/MacOS" "$app/Resources"
cp "$root/install.sh" "$root/installers/setup.sh" "$app/Resources/"
cp "$here/window.js" "$root/installers/ui/textos.json" "$app/Resources/"
cp "$root/src/bandeja/telemetria_responsable.json" "$app/Resources/"
cp "$root/src/bandeja/web/icon-192.png" "$app/Resources/icon.png"
chmod 755 "$app/Resources/setup.sh"
# The icon: the app's own logo, wrapped as .icns.
python3 - "$root/src/bandeja/web/icon-512.png" "$app/Resources/icon.icns" << 'ICNS'
import struct, sys

png = open(sys.argv[1], "rb").read()
entry = b"ic09" + struct.pack(">I", len(png) + 8) + png
open(sys.argv[2], "wb").write(b"icns" + struct.pack(">I", len(entry) + 8) + entry)
ICNS
cat > "$app/MacOS/ScrollBuilder" << 'LAUNCH'
#!/bin/sh
# Once installed: open the app in the browser. Otherwise, the setup window.
res="$(cd "$(dirname "$0")/../Resources" && pwd)"
config="${BANDEJA_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/bandeja/config.toml}"
port="$(sed -n 's/^port *= *\([0-9][0-9]*\).*/\1/p' "$config" 2> /dev/null | head -n 1)"
url="http://127.0.0.1:${port:-8790}"
if [ -f "$(dirname "$config")/auth.json" ] && curl -s -o /dev/null --max-time 2 "$url/api/yo"; then
  exec open "$url"
fi
# An app gets a very short PATH: take the one the person has in Terminal.
path="$("${SHELL:-/bin/zsh}" -lc 'printf %s "$PATH"' 2> /dev/null < /dev/null | tail -n 1)"
case "$path" in */usr/bin*) PATH="$path"; export PATH ;; esac
exec osascript -l JavaScript "$res/window.js" "$res"
LAUNCH
chmod 755 "$app/MacOS/ScrollBuilder"
cat > "$app/Info.plist" << PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Scroll Builder</string>
  <key>CFBundleIdentifier</key><string>dev.scrollbuilder.launcher</string>
  <key>CFBundleExecutable</key><string>ScrollBuilder</string>
  <key>CFBundleIconFile</key><string>icon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$version</string>
  <!-- A script has no architecture: without this an Apple chip may ask to install Rosetta. -->
  <key>LSArchitecturePriority</key><array><string>arm64</string><string>x86_64</string></array>
</dict></plist>
PLIST
# Ad-hoc signature (no Apple account): the bundle is sealed, so it is not reported as damaged.
if command -v codesign > /dev/null 2>&1; then codesign --force --sign - "${app%/Contents}"; fi

mkdir -p "$out"
rm -f "$out/Scroll-Builder-mac.zip" "$out/Scroll-Builder-mac.dmg"
(cd "$stage" && python3 -m zipfile -c "$work/app.zip" "Scroll Builder.app")
mv "$work/app.zip" "$out/Scroll-Builder-mac.zip"
echo "$out/Scroll-Builder-mac.zip"
if command -v hdiutil > /dev/null 2>&1; then
  ln -s /Applications "$stage/Applications"
  hdiutil create -quiet -volname "Scroll Builder" -srcfolder "$stage" -ov -format UDZO "$out/Scroll-Builder-mac.dmg"
  echo "$out/Scroll-Builder-mac.dmg"
fi
