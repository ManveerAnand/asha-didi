import react from "@vitejs/plugin-react";
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join, relative } from "node:path";
import { defineConfig, type Plugin } from "vite";

// Writes split precache manifests into dist/sw.js:
// - __SHELL__ (small core app files, cached atomically, versioned by __VERSION__)
// - __AUDIO__ (per-file content-hashed audio clips, cached resiliently in a persistent cache)
function precacheList(): Plugin {
  let outDir = "dist";
  return {
    name: "asha-precache",
    apply: "build",
    configResolved(config) { outDir = config.build.outDir; },
    closeBundle() {
      const shell: string[] = [];
      const audio: Record<string, string> = {};
      const walk = (dir: string) => readdirSync(dir, { withFileTypes: true }).forEach((entry) => {
        const path = join(dir, entry.name);
        if (entry.isDirectory()) walk(path);
        else if (entry.name !== "sw.js") {
          const url = "/" + relative(outDir, path).replaceAll("\\", "/");
          // Face models are big: cache them per file like audio, so a slow download never fails the shell install.
          if (url.startsWith("/audio/") || url.startsWith("/models/")) {
            const fileHash = createHash("sha256").update(readFileSync(path)).digest("hex").slice(0, 8);
            audio[url] = fileHash;
          } else {
            shell.push(url);
          }
        }
      });
      walk(outDir);
      shell.sort();
      const sortedAudio = Object.fromEntries(Object.keys(audio).sort().map((k) => [k, audio[k]]));
      const hash = createHash("sha256");
      for (const file of shell) hash.update(file).update(readFileSync(join(outDir, file)));
      const sw = join(outDir, "sw.js");
      const banner = [
        `self.__SHELL__ = ${JSON.stringify(shell)};`,
        `self.__AUDIO__ = ${JSON.stringify(sortedAudio)};`,
        `self.__PRECACHE__ = self.__SHELL__;`,
        `self.__VERSION__ = "${hash.digest("hex").slice(0, 12)}";`,
      ].join("\n") + "\n";
      writeFileSync(sw, banner + readFileSync(sw, "utf8"));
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
