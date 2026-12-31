#!/bin/bash
# build_gtx970_kit.sh --ogkm <ogkm-610.57.04-dir> --out <out-dir> [--mesa <mesa-git-dir>] [--pkg-dir <387-pkg-dir>] [--skip-nvk]
# Builds everything needed to test a single-GPU GTX 970 (Maxwell GM204) on macOS 26 Tahoe:
#   1. Prepares minimal Darwin compile_cmds.sh in OGKM (dry-run only; does NOT build the full 610/620 RM objects)
#   2. Builds NVRMLegacy.kext (with nvrml_r387.h + nvrml_accel.h + nvrml_scanout.h)
#   3. Builds NVAccel.kext with NM_TAHOE=1 (single-GPU safe headless + NVDA scanout bridge)
#   4. Builds the legacyrm 5-kext set (fetches & verifies NVIDIA 387.10.10.10.40.140 unless --pkg-dir has it)
#   5. Optionally builds legacy Maxwell libvulkan_nouveau.dylib (unless --skip-nvk or --mesa is omitted)
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/.." && pwd)
OGKM=""; OUT=""; MESA=""; PKGDIR=""; SKIP_NVK=0

while [ $# -gt 0 ]; do
  case $1 in
    --ogkm) OGKM=$2; shift ;;
    --out) OUT=$2; shift ;;
    --mesa) MESA=$2; shift ;;
    --pkg-dir) PKGDIR=$2; shift ;;
    --skip-nvk) SKIP_NVK=1 ;;
    *) echo "usage: $0 --ogkm <ogkm-610.57.04> --out <out-dir> [--mesa <mesa-git>] [--pkg-dir <dir>] [--skip-nvk]" >&2; exit 2 ;;
  esac
  shift
done

[ -n "$OGKM" ] && [ -n "$OUT" ] || { echo "STOP: --ogkm and --out are required" >&2; exit 2; }
[ -d "$OGKM/src/nvidia" ] || { echo "STOP: $OGKM does not look like open-gpu-kernel-modules" >&2; exit 1; }
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)
OGKM=$(cd "$OGKM" && pwd)

echo "== 1. Preparing OGKM Darwin header defs (dry-run only)"
NV_OUT="$OGKM/src/nvidia/_out/Darwin_x86_64"
if [ ! -f "$NV_OUT/compile_cmds.sh" ]; then
  mkdir -p "$NV_OUT"
  # Apply the minimal NV_DARWIN header guards needed by accel_build.sh if not already present.
  python3 - "$OGKM" <<'PY'
import os, sys
t = sys.argv[1]
def patch(rel, old, new):
    p = os.path.join(t, rel)
    if not os.path.isfile(p): return
    s = open(p).read()
    if new in s or old not in s: return
    open(p, "w").write(s.replace(old, new, 1))
patch("src/common/sdk/nvidia/inc/cpuopsys.h",
      "defined(__INTEGRITY) ) && !defined(nvmacosx)",
      "defined(__INTEGRITY) || defined(NV_DARWIN) ) && !defined(nvmacosx)")
for rel in ("src/common/inc/nvVer.h", "src/common/inc/nvUnixVersion.h"):
    patch(rel, "defined(NV_QNX) || defined(NV_INTEGRITY) || \\",
          "defined(NV_QNX) || defined(NV_INTEGRITY) || defined(NV_DARWIN) || \\")
patch("src/common/inc/nvBldVer.h",
      "#if defined(NV_LINUX) || defined(NV_BSD) || defined(NV_SUNOS)\n",
      "#if defined(NV_LINUX) || defined(NV_BSD) || defined(NV_SUNOS) || defined(NV_DARWIN)\n")
PY
  (
    cd "$OGKM/src/nvidia"
    make -n TARGET_OS=Darwin TARGET_ARCH=x86_64 NV_VERBOSE=1 2>/dev/null > "$OUT/make-n.txt" || true
    grep -E "^echo .*version\.h" "$OUT/make-n.txt" > "$OUT/pre.sh" || true
    [ -s "$OUT/pre.sh" ] && bash "$OUT/pre.sh" || true
    grep " -c " "$OUT/make-n.txt" | head -5 | sed 's/^cc /clang -arch x86_64 -mmacosx-version-min=15.0 -mkernel -DNV_DARWIN /' > "$NV_OUT/compile_cmds.sh" || true
  )
  # Fallback minimal RMDEFS line if make -n had no cc lines (e.g. stripped headers tree)
  if [ ! -s "$NV_OUT/compile_cmds.sh" ]; then
    echo "clang -DNV_DARWIN -DNV_UNIX -DNVCPU_X86_64 -DNV_64_BITS -c dummy.c" > "$NV_OUT/compile_cmds.sh"
  fi
fi

echo "== 2. Building NVRMLegacy.kext"
mkdir -p "$OUT/nvrmlegacy"
OGKM="$OGKM" bash "$HERE/build_nvrmlegacy.sh" "$REPO/kexts" "$OUT/nvrmlegacy"

echo "== 3. Building NVAccel.kext (macOS 26 Tahoe, NM_TAHOE=1)"
mkdir -p "$OUT/nvaccel-26"
NM_TAHOE=1 OGKM="$OGKM" bash "$HERE/accel_build.sh" "$REPO/kexts/NVRM" "$OUT/nvaccel-26"

echo "== 4. Assembling legacyrm 5-kext set"
mkdir -p "$OUT/legacyrm-set"
PKG_ARG=()
[ -n "$PKGDIR" ] && PKG_ARG=(--pkg-dir "$PKGDIR")
bash "$REPO/package/legacyrm/legacyrm_build.sh" \
  --dest "$OUT/legacyrm-set" \
  --bridge "$OUT/nvrmlegacy/NVRMLegacy.kext" \
  ${PKG_ARG[@]+"${PKG_ARG[@]}"}

if [ "$SKIP_NVK" = 0 ] && [ -n "$MESA" ]; then
  echo "== 5. Building Maxwell legacy NVK (libvulkan_nouveau.dylib)"
  mkdir -p "$OUT/nvk-maxwell"
  export NVK_EXTRA_PATCHES="${NVK_EXTRA_PATCHES:-nvk-legacy-rm nvk-legacy-maxwell nvk-copy-up nvk-copy-back nvk-load-cache}"
  export NVK_FLOOR="${NVK_FLOOR:-26.0}"
  export BINDGEN_EXTRA_CLANG_ARGS="${BINDGEN_EXTRA_CLANG_ARGS:--isysroot $(xcrun --show-sdk-path)}"
  bash "$HERE/build_nvk.sh" "$MESA" "$OGKM" "$OUT/nvk-maxwell" 3.1
else
  echo "== 5. Skipping legacy NVK build (pass --mesa <mesa-git-dir> without --skip-nvk to build it)"
fi

echo ""
echo "GTX970_KIT_READY:"
echo "  legacyrm set : $OUT/legacyrm-set"
echo "  NVRMLegacy   : $OUT/nvrmlegacy/NVRMLegacy.kext"
echo "  NVAccel (26) : $OUT/nvaccel-26/NVAccel.kext"
[ -f "$OUT/nvk-maxwell/libvulkan_nouveau.dylib" ] && echo "  legacy NVK   : $OUT/nvk-maxwell/libvulkan_nouveau.dylib" || true
