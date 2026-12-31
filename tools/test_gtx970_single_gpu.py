#!/usr/bin/env python3
"""Host-side unit & contract tests for single-GPU NVRMLegacy (Maxwell/Pascal, e.g. GTX 970) bring-up:
  - kexts/NVRMLegacy/nvrml_scanout.h
  - kexts/NVRM/accel/nvaccel_legacy_fb.h
  - wiring in kexts/NVRMLegacy/NVRMLegacy.cpp and kexts/NVRM/accel/nvrm-accel.cpp

Runs static contract checks on every OS; when a C++17 compiler (xcrun clang++ / clang++ / g++) is available,
also compiles and executes the real C++ headers including negative controls.
Run: python3 tools/test_gtx970_single_gpu.py [repo root]"""
import pathlib
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parents[1])
FAILS = 0


def arm(name, ok, detail=""):
    global FAILS
    print(("ok   " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))
    if not ok:
        FAILS += 1


scan_h = ROOT / "kexts/NVRMLegacy/nvrml_scanout.h"
leg_h = ROOT / "kexts/NVRM/accel/nvaccel_legacy_fb.h"
nvrml_cpp = ROOT / "kexts/NVRMLegacy/NVRMLegacy.cpp"
accel_cpp = ROOT / "kexts/NVRM/accel/nvrm-accel.cpp"
allow_py = ROOT / "tools/test_sysctl_allowlist.py"

arm("nvrml_scanout.h exists and has no IOKit includes", scan_h.is_file() and "<IOKit/" not in scan_h.read_text(encoding="utf-8"))
arm("nvaccel_legacy_fb.h exists and has no IOKit includes", leg_h.is_file() and "<IOKit/" not in leg_h.read_text(encoding="utf-8"))

nvrml_src = nvrml_cpp.read_text(encoding="utf-8")
accel_src = accel_cpp.read_text(encoding="utf-8")

# NVRMLegacy wiring contracts
arm("NVRMLegacy implements -nvoff / -nvrmloff emergency kill-switch",
    "nvrml_driver_off()" in nvrml_src and '"-nvoff"' in nvrml_src and '"-nvrmloff"' in nvrml_src)
arm("NVRMLegacy includes IOGraphicsTypes.h and IODeviceTreeSupport.h",
    "<IOKit/graphics/IOGraphicsTypes.h>" in nvrml_src and "<IOKit/IODeviceTreeSupport.h>" in nvrml_src)
arm("NVRMLegacy tags PCI device with nvrml-bridge in start()", 'fPci->setProperty("nvrml-bridge", kOSBooleanTrue);' in nvrml_src)
arm("NVRMLegacy::start() respects test_nvrml_rom.py non-blocking contract",
    all(bad not in nvrml_src.split("bool NVRMLegacy::start")[1].split("\n}\n")[0]
        for bad in ("IOSleep", "NvRm", "attachedGpu", "nvrm-claimed")))
arm("NVRMLegacy keeps joinPower() count == 2 for test_nvrml_sleep.py", nvrml_src.count("joinPower();") == 2)
arm("NVRMLegacy skips custom sleep hook by default on active-display desktop GPU",
    "hasActiveDisplay()" in nvrml_src and "logDisplays();" in nvrml_src)
arm("NVRMLegacy handles NVRM_VRAM_FN_SCANOUT in callPlatformFunction()", "fn->isEqualTo(NVRM_VRAM_FN_SCANOUT)" in nvrml_src)
arm("NVRMLegacy cleans up scanout mapping in stop()", "releaseScanout();" in nvrml_src)
arm("NVRMLegacy uses fast-path cache hit before IOGraphics queries", "nvrml_scanout_fast_hit(" in nvrml_src)
arm("NVRMLegacy returns CPU-only scanout (r->phys = 0) to keep NVAccel on copy path", "r->phys = 0;" in nvrml_src)

# NVAccel wiring contracts
arm("NVAccel memoryProvider routes legacy NVDA fFB to NVRMLegacy",
    "if (!nvaccel_legacy_use_rm_memory(fFB != nullptr, isLegacyWebFB(fFB))) return fFB;" in accel_src)
