import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

function noticeFiles(dir) {
  return readdirSync(dir).sort().flatMap(name => {
    if (!/^(licen[cs]e|notice|copyright)/i.test(name)) return [];
    const path = join(dir, name);
    return statSync(path).isDirectory() ? noticeFiles(path) : [path];
  });
}

// Collect notices from packages that contributed code to the browser build.
export function bundledNotices() {
  return {
    name: "prism-bundled-notices",
    generateBundle(_, bundle) {
      const packages = new Map();
      for (const chunk of Object.values(bundle)) {
        if (chunk.type !== "chunk") continue;
        for (const id of Object.keys(chunk.modules)) {
          const clean = id.replace(/^\0/, "").replaceAll("\\", "/");
          const match = /^(.*\/node_modules\/((?:@[^/]+\/)?[^/?]+))\//.exec(clean);
          if (match) packages.set(match[2], match[1]);
        }
      }
      const notices = [readFileSync("public/ThreeUI-LICENSE.txt", "utf8")];
      for (const [name, dir] of [...packages].sort()) {
        const pkg = JSON.parse(readFileSync(join(dir, "package.json"), "utf8"));
        const files = noticeFiles(dir);
        if (!files.length) this.error("Missing third-party license for " + name);
        for (const file of files) {
          notices.push(name + " " + pkg.version + " · " + file.slice(dir.length + 1) + "\n\n" + readFileSync(file, "utf8"));
        }
      }
      this.emitFile({ type: "asset", fileName: "LICENSE.txt", source: readFileSync("../LICENSE", "utf8") });
      this.emitFile({ type: "asset", fileName: "THIRD-PARTY-NOTICES.txt", source: notices.join("\n\n") });
    }
  };
}
