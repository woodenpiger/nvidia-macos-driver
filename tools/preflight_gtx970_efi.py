#!/usr/bin/env python3
"""Static pre-flight auditor for an OpenCore config.plist targeting:
  Intel Xeon E3-1231 v3 (Haswell, AVX2, NO iGPU) + NVIDIA GTX 970 (GM204) + macOS 26 Tahoe

Catches the most common boot-time black-screen, kernel-panic, and AuxKC refusal mistakes BEFORE touching hardware.

Usage:
  python3 tools/preflight_gtx970_efi.py /path/to/EFI/OC/config.plist [--stage boot|metal|desktop]
  python3 tools/preflight_gtx970_efi.py --self-test
"""
import argparse
import pathlib
import plistlib
import sys

sys.dont_write_bytecode = True

APPLE_BOOT_GUID = "7C436110-AB2A-4BBB-A880-FE41995C9F82"
TAHOE_INTEL_SMBIOS = {
    "MacPro7,1",
    "iMac20,1",
    "iMac20,2",
    "MacBookPro16,1",
    "MacBookPro16,2",
    "MacBookPro16,4",
}
FORBIDDEN_EFI_KEXTS = {
    "NVDAStartupWeb.kext",
    "NVDAResmanWeb.kext",
    "NVDAGM100HalWeb.kext",
    "NVDAGP100HalWeb.kext",
    "NVRMLegacy.kext",
    "NVAccel.kext",
    "NVRM.kext",
    "NVRMFB.kext",
}


