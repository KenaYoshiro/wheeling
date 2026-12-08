// Runs INSIDE the sandbox (network on): install the picks into /work/node_modules with npm.
//
//     node node_install.mjs spec.json result.json
//
// spec: {"packages": [["marked", "15.0.0"], ["zod", null], ...]}
// result: {"<name>": {"ok": bool, "built": false, "seconds": number, "output": string}, ...}
//
// Install scripts never run (--ignore-scripts). A failed combined install is retried one pick at a
// time to find the culprit, then the good ones are installed together again.
import { spawnSync } from "node:child_process";
import { readFileSync, writeFileSync, existsSync } from "node:fs";

const TAIL = 4000;
const [spec, out] = process.argv.slice(2);
const packages = JSON.parse(readFileSync(spec, "utf8")).packages;
const pins = Object.fromEntries(packages.map(([name, version]) => [name, version ? `${name}@${version}` : name]));

if (!existsSync("/work/package.json")) {
  writeFileSync("/work/package.json", JSON.stringify({ name: "wheeling-sandbox", private: true }, null, 2));
}

function install(list) {
  const p = spawnSync("npm", ["install", "--ignore-scripts", "--no-audit", "--no-fund", "--save-exact", ...list],
                      { cwd: "/work", encoding: "utf8" });
  return [p.status ?? 1, `${p.stdout ?? ""}${p.stderr ?? ""}${p.error ?? ""}`.slice(-TAIL)];
}

const results = {};
let start = Date.now();
let [code, output] = install(Object.values(pins));
if (code === 0) {
  const each = (Date.now() - start) / 1000 / Math.max(1, packages.length);
  for (const name of Object.keys(pins)) results[name] = { ok: true, built: false, seconds: each, output: "" };
} else {
  for (const [name, pin] of Object.entries(pins)) {
    start = Date.now();
    [code, output] = install([pin]);
    results[name] = { ok: code === 0, built: false, seconds: (Date.now() - start) / 1000,
                      output: code === 0 ? "" : output };
  }
  const good = Object.keys(pins).filter((n) => results[n].ok);
  if (good.length > 1) {
    [code, output] = install(good.map((n) => pins[n]));
    if (code !== 0) {
      for (const n of good) Object.assign(results[n], { ok: false, output: `The picks can't be installed together:\n${output}` });
    }
  }
}
writeFileSync(out, JSON.stringify(results));
