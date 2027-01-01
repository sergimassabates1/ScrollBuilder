#!/bin/sh
# Builds scrollbuilder_<version>_all.deb: a menu entry that runs the per-user installer the first
# time and then opens the app, and its SHA256SUMS. It does not carry the program: install.sh downloads it.
# installers/release.sh publishes it as Scroll-Builder-linux.deb.
# Reproducible: same commit, same bytes (SOURCE_DATE_EPOCH = date of that commit).
#
#   deb/build.sh [output folder]     (default: dist)
set -eu
umask 022
here="$(cd "$(dirname "$0")" && pwd)"
root="$(dirname "$here")"
out="${1:-$root/dist}"
version="$(sed -n 's/^version = "\(.*\)"$/\1/p' "$root/pyproject.toml" | head -n 1)"
[ -n "$version" ] || { echo "no version in pyproject.toml" >&2; exit 1; }
if [ -z "${SOURCE_DATE_EPOCH:-}" ]; then
  SOURCE_DATE_EPOCH="$(git -C "$root" log -1 --format=%ct -- . 2> /dev/null || echo 0)"
fi
export SOURCE_DATE_EPOCH

pkg="$(mktemp -d)"
trap 'rm -rf "$pkg"' EXIT
chmod 755 "$pkg"
# add <mode> <source> <destination inside the package>
add() {
  mkdir -p "$pkg/$(dirname "$3")"
  cp "$2" "$pkg/$3"
  chmod "$1" "$pkg/$3"
}
add 755 "$here/launch" usr/lib/scrollbuilder/launch
add 644 "$root/install.sh" usr/share/scrollbuilder/install.sh
add 644 "$here/scrollbuilder.desktop" usr/share/applications/scrollbuilder.desktop
add 644 "$root/src/bandeja/web/icon.svg" usr/share/icons/hicolor/scalable/apps/scrollbuilder.svg
add 644 "$root/src/bandeja/web/icon-192.png" usr/share/icons/hicolor/192x192/apps/scrollbuilder.png
add 644 "$root/src/bandeja/web/icon-512.png" usr/share/icons/hicolor/512x512/apps/scrollbuilder.png
add 644 "$root/LICENSE" usr/share/doc/scrollbuilder/copyright
find "$pkg" -type d -exec chmod 755 {} +

mkdir -p "$pkg/DEBIAN"
cat > "$pkg/DEBIAN/control" << CONTROL
Package: scrollbuilder
Version: $version
Architecture: all
Maintainer: Scroll Builder <noreply@users.noreply.github.com>
Depends: ca-certificates, curl, git, xdg-utils
Recommends: libnotify-bin
Section: devel
Priority: optional
Homepage: https://github.com/sergimassabates1/scrollbuilder
Description: A self-hosted web app for Claude Code
 Adds Scroll Builder to the applications menu. The first time you open it, it installs
 the program for your user (without sudo) and then opens it in the browser.
 It needs Claude Code with your own session.
CONTROL
chmod 755 "$pkg/DEBIAN"
chmod 644 "$pkg/DEBIAN/control"

mkdir -p "$out"
dpkg-deb --root-owner-group -Zxz --build "$pkg" "$out/scrollbuilder_${version}_all.deb" > /dev/null
# Attach it to the release next to the package: `sha256sum -c SHA256SUMS`.
(cd "$out" && sha256sum "scrollbuilder_${version}_all.deb" > SHA256SUMS)
echo "$out/scrollbuilder_${version}_all.deb"
