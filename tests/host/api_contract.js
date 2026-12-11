/* Static contract check: every `Core.x` / `Render.x` / `Scope.x` / `Report.x`
 * reference in the front-end code must be an exported member.
 *
 * This is how the report's `Core.fmtBitrate` typo (which silently killed the
 * whole boot script) is caught without a browser: evaluate each shared module
 * in a sandbox, read its real exports, then scan the call sites.
 *
 * Usage: node api_contract.js <modules.json> <sources.json>
 * Both inputs are JSON arrays of absolute paths, in evaluation order.
 *
 * Prints {"unknown":[{file, ref, line}], "exports":{...}} and exits 0 always:
 * the test decides what a failure is.
 */
"use strict";

const fs = require("fs");
const vm = require("vm");

const [modulesPath, sourcesPath] = process.argv.slice(2);
if (!modulesPath || !sourcesPath) {
  process.stderr.write("usage: node api_contract.js <modules.json> <sources.json>\n");
  process.exit(2);
}

const modules = JSON.parse(fs.readFileSync(modulesPath, "utf8"));
const sources = JSON.parse(fs.readFileSync(sourcesPath, "utf8"));

const sandbox = {
  window: {},
  document: {
    getElementById: () => null,
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener: () => {},
  },
  console,
};
sandbox.window = sandbox;
vm.createContext(sandbox);

const exportsByNS = {};
for (const mod of modules) {
  const before = Object.keys(sandbox);
  vm.runInContext(fs.readFileSync(mod, "utf8"), sandbox, { filename: mod });
  for (const key of Object.keys(sandbox)) {
    if (before.indexOf(key) === -1 && key !== "window") {
      const value = sandbox[key];
      if (value && (typeof value === "object" || typeof value === "function")) {
        exportsByNS[key] = Object.keys(value);
      }
    }
  }
}

const unknown = [];
const re = /\b(Core|Render|Scope|Report)\.([A-Za-z_]\w*)/g;
for (const src of sources) {
  const text = fs.readFileSync(src, "utf8");
  let m;
  re.lastIndex = 0;
  while ((m = re.exec(text)) !== null) {
    const ns = m[1], member = m[2];
    const allowed = exportsByNS[ns];
    if (!allowed) continue;
    if (allowed.indexOf(member) === -1) {
      unknown.push({
        file: src.split(/[\\/]/).pop(),
        ref: ns + "." + member,
        line: text.slice(0, m.index).split("\n").length,
      });
    }
  }
}

process.stdout.write(JSON.stringify({ unknown: unknown, exports: exportsByNS }));