def audit_config(cfg: dict, stage: str = "boot"):
    """Returns (errors, warnings, infos) lists of human-readable diagnostic strings."""
    errors, warnings, infos = [], [], []

    # 1. SMBIOS
    smbios = cfg.get("PlatformInfo", {}).get("Generic", {}).get("SystemProductName", "")
    if smbios in TAHOE_INTEL_SMBIOS:
        if smbios == "MacPro7,1":
            infos.append("SMBIOS is MacPro7,1 (optimal for headless-CPU E3-1231 v3 + GTX 970 on macOS 26)")
        else:
            warnings.append(f"SMBIOS is {smbios} (native Tahoe Intel, but MacPro7,1 is preferred for no-iGPU E3-1231 v3)")
    else:
        errors.append(f"SMBIOS '{smbios or '(empty)'}' is NOT natively supported by macOS 26 Tahoe; set MacPro7,1")

    # 2. SecureBootModel
    sbm = cfg.get("Misc", {}).get("Security", {}).get("SecureBootModel", "")
    if sbm != "Disabled":
        errors.append(f"Misc->Security->SecureBootModel is '{sbm}' (must be 'Disabled' to load unsigned 387/NVRMLegacy/NVAccel kexts)")
    else:
        infos.append("SecureBootModel is Disabled")

    # 3. NVRAM Add & Delete
    nv_add = cfg.get("NVRAM", {}).get("Add", {}).get(APPLE_BOOT_GUID, {})
    nv_del = cfg.get("NVRAM", {}).get("Delete", {}).get(APPLE_BOOT_GUID, [])
    if not isinstance(nv_del, list):
        nv_del = []

    csr = nv_add.get("csr-active-config", b"")
    if isinstance(csr, (bytes, bytearray)) and len(csr) >= 4:
        csr_val = int.from_bytes(csr[:4], "little")
        # Require unsigned kexts (0x01) + unrestricted fs (0x02) + allow non-approved kext / AuxKC (0x0800)
        if (csr_val & 0x0803) != 0x0803:
            errors.append(f"csr-active-config is 0x{csr_val:08X}; recommended <430A0000> (0x00000A43) for unsigned AuxKC kexts")
        else:
            infos.append(f"csr-active-config is 0x{csr_val:08X} (allows unsigned kexts & AuxKC)")
    else:
        errors.append("NVRAM->Add->csr-active-config is missing or invalid; set Data <430A0000>")

    if "boot-args" not in nv_del:
        warnings.append("NVRAM->Delete does not include 'boot-args' (stale NVRAM boot-args may override config.plist)")
    if "csr-active-config" not in nv_del:
        warnings.append("NVRAM->Delete does not include 'csr-active-config' (stale SIP value may persist across boots)")

    boot_args_str = nv_add.get("boot-args", "")
    tokens = boot_args_str.split() if isinstance(boot_args_str, str) else []
    token_set = set(tokens)

    # 4. Forbidden / blocking boot-args
    for bad in ("-wegnoegpu", "nv_disable=1", "-nvoff", "-nvrmloff"):
        if bad in token_set:
            if bad in ("-nvoff", "-nvrmloff"):
                warnings.append(f"boot-args contains rescue switch '{bad}' (NullMoth/NVRMLegacy will stay disabled)")
            else:
                errors.append(f"boot-args contains '{bad}' which hides/disables GTX 970; remove it")

    # 5. Required boot-args for 387 + AMFI + bring-up
    if "nvda_drv_vrl=1" not in token_set:
        errors.append("boot-args missing 'nvda_drv_vrl=1' (without it, NVDAStartupWeb marks GTX 970 Unsupported)")
    if "amfi=0x80" not in token_set and "amfi_get_out_of_my_way=0x1" not in token_set:
        errors.append("boot-args missing 'amfi=0x80' / 'amfi_get_out_of_my_way=0x1' (needed for WindowServer/Metal bundle loading)")
    if "ipc_control_port_options=0" not in token_set and stage in ("metal", "desktop"):
        warnings.append("boot-args missing 'ipc_control_port_options=0' (recommended alongside AMFI args for Metal)")
    if "nvrmlchan=1" not in token_set and "nvrmlchan=2" not in token_set:
        if stage == "boot":
            warnings.append("boot-args missing 'nvrmlchan=1' (OK for Stage 1 kernel boot, required for ordinary Metal apps in Stage 2)")
        else:
            errors.append("boot-args missing 'nvrmlchan=1' (ordinary users/apps will be refused GPU channels)")
    if "-v" not in token_set:
        warnings.append("boot-args missing '-v' (strongly recommended during initial bring-up to see verbose boot progress)")

    if stage == "boot":
        if "nvaccel=1" in token_set:
            warnings.append("Stage 'boot': 'nvaccel=1' is already enabled; for first-ever boot test, verify 387+NVRMLegacy first without nvaccel=1")
        if "nvrml_scanout=1" in token_set:
            errors.append("Stage 'boot': remove 'nvrml_scanout=1' until plain 387 desktop boot and Stage 2 Metal are proven")
    elif stage == "metal":
        if "nvaccel=1" not in token_set:
            errors.append("Stage 'metal': add 'nvaccel=1' to boot-args so NVAccel loads (stays safely withheld until sysctl)")
        if "nvrml_scanout=1" in token_set:
            warnings.append("Stage 'metal': keep 'nvrml_scanout=1' off while validating Stage 2 safe headless Metal")
    elif stage == "desktop":
        if "nvaccel=1" not in token_set:
            errors.append("Stage 'desktop': add 'nvaccel=1' to boot-args")

    # 6. Kernel -> Add (kext ordering and AuxKC separation)
    kadd = cfg.get("Kernel", {}).get("Add", [])
    enabled_kexts = []
    if isinstance(kadd, list):
        for item in kadd:
            if not isinstance(item, dict) or not item.get("Enabled", False):
                continue
            bp = str(item.get("BundlePath", ""))
            base = bp.split("/")[-1]
            enabled_kexts.append(base)
            if base in FORBIDDEN_EFI_KEXTS:
                errors.append(f"Kernel->Add injects '{base}' from EFI; NVIDIA/NullMoth kexts MUST live in /Library/Extensions (AuxKC), NOT EFI/OC/Kexts")

    if "Lilu.kext" not in enabled_kexts:
        errors.append("Kernel->Add missing enabled 'Lilu.kext'")
    else:
        lilu_idx = enabled_kexts.index("Lilu.kext")
        for dep in ("AMFIPass.kext", "RestrictEvents.kext", "WhateverGreen.kext", "VirtualSMC.kext"):
            if dep in enabled_kexts and enabled_kexts.index(dep) < lilu_idx:
                errors.append(f"Kernel->Add places '{dep}' BEFORE 'Lilu.kext'; Lilu must come first")
    if "AMFIPass.kext" not in enabled_kexts:
        warnings.append("Kernel->Add has no enabled 'AMFIPass.kext' (recommended on macOS 26 alongside amfi=0x80)")
    if "RestrictEvents.kext" not in enabled_kexts and smbios == "MacPro7,1":
        warnings.append("MacPro7,1 without 'RestrictEvents.kext' may show memory-slot warnings (add RestrictEvents + revpatch=sbvmm,memtab)")

    # 7. Kernel -> Block (IONDRVSupport)
    kblock = cfg.get("Kernel", {}).get("Block", [])
    if isinstance(kblock, list):
        for item in kblock:
            if isinstance(item, dict) and item.get("Enabled", False) and item.get("Identifier") == "com.apple.iokit.IONDRVSupport":
                if stage == "boot":
                    errors.append("Kernel->Block excludes 'com.apple.iokit.IONDRVSupport'; keep it ENABLED for Stage 1 boot safety (387 NVDA inherits IONDRVFramebuffer!)")
                else:
                    errors.append("Kernel->Block excludes 'com.apple.iokit.IONDRVSupport'; 387 web-driver NVDA framebuffers depend on IONDRVSupport — NEVER block it on legacyrm!")

    # 8. Booter & UEFI Quirks (Haswell 256MB BAR1 safety)
    bquirks = cfg.get("Booter", {}).get("Quirks", {})
    uquirks = cfg.get("UEFI", {}).get("Quirks", {})
    ragb = bquirks.get("ResizeAppleGpuBars", None)
    rgb = uquirks.get("ResizeGpuBars", None)
    if ragb is not None and ragb != 0:
        warnings.append(f"Booter->Quirks->ResizeAppleGpuBars is {ragb}; Haswell (no ReBAR) should use 0")
    if rgb is not None and rgb != -1:
        warnings.append(f"UEFI->Quirks->ResizeGpuBars is {rgb}; set -1 to avoid Haswell UEFI hangs before boot picker")

    # 9. Haswell E3-1231 v3 CPU quirks
    kquirks = cfg.get("Kernel", {}).get("Quirks", {})
    if not kquirks.get("AppleXcpmCfgLock", False):
        warnings.append("Kernel->Quirks->AppleXcpmCfgLock is False (enable it on Haswell E3-1231 v3 unless CFG Lock is unlocked in BIOS)")

    return errors, warnings, infos


