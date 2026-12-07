// Full screen in landscape, for the game pads.
export async function enterLandscape() {
  try {
    await document.documentElement.requestFullscreen();
    await screen.orientation?.lock?.('landscape');
  } catch {}
}

export function exitFullscreen() {
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
}

export const toggleLandscape = () => (document.fullscreenElement ? exitFullscreen() : enterLandscape());
