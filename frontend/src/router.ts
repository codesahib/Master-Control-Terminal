import { useLayoutEffect, useRef, useSyncExternalStore } from "react";

// ponytail: tiny hash router; swap for react-router if routes ever need loaders or nesting.
function subscribe(callback: () => void) {
  window.addEventListener("hashchange", callback);
  return () => window.removeEventListener("hashchange", callback);
}

export function useRoute() {
  const hash = useSyncExternalStore(subscribe, () => window.location.hash);
  const [path, query = ""] = (hash.replace(/^#/, "") || "/overview").split("?");
  const parts = path.split("/").filter(Boolean);
  return { path: `/${parts.join("/")}`, parts, params: new URLSearchParams(query) };
}

export function href(path: string, params?: Record<string, string | undefined>) {
  const query = new URLSearchParams(Object.entries(params ?? {}).filter((entry): entry is [string, string] => Boolean(entry[1]))).toString();
  return `#${path}${query ? `?${query}` : ""}`;
}

// Browser history and dialogs. Each open dialog has one history entry, and a dialog with edited fields has a second
// one for its "Discard?" question. So Back closes the top layer and leaves the page behind it alone.
// history.state.depth counts those entries. A link or navigate() adds an entry with no state, so it is not taken for Back.
export interface OpenDialog {
  close: () => void;
  edited: boolean;
}

const openDialogs: OpenDialog[] = []; // topmost last
let removing = false; // our own history.go() has not arrived yet
let addLater = false; // a tap came while removing

// Chrome skips entries that a page adds without a tap or key press, and then Back leaves the app. So `add` is set only
// after one, and each adds at most one entry.
function syncHistory(add: boolean) {
  if (removing) {
    addLater ||= add;
    return;
  }
  const depth: number = history.state?.depth ?? 0;
  const wanted = openDialogs.length + (openDialogs[openDialogs.length - 1]?.edited ? 1 : 0);
  if (depth > wanted) {
    removing = true;
    history.go(wanted - depth);
  } else if (add && depth < wanted) {
    if (!history.state) history.replaceState({ depth: 0 }, "");
    history.pushState({ depth: depth + 1 }, "");
  }
}

// The timeouts let React commit first, so swapping one dialog for another keeps its entry.
window.addEventListener("popstate", () => {
  if (removing) {
    const add = addLater;
    removing = addLater = false;
    setTimeout(() => syncHistory(add));
    return;
  }
  if (history.state) openDialogs[openDialogs.length - 1]?.close();
  setTimeout(() => syncHistory(false));
});
for (const type of ["click", "keydown", "input"]) {
  window.addEventListener(type, (event) => {
    if ((event as KeyboardEvent).key !== "Escape") setTimeout(() => syncHistory(true));
    else if (openDialogs.length) {
      event.preventDefault();
      openDialogs[openDialogs.length - 1].close();
    }
  });
}

export function trackDialog(dialog: OpenDialog) {
  openDialogs.push(dialog);
  return () => {
    openDialogs.splice(openDialogs.indexOf(dialog), 1);
    setTimeout(() => syncHistory(false));
  };
}

// A new page starts at the top. Back and Forward keep the position that the browser restores.
export function useScrollToTop(path: string) {
  const lastPath = useRef("");
  useLayoutEffect(() => {
    const newPage = lastPath.current !== path;
    lastPath.current = path;
    if (history.state || openDialogs.length) return; // Back or Forward, or syncHistory marks it
    history.replaceState({ depth: 0 }, "");
    if (newPage) window.scrollTo(0, 0);
  }, [path, window.location.hash]);
}

export function navigate(path: string, params?: Record<string, string | undefined>) {
  window.location.hash = href(path, params);
}