def self_test() -> int:
    fails = 0

    def check(name, cond, detail=""):
        nonlocal fails
        print(("ok   " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))
        if not cond:
            fails += 1

    good = {
        "PlatformInfo": {"Generic": {"SystemProductName": "MacPro7,1"}},
        "Misc": {"Security": {"SecureBootModel": "Disabled"}},
        "NVRAM": {
            "Add": {
                APPLE_BOOT_GUID: {
                    "csr-active-config": bytes.fromhex("430A0000"),
                    "boot-args": "-v keepsyms=1 debug=0x100 revpatch=sbvmm,memtab amfi_get_out_of_my_way=0x1 amfi=0x80 ipc_control_port_options=0 nvda_drv_vrl=1 nvrmlchan=1",
                }
            },
            "Delete": {APPLE_BOOT_GUID: ["boot-args", "csr-active-config"]},
        },
        "Kernel": {
            "Add": [
                {"BundlePath": "Lilu.kext", "Enabled": True},
                {"BundlePath": "VirtualSMC.kext", "Enabled": True},
                {"BundlePath": "AMFIPass.kext", "Enabled": True},
                {"BundlePath": "RestrictEvents.kext", "Enabled": True},
            ],
            "Block": [],
            "Quirks": {"AppleXcpmCfgLock": True},
        },
        "Booter": {"Quirks": {"ResizeAppleGpuBars": 0}},
        "UEFI": {"Quirks": {"ResizeGpuBars": -1}},
    }

    e, w, _ = audit_config(good, "boot")
    check("known-good E3-1231 v3 + GTX 970 Stage 1 config has 0 errors and 0 warnings", not e and not w, f"e={e}, w={w}")

    # Negative controls: each critical mistake must be caught as an error
    bad_iondrv = dict(good, Kernel=dict(good["Kernel"], Block=[{"Identifier": "com.apple.iokit.IONDRVSupport", "Enabled": True}]))
    e, _, _ = audit_config(bad_iondrv, "boot")
    check("catches blocking IONDRVSupport (breaks 387 NVDA framebuffer)", any("IONDRVSupport" in x for x in e))

    bad_efi_kext = dict(good, Kernel=dict(good["Kernel"], Add=good["Kernel"]["Add"] + [{"BundlePath": "NVRMLegacy.kext", "Enabled": True}]))
    e, _, _ = audit_config(bad_efi_kext, "boot")
    check("catches injecting NVRMLegacy.kext via EFI/OC/Kexts", any("NVRMLegacy.kext" in x for x in e))

    bad_order = dict(good, Kernel=dict(good["Kernel"], Add=[{"BundlePath": "AMFIPass.kext", "Enabled": True}, {"BundlePath": "Lilu.kext", "Enabled": True}]))
    e, _, _ = audit_config(bad_order, "boot")
    check("catches AMFIPass.kext ordered before Lilu.kext", any("BEFORE 'Lilu.kext'" in x for x in e))

    bad_nvda = dict(good, NVRAM={"Add": {APPLE_BOOT_GUID: {"csr-active-config": bytes.fromhex("430A0000"), "boot-args": "-v amfi=0x80 -wegnoegpu"}}, "Delete": {}})
    e, _, _ = audit_config(bad_nvda, "boot")
    check("catches missing nvda_drv_vrl=1 and forbidden -wegnoegpu",
          any("nvda_drv_vrl=1" in x for x in e) and any("-wegnoegpu" in x for x in e))

    bad_sbm = dict(good, Misc={"Security": {"SecureBootModel": "Default"}})
    e, _, _ = audit_config(bad_sbm, "boot")
    check("catches SecureBootModel != Disabled", any("SecureBootModel" in x for x in e))

    bad_smbios = dict(good, PlatformInfo={"Generic": {"SystemProductName": "iMac14,2"}})
    e, _, _ = audit_config(bad_smbios, "boot")
    check("catches unsupported Tahoe SMBIOS (iMac14,2)", any("NOT natively supported" in x for x in e))

    print(f"preflight self-test: {fails} failed" if fails else "preflight self-test: all passed")
    return 1 if fails else 0


