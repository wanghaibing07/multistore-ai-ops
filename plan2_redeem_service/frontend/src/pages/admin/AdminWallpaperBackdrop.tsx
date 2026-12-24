import { useEffect, useRef, useState } from "react";
import {
  WALLPAPER_POSTER_URL,
  WALLPAPER_VIDEO_URL,
  useWallpaperMotionState,
  useWorkspaceSurfaceMode,
} from "../../components/BuyerWallpaper";

interface AdminWallpaperBackdropProps {
  variant?: "login" | "workspace" | "agent-login" | "agent-workspace";
}

export function AdminWallpaperBackdrop({ variant = "workspace" }: AdminWallpaperBackdropProps) {
  const isAgentVariant = variant === "agent-login" || variant === "agent-workspace";
  const { isVivid, isDynamic } = useWorkspaceSurfaceMode();
  const { reducedMotion } = useWallpaperMotionState();
  const [videoReady, setVideoReady] = useState(false);
  const [videoFailed, setVideoFailed] = useState(false);
  const videoRef = useRef<HTMLVideoElement | null>(null);

  const allowVividArtwork = !isAgentVariant && isVivid;
  const allowVideo = allowVividArtwork && isDynamic && !reducedMotion;

  useEffect(() => {
    if (!allowVideo || videoFailed) {
      setVideoReady(false);
      return;
    }
    let cancelled = false;
    const activate = () => {
      if (!cancelled) setVideoReady(true);
    };
    const idleWindow = window as Window & {
      requestIdleCallback?: (cb: () => void, opts?: { timeout: number }) => number;
      cancelIdleCallback?: (id: number) => void;
    }
    if (typeof idleWindow.requestIdleCallback === "function") {
      const idleId = idleWindow.requestIdleCallback(activate, { timeout: 400 });
      return () => {
        cancelled = true;
        idleWindow.cancelIdleCallback?.(idleId);
      };
    }
    const timer = window.setTimeout(activate, 220);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [allowVideo, videoFailed]);

  useEffect(() => {
    const videoEl = videoRef.current;
    if (!allowVideo || !videoReady || videoFailed || !videoEl) return;

    videoEl.muted = true;
    videoEl.defaultMuted = true;
    const syncPlay = () => {
      if (document.hidden) {
        videoEl.pause();
      } else {
        const playPromise = videoEl.play();
        if (playPromise && typeof playPromise.catch === "function") {
          playPromise.catch(() => {});
        }
      }
    };
    syncPlay();
    document.addEventListener("visibilitychange", syncPlay);
    return () => {
      document.removeEventListener("visibilitychange", syncPlay);
    };
  }, [allowVideo, videoReady, videoFailed]);

  const shouldRenderVideo = allowVideo && videoReady && !videoFailed;

  return (
    <div
      className={`admin-wallpaper admin-wallpaper--${variant} ${
        allowVividArtwork ? "admin-wallpaper--vivid" : "admin-wallpaper--clean"
      }`}
      data-wallpaper-mode={allowVividArtwork ? (allowVideo ? "dynamic" : "static") : "clean"}
      aria-hidden="true"
    >
      {allowVividArtwork ? <div className="admin-wallpaper-poster" /> : null}
      {shouldRenderVideo && (
        <video
          ref={videoRef}
          className="admin-wallpaper-video"
          src={WALLPAPER_VIDEO_URL}
          poster={WALLPAPER_POSTER_URL}
          autoPlay
          muted
          loop
          playsInline
          preload="none"
          tabIndex={-1}
          disablePictureInPicture
          disableRemotePlayback
          onError={() => setVideoFailed(true)}
        />
      )}
      <div className="admin-wallpaper-scrim" />
      <div className="admin-wallpaper-aura" />
    </div>
  );
}
