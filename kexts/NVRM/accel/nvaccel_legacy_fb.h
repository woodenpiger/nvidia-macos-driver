// nvaccel_legacy_fb.h - pure decision logic for single-GPU NVRMLegacy (Maxwell/Pascal) desktops in NVAccel.
//
// Kept free of IOKit headers so host-side tests can verify every single-GPU transition and guard without a card.
#pragma once
#include <stdint.h>

// When NVAccel's fFB points to NVIDIA's closed 387 web-driver framebuffer (class NVDA), VRAM allocation, GPU-VA and
// surface sharing MUST still route to NVRMLegacy instead of calling NullMoth-only platform functions on NVDA.
static inline bool nvaccel_legacy_use_rm_memory(bool hasFb, bool fbIsLegacyWeb)
{
    return !hasFb || fbIsLegacyWeb;
}

// NVRMLegacy starts the 387 RM only once WindowServer opens NVDA, while WindowServer waits for kext start() calls.
// Returning early whenever either NVRMLegacyRom ("nvrml-rom") or NVRMLegacy ("nvrml-bridge") has tagged the PCI device
// avoids the 30-second matching-thread deadlock on desktop cards that have a real SPI VBIOS instead of ACPI _ROM.
static inline bool nvaccel_legacy_skip_claim_wait(bool hasRomProp, bool hasBridgeProp, bool isClaimed)
{
    return (hasRomProp || hasBridgeProp) && !isClaimed;
}

// Packs active (display-connected) NVDA framebuffers tightly into slots 0..maxSlots-1 so a monitor plugged into
// NVDA,Display-B (or C/D) still lands on slot 0 (primary fFB) instead of being blocked by an empty Display-A.
// Returns -1 when no slot is free.
static inline int nvaccel_legacy_pick_slot(uint32_t occupiedMask, uint32_t maxSlots)
{
    for (uint32_t i = 0; i < maxSlots && i < 32u; i++) {
        if ((occupiedMask & (1u << i)) == 0) return (int)i;
    }
    return -1;
}

enum NvAccelLegacyHeadlessResult {
    kLegacyHeadlessEnable = 0,     // safe to restore MetalPluginName in headless mode (apps get Metal, WS stays unaccelerated)
    kLegacyHeadlessNotLegacy,      // card is not backed by NVRMLegacy
    kLegacyHeadlessAlreadyArmed,   // display pipe is already armed or fFB is attached
    kLegacyHeadlessNoPlugin,       // MetalPluginName was never captured
    kLegacyHeadlessAlreadyShown,   // MetalPluginName is already published
};

// Runtime-triggered (sysctl debug.nvaccel_legacy_headless=1) single-GPU headless Metal check.
// Meant to run AFTER WindowServer has already started on NVDA's unaccelerated framebuffer, so new Metal apps get the
// NVIDIA GPU while the running WindowServer is never disturbed.
static inline NvAccelLegacyHeadlessResult nvaccel_legacy_check_single_headless(
    bool isLegacyBridge, bool hasFb, bool isArmed, bool hasPlugin, bool alreadyPublished)
{
    if (!isLegacyBridge) return kLegacyHeadlessNotLegacy;
    if (hasFb || isArmed) return kLegacyHeadlessAlreadyArmed;
    if (!hasPlugin) return kLegacyHeadlessNoPlugin;
    if (alreadyPublished) return kLegacyHeadlessAlreadyShown;
    return kLegacyHeadlessEnable;
}

// On a legacy web-driver framebuffer (CPU-only WC scanout), default to dirty-pixel incremental copy (nmh_present) for
// 8-bit BGRA and 10-bit l10r into an 8-bit scanout unless debug.nvaccel_legacy_fullcopy=1 forces full-frame copies.
static inline bool nvaccel_legacy_use_dirty_copy(bool fbIsLegacyWeb, bool fullCopyOpt, bool hasPhys,
                                                 bool dst30, bool isBgraOrL10r)
{
    return fbIsLegacyWeb && !fullCopyOpt && !hasPhys && !dst30 && isBgraOrL10r;
}