def main():
    ap = argparse.ArgumentParser(description="Pre-flight audit for E3-1231 v3 + GTX 970 macOS 26 OpenCore config.plist")
    ap.add_argument("plist", nargs="?", help="Path to EFI/OC/config.plist")
    ap.add_argument("--stage", choices=("boot", "metal", "desktop"), default="boot",
                    help="Target bring-up stage (default: boot)")
    ap.add_argument("--self-test", action="store_true", help="Run built-in self-tests")
    args = ap.parse_args()

    if args.self_test:
        sys.exit(self_test())
    if not args.plist:
        ap.error("provide path to config.plist or pass --self-test")

    p = pathlib.Path(args.plist)
    if not p.is_file():
        print(f"ERROR: file not found: {p}", file=sys.stderr)
        sys.exit(2)

    with p.open("rb") as f:
        cfg = plistlib.load(f)

    errors, warnings, infos = audit_config(cfg, args.stage)
    print(f"=== GTX 970 + E3-1231 v3 macOS 26 Pre-Flight Audit (stage={args.stage}) ===")
    for x in infos:
        print(f"  [OK]   {x}")
    for x in warnings:
        print(f"  [WARN] {x}")
    for x in errors:
        print(f"  [FAIL] {x}")
    print(f"\nResult: {len(errors)} error(s), {len(warnings)} warning(s)")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
