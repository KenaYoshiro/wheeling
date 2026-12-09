// Runs INSIDE the sandbox (network off): run each pick's smoke test with `node --test`.
//
//     node node_smoke.mjs spec.json result.json [timeout]
//
// spec: {"tests": {"<name>": "/work/.wheeling/smoke/<name>.test.mjs", ...}}
// result: {"<name>": {"ok": bool, "seconds": number, "output": string}, ...}
//
// The test files sit under /work, so `import "<name>"` resolves to /work/node_modules. Each runs
// in its own process from a fresh folder in /tmp, with a timeout.
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const TAIL = 4000;
const [spec, out, timeoutArg] = process.argv.slice(2);
const timeout = Number(timeoutArg ?? 30) * 1000;
const env = { ...process.env, NO_COLOR: "1" };
delete env.FORCE_COLOR;
const results = {};
for (const [name, file] of Object.entries(JSON.parse(readFileSync(spec, "utf8")).tests)) {
  const start = Date.now();
  const p = spawnSync("node", ["--test", "--test-reporter=spec", file],
                      { cwd: mkdtempSync(join(tmpdir(), "smoke-")), encoding: "utf8", timeout, env });
  const timedOut = p.error?.code === "ETIMEDOUT" || p.signal === "SIGTERM";
  const ok = p.status === 0 && !timedOut;
  results[name] = {
    ok, seconds: (Date.now() - start) / 1000,
    output: ok ? "" : timedOut ? `The smoke test took longer than ${timeout / 1000} s.`
                               : `${p.stdout ?? ""}${p.stderr ?? ""}`.slice(-TAIL),
  };
}
writeFileSync(out, JSON.stringify(results));
