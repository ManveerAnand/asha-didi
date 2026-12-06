import react from "@vitejs/plugin-react";
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join, relative } from "node:path";
import { defineConfig, type Plugin } from "vite";

// Writes the built file list into dist/sw.js so the service worker can precache the whole app.
function precacheList(): Plugin {
  let outDir = "dist";
  return {
    name: "asha-precache",
    apply: "build",
    configResolved(config) { outDir = config.build.outDir; },
    closeBundle() {
      const files: string[] = [];
      const walk = (dir: string) => readdirSync(dir, { withFileTypes: true }).forEach((entry) => {
        const path = join(dir, entry.name);
        if (entry.isDirectory()) walk(path);
        else if (entry.name !== "sw.js") files.push("/" + relative(outDir, path).replaceAll("\\", "/"));
      });
      walk(outDir);
      files.sort();
      const hash = createHash("sha256");
      for (const file of files) hash.update(file).update(readFileSync(join(outDir, file)));
      const sw = join(outDir, "sw.js");
      writeFileSync(sw, `self.__PRECACHE__ = ${JSON.stringify(files)};\nself.__VERSION__ = "${hash.digest("hex").slice(0, 12)}";\n`
        + readFileSync(sw, "utf8"));
    },
  };
}

export default defineConfig({
  plugins: [react(), precacheList()],
  server: {
    proxy: {
      "/api": "http://localhost:3001",
    },
  },
});
