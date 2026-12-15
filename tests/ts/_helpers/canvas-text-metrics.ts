/**
 * Canvas 2D text metrics for jsdom, scoped to what a text-measuring library
 * such as @hpcc-js/wasm-graphviz needs.
 *
 * Since 1.32, `Graphviz.load()` measures label widths with Canvas 2D
 * `measureText` whenever `document` (or `OffscreenCanvas`) exists, and throws
 * "Graphviz text measurement requires a Canvas 2D context" when
 * `getContext("2d")` returns null. Every browser returns a context. jsdom
 * returns null unless the native `canvas` npm package is installed, which the
 * hub does not ship because its images run `npm install` with dev
 * dependencies.
 *
 * This helper supplies the two members that measurement uses and nothing
 * else:
 * - `font`: a setter that, like a browser, keeps the previous value when the
 *   string has no `<size>px <family>` part. The library relies on that to
 *   detect a font it cannot use.
 * - `measureText(text).width`: a fixed average advance (0.6 em per character).
 *   That is deterministic, not glyph-accurate. Layout code in the library
 *   still runs unchanged; tests must not assert exact widths.
 *
 * Any other context type, or any other 2D method, stays unimplemented, as in
 * plain jsdom. When a real 2D context is already available (the `canvas`
 * package is installed), the helper does nothing.
 */

const AVERAGE_ADVANCE_EM = 0.6;
const FONT_SIZE = /(?:^|\s)(\d*\.?\d+)px\s+\S/;

class TextMetricsContext2D {
  private _font = "10px sans-serif";
  private _size = 10;

  get font(): string {
    return this._font;
  }

  set font(value: string) {
    const match = FONT_SIZE.exec(String(value));
    if (!match) return;
    this._font = String(value);
    this._size = Number(match[1]);
  }

  measureText(text: string): { width: number } {
    return { width: String(text).length * this._size * AVERAGE_ADVANCE_EM };
  }
}

/**
 * Give jsdom canvases a text-metrics-only 2D context. Returns a function that
 * restores the original `getContext`. Call it in `beforeAll` / `afterAll`,
 * not per test: libraries such as Graphviz keep the context they created at
 * load time for the rest of the file.
 */
export function installCanvasTextMetrics(): () => void {
  const prototype = HTMLCanvasElement.prototype;
  const original = prototype.getContext;
  if (document.createElement("canvas").getContext("2d") !== null) {
    return () => {};
  }
  const contexts = new WeakMap<HTMLCanvasElement, TextMetricsContext2D>();
  prototype.getContext = function (this: HTMLCanvasElement, type: string) {
    if (type !== "2d") return null;
    let context = contexts.get(this);
    if (!context) {
      context = new TextMetricsContext2D();
      contexts.set(this, context);
    }
    return context;
  } as typeof prototype.getContext;
  return () => {
    prototype.getContext = original;
  };
}
