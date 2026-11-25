import { vi } from "vitest";

// jsdom has no pointer capture/layout. Media behavior remains separately mocked.
export function pointerFixture() {
  class TestPointerEvent extends MouseEvent {
    pointerId: number;
    isPrimary: boolean;
    pointerType: string;
    constructor(type: string, init: PointerEventInit = {}) {
      super(type, init);
      this.pointerId = init.pointerId ?? 1;
      this.isPrimary = init.isPrimary ?? true;
      this.pointerType = init.pointerType ?? "mouse";
    }
  }
  vi.stubGlobal("PointerEvent", TestPointerEvent);
  const names = [
    "setPointerCapture",
    "releasePointerCapture",
    "hasPointerCapture",
  ] as const;
  const descriptors = names.map((name) =>
    Object.getOwnPropertyDescriptor(HTMLElement.prototype, name),
  );
  const captured = new Set<number>();
  Object.defineProperties(HTMLElement.prototype, {
    setPointerCapture: {
      configurable: true,
      value: vi.fn((id: number) => captured.add(id)),
    },
    releasePointerCapture: {
      configurable: true,
      value: vi.fn((id: number) => captured.delete(id)),
    },
    hasPointerCapture: {
      configurable: true,
      value: (id: number) => captured.has(id),
    },
  });
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue({
    left: 100,
    right: 600,
    top: 0,
    bottom: 100,
    width: 500,
    height: 100,
    x: 100,
    y: 0,
    toJSON: () => ({}),
  });
  return () =>
    names.forEach((name, index) => {
      if (descriptors[index])
        Object.defineProperty(HTMLElement.prototype, name, descriptors[index]!);
      else
        delete (HTMLElement.prototype as unknown as Record<string, unknown>)[
          name
        ];
    });
}
