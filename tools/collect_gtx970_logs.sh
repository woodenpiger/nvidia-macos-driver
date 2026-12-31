#!/bin/bash
# collect_gtx970_logs.sh [output-file]
# Collects every diagnostic signal needed to debug single-GPU GTX 970 (E3-1231 v3) bring-up on macOS 26 Tahoe.
# Run with or without sudo (sudo captures fuller kernel/WindowServer details).
set -uo pipefail

OUT=${1:-"$HOME/Desktop/gtx970-tahoe-$(date +%Y%m%d-%H%M%S).log"}
exec > "$OUT" 2>&1

section() { printf '\n==================== %s ====================\n' "$1"; }

section "SYSTEM & BOOT-ARGS"
sw_vers
uname -a
nvram boot-args 2>/dev/null || true
csrutil status 2>/dev/null || true
sysctl -n machdep.cpu.brand_string hw.model hw.memsize 2>/dev/null || true

section "LOADED NVIDIA / NULLMOTH KEXTS"
kmutil showloaded 2>/dev/null | grep -Ei 'nvidia|nvrm|nvaccel|legacy|lilu|amfi|whatever|restrict' || true

section "SYSCTL NVACCEL / HYBRID COUNTERS"
sysctl debug.nvaccelfb debug.nvaccel_headless debug.nvaccel_legacy_headless debug.nvaccel_legacy_fb \
       debug.nvaccel_legacy_fullcopy debug.nvaccel_iop debug.nvaccel_iop_ok debug.nvaccel_iop_ok_h0 \
       debug.nvaccel_iop_fail debug.nvaccel_iop_empty debug.nvaccel_iop_blank \
       debug.nvaccel_heads_published debug.nvaccel_heads_registered debug.nvaccel_heads_piped \
       debug.nvaccel_vm_alloc debug.nvaccel_vm_refused debug.nvaccel_map_commit \
       debug.nmhybrid_frames debug.nmhybrid_words debug.nmhybrid_words_skipped 2>/dev/null || true

section "DISPLAYS & METAL DEVICES"
system_profiler SPDisplaysDataType 2>/dev/null || true
python3 - <<'PY' 2>/dev/null || true
import ctypes, ctypes.util
try:
    mtl = ctypes.CDLL("/System/Library/Frameworks/Metal.framework/Metal")
    print("Metal.framework loaded OK")
except Exception as e:
    print("Metal load error:", e)
PY
# Quick Swift one-liner to enumerate every MTLDevice macOS sees right now
if command -v swift >/dev/null 2>&1; then
  swift -e 'import Metal; let ds = MTLCopyAllDevices(); print("MTLDevice count:", ds.count); for d in ds { print(" -", d.name, "id:", String(format:"0x%llx", d.registryID), "headless:", d.isHeadless, "lowPower:", d.isLowPower, "maxWS_MB:", d.recommendedMaxWorkingSetSize >> 20) }' 2>&1 || true
fi

section "IOREG: PCI GPU, NVRMLegacy, NVAccel, NVDA FRAMEBUFFERS"
ioreg -r -c IOPCIDevice -l | awk '/\+-o /{blk=$0; hit=0} /de100000|NVRMLegacy|NVAccel|NVDA/{hit=1} {blk=blk "\n" $0} /^$/{if(hit) print blk}' | head -400
echo "--- NVRMLegacy ---"
ioreg -r -c NVRMLegacy -l | head -120
echo "--- NVAccel ---"
ioreg -r -c NVAccel -l | head -160
echo "--- IOFramebuffer (NVDA) ---"
ioreg -r -c IOFramebuffer -d 3 -l | head -240

section "UNIFIED LOG (LAST 15 MIN: NVRMLegacy / NVAccel / NVDA / CoreDisplay / WindowServer / NVMTL)"
log show --last 15m --style compact --predicate \
  '(eventMessage CONTAINS[c] "NVRMLegacy" OR eventMessage CONTAINS[c] "NVAccel" OR eventMessage CONTAINS[c] "legacy-fb" OR eventMessage CONTAINS[c] "legacy-headless" OR eventMessage CONTAINS[c] "NVMTL" OR eventMessage CONTAINS[c] "NVDA" OR eventMessage CONTAINS[c] "CoreDisplay" OR process == "WindowServer")' \
  2>/dev/null | tail -600 || true

section "NVMTL USER LOGS (IF ANY)"
ls -la /tmp/nvmtl*.log /var/tmp/nvmtl*.log 2>/dev/null || true
for f in /tmp/nvmtl*.log /var/tmp/nvmtl*.log; do
  [ -f "$f" ] || continue
  echo "--- $f (tail 80) ---"
  tail -80 "$f"
done

echo "" >&2
echo "LOG SAVED TO: $OUT" >&2
