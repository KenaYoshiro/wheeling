// Runs INSIDE the sandbox (network off): import every pick.
//
//     node node_imports.mjs spec.json result.json [timeout]
//
// spec: {"packages": ["marked", "zod", ...]}
// result: {"<name>": {"ok": bool, "modules": [name], "seconds": number, "output": string}, ...}
//
// Each import runs in its own node process from /work (so /work/node_modules resolves), with a
// timeout. Dynamic import() loads ES modules and CommonJS alike.
import { spawnSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";

const TAIL = 4000;
const [spec, out, timeoutArg] = process.argv.slice(2);
const timeout = Number(timeoutArg ?? 30) * 1000;
const results = {};
for (const name of JSON.parse(readFileSync(spec, "utf8")).packages) {
  const start = Date.now();
  const p = spawnSync("node", ["--input-type=module", "-e", `await import(${JSON.stringify(name)})`],
                      { cwd: "/work", encoding: "utf8", timeout });
  const timedOut = p.error?.code === "ETIMEDOUT" || p.signal === "SIGTERM";
  const ok = p.status === 0 && !timedOut;
  results[name] = {
    ok, modules: [name], seconds: (Date.now() - start) / 1000,
    output: ok ? "" : timedOut ? `Importing ${name} took longer than ${timeout / 1000} s.`
                               : `${p.stdout ?? ""}${p.stderr ?? ""}`.slice(-TAIL),
  };
}
writeFileSync(out, JSON.stringify(results));
