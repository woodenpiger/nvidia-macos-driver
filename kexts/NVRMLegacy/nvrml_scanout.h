// nvrml_scanout.h - geometry validation and cache checks for NVIDIA web driver (387) framebuffer scan-out.
//
// On single-GPU Maxwell/Pascal desktops (e.g. Xeon E3-1231 v3 + GTX 970, no iGPU), NVIDIA's 387 web driver brings up
// the display engine and publishes an IOFramebuffer of class NVDA. NVAccel's display pipe can composite macOS onto
// that panel through its copy-to-scanout path once it has a write-combined CPU mapping (kva) plus width/height/pitch.
//
// Pure header (no IOKit) so host tests can exercise every guard without a card.
#pragma once
#include <stdint.h>

struct NvrmlScanoutGeom {
    uint64_t phys;
    uint64_t bytes;
    uint32_t width;
    uint32_t height;
    uint32_t pitch;
};

static inline bool nvrml_scanout_validate(uint64_t phys, uint64_t apLen,
                                          uint32_t width, uint32_t height,
                                          uint32_t pitch, uint32_t bpp,
                                          NvrmlScanoutGeom *out, const char **why)
{
    if (!phys) { if (why) *why = "aperture physical address is zero"; return false; }
    if (bpp != 32) { if (why) *why = "scanout is not 32-bit direct RGB"; return false; }
    if (!width || !height || width > 16384u || height > 16384u) {
        if (why) *why = "scanout dimensions out of range";
        return false;
    }
    if (pitch < width * 4u || (pitch & 3u) != 0) {
        if (why) *why = "scanout row pitch smaller than 4*width or unaligned";
        return false;
    }
    const uint64_t bytes = (uint64_t)height * (uint64_t)pitch;
    if (!bytes || bytes > apLen) {
        if (why) *why = "aperture smaller than height * pitch";
        return false;
    }
    if (out) {
        out->phys = phys;
        out->bytes = bytes;
        out->width = width;
        out->height = height;
        out->pitch = pitch;
    }
    if (why) *why = nullptr;
    return true;
}

static inline bool nvrml_scanout_cache_matches(const void *cachedFb, uint64_t cachedPhys, uint64_t cachedBytes,
                                               const void *fb, uint64_t phys, uint64_t bytes)
{
    return cachedFb != nullptr && cachedFb == fb && cachedPhys == phys && cachedBytes == bytes;
}

// Fast-path check for per-frame performTransaction(): reuse the cached WC scanout mapping without calling back into
// IOGraphicsFamily (avoids per-frame heap allocations and cross-subsystem lock inversion) unless a refresh was asked.
static inline bool nvrml_scanout_fast_hit(const void *cachedFb, const void *cachedMap,
                                          const void *fb, bool refresh)
{
    return !refresh && cachedFb != nullptr && cachedMap != nullptr && cachedFb == fb;
}

// Diagnostic-only hint: returns true when all three sampled 32-bit words equal 0xFFFFFFFF (could be either a solid
// white screen or an undecoded BAR; never rejects on its own so a white desktop is never blocked).
static inline bool nvrml_scanout_all_ones(uint32_t s0, uint32_t s1, uint32_t s2)
{
    return s0 == 0xffffffffu && s1 == 0xffffffffu && s2 == 0xffffffffu;
}