arm("NVAccel start() preserves test_nvrml_rom.py anchor AND checks nvrml-bridge",
    'getProperty("nvrml-rom") && pci->getProperty("nvrm-claimed")' in accel_src and "nvaccel_legacy_skip_claim_wait(" in accel_src)
arm("NVAccel askFramebufferForScanout forwards NVDA fb to memoryProvider()",
    "if (isLegacyWebFB(fb))" in accel_src and "mem->callPlatformFunction(fSymScanout" in accel_src)
arm("NVAccel registers all 3 root-only legacy bring-up sysctls",
    all(f"sysctl_register_oid(&sysctl__debug_{s})" in accel_src
        for s in ("nvaccel_legacy_headless", "nvaccel_legacy_fb", "nvaccel_legacy_fullcopy")))
arm("NVAccel never uses CTLFLAG_ANYBODY on new sysctls",
    "CTLFLAG_ANYBODY" not in accel_src)
arm("NVAccel keeps PR #819 headlessDisplayOwner skip line intact",
    'if (s->metaCast("NVDA") && !framebufferHasDisplay(s))' in accel_src)
arm("test_sysctl_allowlist.py includes all 3 new writable sysctls",
    all(s in allow_py.read_text(encoding="utf-8")
        for s in ("nvaccel_legacy_headless", "nvaccel_legacy_fb", "nvaccel_legacy_fullcopy")))

CPP_HARNESS = r'''
#include <cstdio>
#include <cstring>
#include "nvrml_scanout.h"
#include "nvaccel_legacy_fb.h"

static int gFails = 0;
static void expect(const char *what, bool ok) {
    printf("%s %s\n", ok ? "ok  " : "FAIL", what);
    if (!ok) gFails++;
}

int main() {
    // --- nvrml_scanout.h ---
    NvrmlScanoutGeom g = {};
    const char *why = nullptr;
    expect("valid 2560x1440x32 scanout passes",
           nvrml_scanout_validate(0xe0000000ULL, 16ULL << 20, 2560, 1440, 2560 * 4, 32, &g, &why) &&
           g.bytes == 2560ULL * 1440 * 4 && why == nullptr);
    expect("valid 1920x1080 with padded 8192 pitch passes",
           nvrml_scanout_validate(0xd0000000ULL, 16ULL << 20, 1920, 1080, 8192, 32, &g, &why) &&
           g.bytes == 8192ULL * 1080);
    expect("phys == 0 rejected",
           !nvrml_scanout_validate(0, 16ULL << 20, 1920, 1080, 1920 * 4, 32, &g, &why) && why != nullptr);
    expect("16-bit bpp rejected",
           !nvrml_scanout_validate(0xd0000000ULL, 16ULL << 20, 1920, 1080, 1920 * 4, 16, &g, &why));
    expect("pitch smaller than 4*width rejected",
           !nvrml_scanout_validate(0xd0000000ULL, 16ULL << 20, 1920, 1080, 1920 * 2, 32, &g, &why));
    expect("unaligned pitch rejected",
           !nvrml_scanout_validate(0xd0000000ULL, 16ULL << 20, 1920, 1080, 1920 * 4 + 2, 32, &g, &why));
    expect("aperture smaller than height*pitch rejected",
           !nvrml_scanout_validate(0xd0000000ULL, 4ULL << 20, 2560, 1440, 2560 * 4, 32, &g, &why));

    int fbA = 1, fbB = 2, map1 = 3;
    expect("scanout cache matches identical fb/phys/bytes",
           nvrml_scanout_cache_matches(&fbA, 0xe0000000ULL, 14745600ULL, &fbA, 0xe0000000ULL, 14745600ULL));
    expect("scanout cache misses when resolution changes bytes",
           !nvrml_scanout_cache_matches(&fbA, 0xe0000000ULL, 14745600ULL, &fbA, 0xe0000000ULL, 8294400ULL));
    expect("scanout fast-hit serves cached mapping when refresh=false",
           nvrml_scanout_fast_hit(&fbA, &map1, &fbA, false));
    expect("scanout fast-hit bypasses cache when refresh=true",
           !nvrml_scanout_fast_hit(&fbA, &map1, &fbA, true));
    expect("scanout fast-hit misses for a different framebuffer",
           !nvrml_scanout_fast_hit(&fbA, &map1, &fbB, false));
    expect("all-ones diagnostic detects 0xffffffff samples",
           nvrml_scanout_all_ones(0xffffffffu, 0xffffffffu, 0xffffffffu) &&
           !nvrml_scanout_all_ones(0xffffffffu, 0x00112233u, 0xffffffffu));

    // --- nvaccel_legacy_fb.h ---
    expect("memoryProvider uses NVRMLegacy when no fFB",
           nvaccel_legacy_use_rm_memory(false, false));
    expect("memoryProvider still uses NVRMLegacy when fFB is 387 NVDA",
           nvaccel_legacy_use_rm_memory(true, true));
    expect("memoryProvider keeps NVRMFB when fFB is native NVRMNVDAFramebuffer",
           !nvaccel_legacy_use_rm_memory(true, false));

    expect("desktop card without ACPI _ROM still skips 30s wait via nvrml-bridge",
           nvaccel_legacy_skip_claim_wait(false, true, false));
    expect("laptop card with nvrml-rom skips 30s wait",
           nvaccel_legacy_skip_claim_wait(true, false, false));
    expect("once claimed, start proceeds normally",
           !nvaccel_legacy_skip_claim_wait(true, true, true));
    expect("RTX card (neither rom nor bridge) keeps standard wait",
           !nvaccel_legacy_skip_claim_wait(false, false, false));

    expect("Display-B active on empty Display-A packs into slot 0",
           nvaccel_legacy_pick_slot(0x0u, 4) == 0);
    expect("second active display packs into slot 1",
           nvaccel_legacy_pick_slot(0x1u, 4) == 1);
    expect("full 4 heads returns -1",
           nvaccel_legacy_pick_slot(0xFu, 4) == -1);

    expect("single-GPU safe headless allowed on unclaimed NVRMLegacy desktop",
           nvaccel_legacy_check_single_headless(true, false, false, true, false) == kLegacyHeadlessEnable);
    expect("single-GPU safe headless refused on non-legacy RTX card",
           nvaccel_legacy_check_single_headless(false, false, false, true, false) == kLegacyHeadlessNotLegacy);
    expect("single-GPU safe headless refused once display head is bound",
           nvaccel_legacy_check_single_headless(true, true, false, true, false) == kLegacyHeadlessAlreadyArmed);
    expect("single-GPU safe headless refused once armed",
           nvaccel_legacy_check_single_headless(true, false, true, true, false) == kLegacyHeadlessAlreadyArmed);

    expect("dirty-pixel copy enabled by default on NVDA CPU-only 8-bit scanout",
           nvaccel_legacy_use_dirty_copy(true, false, false, false, true));
    expect("dirty-pixel copy disabled when debug.nvaccel_legacy_fullcopy=1",
           !nvaccel_legacy_use_dirty_copy(true, true, false, false, true));
    expect("dirty-pixel copy stays off for non-NVDA framebuffers here",
           !nvaccel_legacy_use_dirty_copy(false, false, false, false, true));

    return gFails != 0;
}
'''

