#!/bin/bash
# install-local-test.sh --set SETDIR --driver PKGDIR --nvk LEGACY_NVK [--accel NVAccel.kext] [--check]
# Local bring-up wrapper around install-legacyrm.sh for single-GPU Maxwell/Pascal testing (e.g. GTX 970 on macOS 26).
# Leaves the shipped install-legacyrm.sh untouched (preserving its security gate & tests) while allowing you to install
# your own freshly built NVAccel.kext and legacy libvulkan_nouveau.dylib by generating a temporary copy pinned to your
# exact local SHA-256 checksums.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
SET=""; DRV=""; NVK=""; ACCEL=""; CHECK=""
while [ $# -gt 0 ]; do
  case $1 in
    --set) SET=$2; shift ;;
    --driver) DRV=$2; shift ;;
    --nvk) NVK=$2; shift ;;
    --accel) ACCEL=$2; shift ;;
    --check) CHECK="--check" ;;
    *) echo "usage: sudo $0 --set SETDIR --driver PKGDIR --nvk libvulkan_nouveau.dylib [--accel NVAccel.kext] [--check]" >&2; exit 2 ;;
  esac
  shift
done

[ -n "$SET" ] && [ -n "$DRV" ] && [ -n "$NVK" ] || { echo "STOP: --set, --driver and --nvk are all required" >&2; exit 2; }
[ -f "$NVK" ] || { echo "STOP: --nvk not found: $NVK" >&2; exit 1; }
[ -d "$DRV" ] || { echo "STOP: --driver not found: $DRV" >&2; exit 1; }
[ -d "$SET" ] || { echo "STOP: --set not found: $SET" >&2; exit 1; }

WORK=$(mktemp -d /tmp/gtx970-legacyrm-install.XXXXXX)
trap 'rm -rf "$WORK"' EXIT

NVK_SHA=$(shasum -a 256 "$NVK" | awk '{print $1}')
echo "== Local legacy NVK SHA-256: $NVK_SHA"

# Prepare a temporary driver package copy if swapping in our custom NVAccel.kext
DRV_USE="$DRV"
if [ -n "$ACCEL" ]; then
  [ -d "$ACCEL" ] || { echo "STOP: --accel kext not found: $ACCEL" >&2; exit 1; }
  MAJ=$(sw_vers -productVersion | cut -d. -f1)
  echo "== Staging driver package with custom NVAccel.kext for macOS $MAJ"
  ditto "$DRV" "$WORK/drv"
  rm -rf "$WORK/drv/Library/NullMoth/kexts/$MAJ/NVAccel.kext"
  ditto "$ACCEL" "$WORK/drv/Library/NullMoth/kexts/$MAJ/NVAccel.kext"
  codesign -s - -f "$WORK/drv/Library/NullMoth/kexts/$MAJ/NVAccel.kext" >/dev/null 2>&1 || true
  ( cd "$WORK/drv" && find . -type f ! -path ./SHA256SUMS -print0 | sort -z | xargs -0 shasum -a 256 > SHA256SUMS )
  DRV_USE="$WORK/drv"
fi

# Create a temporary copy of install-legacyrm.sh pinned to our exact local NVK SHA-256
sed "s|^NVK_SHA256=\"\"$|NVK_SHA256=\"$NVK_SHA\"|" "$HERE/install-legacyrm.sh" > "$WORK/install-legacyrm-pinned.sh"
chmod +x "$WORK/install-legacyrm-pinned.sh"

echo "== Invoking pinned installer ($CHECK)"
exec bash "$WORK/install-legacyrm-pinned.sh" "$SET" --driver "$DRV_USE" --nvk "$NVK" $CHECK
