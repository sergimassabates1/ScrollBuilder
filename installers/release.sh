#!/bin/sh
# Publishes the GitHub Release of a version tag, never without all its installers: the download
# buttons point at releases/latest/download/<file>, so a latest release missing one is a 404.
# The release stays a draft until every file is on it. Runs on a computer with `gh`, `git` and
# `dpkg-deb` (Linux), from a clone that can get the tag.
#
#   installers/release.sh [--dry-run] [--from <folder>] vX.Y.Z
#
# Windows and Mac come from, in order: --from (freshly built and tried installers), the release
# itself, or the newest earlier release that has all three (they install the newest tag, so they
# stay valid). The .deb and install.sh are always those of the tag: kept if the release has them,
# else built from it.
# Running it again on a release published without some file repairs it.
set -eu

carried="ScrollBuilder-Setup.exe Scroll-Builder-mac.dmg Scroll-Builder-mac.zip"
# No version in the names: releases/latest/download/<file> has to stay valid.
deb="Scroll-Builder-linux.deb"
files="$carried $deb install.sh"
root="$(cd "$(dirname "$0")/.." && pwd)"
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
  for f in $carried; do [ -s "$from/$f" ] || die "$from/$f is missing"; done
fi

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

assets() { gh release view "$1" --json assets -q '.assets[].name'; }
has() { printf '%s\n' "$1" | grep -qxF "$2"; }
# all_there <asset list> <files>
all_there() { for f in $2; do has "$1" "$f" || return 1; done; }

# The .deb of the tag's own tree, not of whatever is checked out here.
build_deb() {
  git -C "$root" rev-parse -q --verify "refs/tags/$tag" > /dev/null ||
    git -C "$root" fetch -q origin "refs/tags/$tag:refs/tags/$tag" || die "cannot get the tag $tag"
  mkdir "$work/src"
  git -C "$root" archive -o "$work/src.tar" "$tag"
  tar -xf "$work/src.tar" -C "$work/src"
  built="$(SOURCE_DATE_EPOCH="$(git -C "$root" log -1 --format=%ct "$tag" -- .)" \
    sh "$work/src/deb/build.sh" "$work/deb")" || die "the .deb of $tag could not be built"
  cp "$built" "$work/$deb"
  cp "$work/src/install.sh" "$work/install.sh"
}

all="$(gh release list --limit 100 --json tagName,isDraft -q '.[] | [.tagName, .isDraft] | @tsv')" ||
  die "cannot read the releases"
exists=0 mine=""
if printf '%s\n' "$all" | cut -f1 | grep -qxF "$tag"; then
  exists=1
  mine="$(assets "$tag")"
fi

# The newest published release with the Windows and Mac files, only looked for if one is needed.
source_tag=""
if [ -z "$from" ] && ! all_there "$mine" "$carried"; then
  for t in $(printf '%s\n' "$all" | awk -F '\t' '$2 == "false" { print $1 }'); do
    [ "$t" != "$tag" ] || continue
    if all_there "$(assets "$t")" "$carried"; then source_tag="$t"; break; fi
  done
  [ -n "$source_tag" ] || die "no earlier release has the Windows and Mac installers: build them and pass --from"
fi

upload=""
for f in $carried; do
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
all_there "$mine" "$deb install.sh" || build_deb
for f in $deb install.sh; do
  if has "$mine" "$f"; then
    gh release download "$tag" -p "$f" -D "$work" --clobber
  else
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

# Checksums: keep the lines of other files, replace ours.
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
all_there "$now" "$files" || die "the installers are not all on $tag: left as it is"
if [ "$exists" = 0 ] || printf '%s\n' "$all" | grep -qxF "$(printf '%s\ttrue' "$tag")"; then
  gh release edit "$tag" --draft=false
fi
echo "published: $tag has $files"
