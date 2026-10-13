// Captures full-page screenshots of each route × viewport × color scheme.
// Usage: node scripts/screenshots.mjs --base-url http://localhost:3000 --out shots [--config screenshots.config.json]
// Writes <out>/<route>-<viewport>-<scheme>.png and <out>/manifest.json.
import { chromium } from "playwright";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { parseArgs } from "node:util";

const { values: args } = parseArgs({
  options: {
    "base-url": { type: "string", default: "http://localhost:3000" },
    out: { type: "string", default: "shots" },
    config: { type: "string", default: "screenshots.config.json" },
  },
});

const config = JSON.parse(await readFile(args.config, "utf8"));
await mkdir(args.out, { recursive: true });

const browser = await chromium.launch();
const shots = [];
try {
  for (const scheme of config.colorSchemes ?? ["light"]) {
    for (const vp of config.viewports) {
      const context = await browser.newContext({
        viewport: { width: vp.width, height: vp.height },
        colorScheme: scheme,
        reducedMotion: "reduce",
      });
      const page = await context.newPage();
      for (const route of config.routes) {
        const file = `${route.name}-${vp.name}-${scheme}.png`;
        try {
          await page.goto(new URL(route.path, args["base-url"]).href, { waitUntil: "networkidle" });
          await page.screenshot({ path: join(args.out, file), fullPage: true });
          shots.push({ route: route.name, viewport: vp.name, scheme, file });
        } catch (err) {
          // A route that doesn't exist yet (e.g. on the base branch) shouldn't fail the run.
          console.warn(`skip ${file}: ${err.message}`);
          shots.push({ route: route.name, viewport: vp.name, scheme, file: null });
        }
      }
      await context.close();
    }
  }
} finally {
  await browser.close();
}
await writeFile(join(args.out, "manifest.json"), JSON.stringify(shots, null, 2));
console.log(`captured ${shots.filter((s) => s.file).length}/${shots.length} screenshots in ${args.out}`);
