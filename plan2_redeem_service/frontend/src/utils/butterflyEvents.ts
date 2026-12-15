import { prefersReducedMotion } from "./viewTransition";

export interface ParticleAnchorDetail {
  x: number;
  y: number;
}

export const BUTTERFLY_BURST_EVENT = "plan2:butterfly-burst";
export const STICKER_STARDUST_EVENT = "plan2:sticker-stardust";

function extractAnchorCenter(anchorEl: HTMLElement | null): ParticleAnchorDetail | null {
  if (typeof window === "undefined") {
    return null;
  }
  if (!anchorEl) {
    return {
      x: window.innerWidth * 0.5,
      y: window.innerHeight * 0.5,
    };
  }
  const rect = anchorEl.getBoundingClientRect();
  return {
    x: rect.left + rect.width * 0.5,
    y: rect.top + rect.height * 0.5,
  };
}

export function triggerButterflyBurst(anchorEl: HTMLElement | null): void {
  if (typeof window === "undefined" || prefersReducedMotion()) {
    return;
  }
  const detail = extractAnchorCenter(anchorEl);
  if (!detail) return;
  window.dispatchEvent(new CustomEvent<ParticleAnchorDetail>(BUTTERFLY_BURST_EVENT, { detail }));
}

export function triggerStickerStardust(anchorEl: HTMLElement | null): void {
  if (typeof window === "undefined" || prefersReducedMotion()) {
    return;
  }
  const detail = extractAnchorCenter(anchorEl);
  if (!detail) return;
  window.dispatchEvent(new CustomEvent<ParticleAnchorDetail>(STICKER_STARDUST_EVENT, { detail }));
}
