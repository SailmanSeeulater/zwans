/**
 * The desktop app's window buttons don't zoom with the page (⌘+ and ⌘−): they keep their size
 * and their place in the window. The room the page leaves for them is in its own pixels, so
 * with the page at 83% the room was 83% of what the buttons take, and the sidebar's button
 * slid under them.
 *
 * So the page's zoom goes on <html> as --zoom, and the stylesheet divides by it whatever is
 * measured from those buttons. The app is also told how tall the top strip is on screen, and
 * centres its buttons in it (desktop/main.cjs).
 */
export const BAR = 60; // px on screen: the top strip at 100% and below. In globals.css too.
export const MIN_BAR = 52; // the page's px: zoomed in, the strip stays as tall as a header needs

/** The zoom as the app gives it or, without that, as the window's two widths imply. */
export function zoomOf(given: unknown, outer: number, inner: number): number {
  const zoom =
    typeof given === "number" ? given : outer > 0 && inner > 0 ? Math.round((outer / inner) * 100) / 100 : 1;
  return zoom >= 0.2 && zoom <= 5 ? zoom : 1;
}

/** How tall the top strip is on screen. */
export function barOnScreen(zoom: number): number {
  return Math.max(BAR, MIN_BAR * zoom);
}

/** Runs in <head> after the theme's script, which marks the desktop app. Zooming resizes the
 * page, so "resize" is when to look again. */
export const ZOOM_SCRIPT = `(function(){var d=document.documentElement;if(!d.dataset.desktop)return;var last;
function z(){var b=window.zwansDesktop,g;try{g=b&&b.zoom&&b.zoom()}catch(e){}
var f=(${zoomOf.toString()})(g,window.outerWidth,window.innerWidth);if(f===last)return;last=f;d.style.setProperty("--zoom",String(f));
try{b.setBarHeight(Math.max(${BAR},${MIN_BAR}*f))}catch(e){}}
z();window.addEventListener("resize",z);window.addEventListener("load",z)})();`;
