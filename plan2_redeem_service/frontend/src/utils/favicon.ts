import { useEffect } from "react";

export type FaviconMode = "castorice" | "whitelabel" | "agent";

export const FAVICON_CASTORICE_URL = "/favicon-castorice-64.png";
export const APPLE_TOUCH_ICON_CASTORICE_URL = "/apple-touch-icon.png";

export const FAVICON_WHITELABEL_URL =
  "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Crect width='64' height='64' rx='16' fill='%2318181B'/%3E%3Cpath d='M32 14l16 7v11c0 10.2-6.8 18.8-16 21.5-9.2-2.7-16-11.3-16-21.5V21l16-7z' fill='none' stroke='%23ffffff' stroke-width='4' stroke-linejoin='round'/%3E%3Cpath d='M24.5 32.5l5 5 10.5-11' fill='none' stroke='%23ffffff' stroke-width='4' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E";

export const FAVICON_AGENT_URL =
  "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Crect width='64' height='64' rx='16' fill='%232563EB'/%3E%3Cpath d='M32 14l16 7v11c0 10.2-6.8 18.8-16 21.5-9.2-2.7-16-11.3-16-21.5V21l16-7z' fill='none' stroke='%23ffffff' stroke-width='4' stroke-linejoin='round'/%3E%3Cpath d='M24.5 32.5l5 5 10.5-11' fill='none' stroke='%23ffffff' stroke-width='4' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E";

const THEME_COLORS: Record<FaviconMode, string> = {
  castorice: "#F4EEF9",
  whitelabel: "#F6F7F8",
  agent: "#F5F7FA",
};

export function setDocumentFavicon(mode: FaviconMode): void {
  if (typeof document === "undefined") return;

  const targetType = mode === "castorice" ? "image/png" : "image/svg+xml";
  const targetHref =
    mode === "castorice"
      ? FAVICON_CASTORICE_URL
      : mode === "agent"
        ? FAVICON_AGENT_URL
        : FAVICON_WHITELABEL_URL;
  const targetSizes = mode === "castorice" ? "64x64" : null;

  let link = document.getElementById("app-favicon") as HTMLLinkElement | null;
  if (!link) {
    link = document.querySelector("link[rel~='icon']") as HTMLLinkElement | null;
  }
  const currentHref =
    link && typeof link.getAttribute === "function"
      ? link.getAttribute("href") ?? link.href
      : link?.href ?? "";
  const needsIconUpdate =
    !link || link.type !== targetType || currentHref !== targetHref;

  if (needsIconUpdate) {
    if (
      typeof document.createElement === "function" &&
      document.head &&
      (!link || typeof link.replaceWith === "function")
    ) {
      const nextLink = document.createElement("link");
      nextLink.id = "app-favicon";
      nextLink.rel = "icon";
      nextLink.type = targetType;
      if (targetSizes) {
        nextLink.setAttribute("sizes", targetSizes);
      }
      nextLink.href = targetHref;
      if (link) {
        link.replaceWith(nextLink);
      } else {
        document.head.appendChild(nextLink);
      }
    } else if (link) {
      link.type = targetType;
      if (targetSizes) {
        link.setAttribute("sizes", targetSizes);
      } else {
        link.removeAttribute("sizes");
      }
      link.href = targetHref;
    }
  }

  const touchIcon =
    (document.getElementById("app-apple-touch-icon") as HTMLLinkElement | null) ||
    (document.querySelector("link[rel='apple-touch-icon']") as HTMLLinkElement | null);
  if (mode === "castorice") {
    if (!touchIcon && document.head && typeof document.createElement === "function") {
      const nextTouch = document.createElement("link");
      nextTouch.id = "app-apple-touch-icon";
      nextTouch.rel = "apple-touch-icon";
      nextTouch.setAttribute("sizes", "180x180");
      nextTouch.href = APPLE_TOUCH_ICON_CASTORICE_URL;
      document.head.appendChild(nextTouch);
    } else if (touchIcon) {
      touchIcon.setAttribute("sizes", "180x180");
      touchIcon.href = APPLE_TOUCH_ICON_CASTORICE_URL;
    }
  } else if (touchIcon && typeof touchIcon.remove === "function") {
    touchIcon.remove();
  }

  const themeMeta = document.querySelector("meta[name='theme-color']");
  if (themeMeta) {
    themeMeta.setAttribute("content", THEME_COLORS[mode]);
  }
}

export function useDocumentFavicon(mode: FaviconMode): void {
  useEffect(() => {
    setDocumentFavicon(mode);
  }, [mode]);
}
