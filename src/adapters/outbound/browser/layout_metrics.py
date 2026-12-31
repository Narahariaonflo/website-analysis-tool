"""In-page layout measurements for deterministic mobile/visual heuristics."""

from __future__ import annotations

from domain.value_objects.enums import DeviceProfile

_DESKTOP_VIEWPORT = {"width": 1280, "height": 720}
_MOBILE_VIEWPORT = {"width": 390, "height": 844}

_LAYOUT_EVALUATE_JS = """
() => {
  const viewportWidth = window.innerWidth;
  const viewportHeight = window.innerHeight;
  const doc = document.documentElement;
  const body = document.body;
  const scrollWidth = Math.max(
    doc ? doc.scrollWidth : 0,
    body ? body.scrollWidth : 0,
    viewportWidth,
  );
  const horizontalOverflowPx = Math.max(0, scrollWidth - viewportWidth);

  let smallTextCount = 0;
  const smallTextSamples = [];
  let clippedTextCount = 0;
  const clippedTextSamples = [];

  const elements = document.body ? document.body.querySelectorAll("*") : [];
  const maxInspect = 400;
  let inspected = 0;
  for (const el of elements) {
    if (inspected >= maxInspect) {
      break;
    }
    inspected += 1;
    const text = (el.innerText || "").trim();
    if (!text) {
      continue;
    }
    const style = window.getComputedStyle(el);
    const fontSize = parseFloat(style.fontSize || "0");
    if (fontSize > 0 && fontSize < 10 && text.length >= 4) {
      smallTextCount += 1;
      if (smallTextSamples.length < 3) {
        smallTextSamples.push({
          fontSizePx: Math.round(fontSize * 10) / 10,
          text: text.slice(0, 80),
          tag: el.tagName.toLowerCase(),
        });
      }
    }
    const overflowHidden =
      style.overflow === "hidden" ||
      style.overflowX === "hidden" ||
      style.textOverflow === "ellipsis";
    if (
      overflowHidden &&
      text.length >= 12 &&
      el.scrollHeight > el.clientHeight + 2
    ) {
      clippedTextCount += 1;
      if (clippedTextSamples.length < 3) {
        clippedTextSamples.push({
          text: text.slice(0, 80),
          tag: el.tagName.toLowerCase(),
          clientHeight: el.clientHeight,
          scrollHeight: el.scrollHeight,
        });
      }
    }
  }

  const bandCount = 6;
  const bandHeight = viewportHeight / bandCount;
  let emptyBands = 0;
  for (let band = 0; band < bandCount; band += 1) {
    const y0 = band * bandHeight;
    const y1 = y0 + bandHeight;
    let bandTextLen = 0;
    for (const el of elements) {
      const rect = el.getBoundingClientRect();
      if (rect.bottom < y0 || rect.top > y1) {
        continue;
      }
      const t = (el.innerText || "").trim();
      if (t) {
        bandTextLen += t.length;
      }
    }
    if (bandTextLen < 12) {
      emptyBands += 1;
    }
  }
  const largeEmptyRegionRatio = emptyBands / bandCount;

  return {
    viewportWidth,
    viewportHeight,
    horizontalOverflowPx,
    smallTextCount,
    smallTextSamples,
    clippedTextCount,
    clippedTextSamples,
    largeEmptyRegionRatio,
  };
}
"""


def viewport_for_profile(profile: DeviceProfile) -> dict[str, int]:
    """Return Playwright viewport for a scan profile."""
    if profile is DeviceProfile.MOBILE:
        return dict(_MOBILE_VIEWPORT)
    return dict(_DESKTOP_VIEWPORT)


def companion_profile(profile: DeviceProfile) -> DeviceProfile:
    """Opposite profile for in-session companion layout pass."""
    if profile is DeviceProfile.MOBILE:
        return DeviceProfile.DESKTOP
    return DeviceProfile.MOBILE


def layout_evaluate_script() -> str:
    """Return JavaScript executed in the page context."""
    return _LAYOUT_EVALUATE_JS