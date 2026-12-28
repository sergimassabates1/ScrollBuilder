#!/bin/sh
# Builds Scroll-Builder-mac.zip: "Scroll Builder.app". Double-click opens Terminal and runs the
# guided setup; once installed it only opens the app in the browser. Not signed: macOS will ask.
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
app="$work/Scroll Builder.app/Contents"
mkdir -p "$app/MacOS" "$app/Resources"
cp "$root/install.sh" "$root/installers/setup.sh" "$app/Resources/"
cp "$here/open.command" "$app/Resources/"
chmod 755 "$app/Resources/setup.sh" "$app/Resources/open.command"
cat > "$app/MacOS/ScrollBuilder" << 'LAUNCH'
#!/bin/sh
exec open -a Terminal "$(dirname "$0")/../Resources/open.command"
LAUNCH
chmod 755 "$app/MacOS/ScrollBuilder"
cat > "$app/Info.plist" << PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Scroll Builder</string>
  <key>CFBundleIdentifier</key><string>dev.scrollbuilder.launcher</string>
  <key>CFBundleExecutable</key><string>ScrollBuilder</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$version</string>
</dict></plist>
PLIST

mkdir -p "$out"
rm -f "$out/Scroll-Builder-mac.zip"
(cd "$work" && python3 -m zipfile -c "$work/app.zip" "Scroll Builder.app")
mv "$work/app.zip" "$out/Scroll-Builder-mac.zip"
echo "$out/Scroll-Builder-mac.zip"
