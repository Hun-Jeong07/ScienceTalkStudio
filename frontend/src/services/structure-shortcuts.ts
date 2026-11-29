import type { Segment, StructureUndo } from "../types";

export function structureCandidateChanged(
  candidate: Pick<StructureUndo, "current_segments"> | null | undefined,
  segments: Segment[],
) {
  return !!candidate?.current_segments.some(
    (s) =>
      segments.find((current) => current.id === s.id)?.revision !== s.revision,
  );
}

/** Resolve editor-only commands without taking native text undo/redo or IME keys. */
export function structureShortcut(
  event: KeyboardEvent,
  root: HTMLElement,
): "undo" | "redo" | null {
  if (
    event.defaultPrevented ||
    event.repeat ||
    event.isComposing ||
    event.keyCode === 229 ||
    event.altKey ||
    event.ctrlKey === event.metaKey ||
    !root.contains(event.target as Node)
  )
    return null;
  const nativeEditing =
    'input,textarea,select,[contenteditable]:not([contenteditable="false"]),[role="textbox"],[role="searchbox"],[role="combobox"],[role="spinbutton"],dialog,[role="dialog"],[role="alertdialog"]';
  if (
    event
      .composedPath()
      .some((node) => node instanceof Element && node.closest(nativeEditing))
  )
    return null;
  // Korean layouts can report a Hangul key while the physical shortcut key stays KeyZ/KeyY.
  const key = /^[a-z]$/i.test(event.key)
    ? event.key.toLowerCase()
    : event.key.length === 1 && event.code === "KeyZ"
      ? "z"
      : event.key.length === 1 && event.code === "KeyY"
        ? "y"
        : "";
  if (key === "z") return event.shiftKey ? "redo" : "undo";
  if (key === "y" && event.ctrlKey && !event.shiftKey) return "redo";
  return null;
}