compiler = None
if shutil.which("xcrun"):
    compiler = ["xcrun", "clang++"]
elif shutil.which("clang++"):
    compiler = ["clang++"]
elif shutil.which("g++"):
    compiler = ["g++"]

if compiler:
    with tempfile.TemporaryDirectory() as td:
        cpp = pathlib.Path(td) / "test.cpp"
        exe = pathlib.Path(td) / "test_bin"
        cpp.write_text(CPP_HARNESS, encoding="utf-8")
        cmd = [*compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror",
               f"-I{ROOT / 'kexts/NVRMLegacy'}", f"-I{ROOT / 'kexts/NVRM/accel'}",
               str(cpp), "-o", str(exe)]
        b = subprocess.run(cmd, capture_output=True, text=True)
        arm("C++17 host test compiles with -Wall -Wextra -Werror", b.returncode == 0, b.stderr[-1500:])
        if b.returncode == 0:
            r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=20)
            print(r.stdout, end="")
            arm("C++17 host test suite passes all assertions", r.returncode == 0, r.stderr[-500:])
else:
    print("note C++17 host compiler not installed on this machine; static contract checks ran (run on macOS/CI for C++ execution)")

print(f"{FAILS} failed" if FAILS else "all passed")
sys.exit(1 if FAILS else 0)
