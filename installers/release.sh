#!/bin/sh
# Publishes the GitHub Release of a version tag, never without the Windows and Mac installers: the
# download buttons point at releases/latest/download/<file>, so a latest release missing one is a 404.
# The release stays a draft until the three files are on it. Runs on any computer with `gh`.
#
#   installers/release.sh [--dry-run] [--from <folder>] vX.Y.Z
#
# Each file comes from, in order: --from (freshly built and tried installers), the release itself, or
# the newest earlier release that has all three (they install the newest tag, so they stay valid).
# Running it again on a release published without them repairs it.
set -eu

files="ScrollBuilder-Setup.exe Scroll-Builder-mac.dmg Scroll-Builder-mac.zip"
usage="usage: installers/release.sh [--dry-run] [--from <folder>] vX.Y.Z"
die() { echo "$*" >&2; exit 1; }

dry=0 from="" tag=""
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) dry=1 ;;
    --from) from="${2:?$usage}"; shift ;;
    v[0-9]*) tag="$1" ;;
    *) die "$usage" ;;
  esac
  shift
done
[ -n "$tag" ] || die "$usage"
if [ -n "$from" ]; then
  for f in $files; do [ -s "$from/$f" ] || die "$from/$f is missing"; done
fi

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

assets() { gh release view "$1" --json assets -q '.assets[].name'; }
has() { printf '%s\n' "$1" | grep -qxF "$2"; }
all_there() { for f in $files; do has "$1" "$f" || return 1; done; }

all="$(gh release list --limit 100 --json tagName,isDraft -q '.[] | [.tagName, .isDraft] | @tsv')" ||
  die "cannot read the releases"
exists=0 mine=""
if printf '%s\n' "$all" | cut -f1 | grep -qxF "$tag"; then
  exists=1
  mine="$(assets "$tag")"
fi

# The newest published release with the three files, only looked for if one is needed.
source_tag=""
if [ -z "$from" ] && ! all_there "$mine"; then
  for t in $(printf '%s\n' "$all" | awk -F '\t' '$2 == "false" { print $1 }'); do
    [ "$t" != "$tag" ] || continue
    if all_there "$(assets "$t")"; then source_tag="$t"; break; fi
  done
  [ -n "$source_tag" ] || die "no earlier release has the three installers: build them and pass --from"
fi

upload=""
for f in $files; do
  if [ -n "$from" ]; then
    cp "$from/$f" "$work/$f"
    upload="$upload $f"
  elif has "$mine" "$f"; then
    gh release download "$tag" -p "$f" -D "$work"
  else
    gh release download "$source_tag" -p "$f" -D "$work"
    upload="$upload $f"
  fi
  [ -s "$work/$f" ] || die "$f came out empty"
done

if [ -n "$source_tag" ]; then
  echo "installers taken from $source_tag"
  if ! git diff --quiet "$source_tag" "$tag" -- install.sh installers/setup.sh installers/mac installers/windows installers/ui src/bandeja/telemetria_responsable.json 2> /dev/null; then
    echo "note: the installer sources differ from $source_tag (or cannot be compared): build and try new ones when you can"
  fi
fi

# Checksums: keep the lines of other files (the .deb), replace ours.
if has "$mine" SHA256SUMS; then
  gh release download "$tag" -p SHA256SUMS -D "$work"
  grep -vE "  ($(echo "$files" | tr ' ' '|'))\$" "$work/SHA256SUMS" > "$work/others" || true
else
  : > "$work/others"
fi
# shellcheck disable=SC2086
(cd "$work" && sha256sum $files > ours && cat others ours > SHA256SUMS)

if [ "$dry" = 1 ]; then
  echo "dry run, nothing changed. Would upload:${upload:- nothing}"
  cat "$work/SHA256SUMS"
  exit 0
fi

[ "$exists" = 1 ] || gh release create "$tag" --draft --verify-tag --title "$tag" --generate-notes
if [ -n "$upload" ]; then
  paths="$work/SHA256SUMS"
  for f in $upload; do paths="$paths $work/$f"; done
  # shellcheck disable=SC2086
  gh release upload "$tag" $paths --clobber
fi
now="$(assets "$tag")"
all_there "$now" || die "the installers are not all on $tag: left as it is"
if [ "$exists" = 0 ] || printf '%s\n' "$all" | grep -qxF "$(printf '%s\ttrue' "$tag")"; then
  gh release edit "$tag" --draft=false
fi
echo "published: $tag has $files"
