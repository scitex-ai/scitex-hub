/** Replace the build manifest in one step, so Django never reads half of it. */
import { mkdirSync, renameSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import type { Plugin } from "vite";

const MANIFEST = ".vite/manifest.json";

/**
 * Rollup empties an existing file and then fills it. A page rendered in between
 * read a cut-off manifest and answered 500 (dev, 2026-12-21). Here the manifest
 * is taken out of Rollup's own writing, put beside the old one under another
 * name, and renamed over it once every script it names is on disk.
 */
export function atomicManifest(): Plugin {
  let manifest: string | Uint8Array | null = null;
  return {
    name: "scitex-atomic-manifest",
    apply: "build",
    generateBundle: {
      // After Vite's own plugin has added the manifest to the bundle.
      order: "post",
      handler(_options, bundle) {
        const asset = bundle[MANIFEST];
        if (asset?.type !== "asset") {
          this.error(`the build made no ${MANIFEST}`);
        }
        manifest = asset.source;
        delete bundle[MANIFEST];
      },
    },
    writeBundle(options) {
      if (manifest === null || !options.dir) {
        this.error(`no place to write ${MANIFEST}`);
      }
      const target = resolve(options.dir, MANIFEST);
      const written = `${target}.${process.pid}.tmp`;
      mkdirSync(dirname(target), { recursive: true });
      writeFileSync(written, manifest);
      renameSync(written, target);
      manifest = null;
    },
  };
}
