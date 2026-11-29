// Cross-platform launcher for the AI service:
//   node ai-service/run.mjs setup           create .venv and install requirements
//   node ai-service/run.mjs test [...]      run the tests (no model key or network needed)
//   node ai-service/run.mjs start [...]     serve on 127.0.0.1 (never expose it publicly)
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = dirname(fileURLToPath(import.meta.url));
const isWin = process.platform === "win32";
const python = join(root, ".venv", isWin ? "Scripts/python.exe" : "bin/python");
const [cmd = "", ...rest] = process.argv.slice(2);

function run(exe, args) {
  const res = spawnSync(exe, args, { cwd: root, stdio: "inherit" });
  if (res.error) {
    console.error(`[ai] failed to start ${exe}: ${res.error.message}`);
    process.exit(1);
  }
  return res.status ?? 1;
}

if (cmd === "setup") {
  if (!existsSync(python)) {
    const status = run(isWin ? "python" : "python3", ["-m", "venv", ".venv"]);
    if (status) process.exit(status);
  }
  process.exit(run(python, ["-m", "pip", "install", "-r", "requirements.txt"]));
}

if (!existsSync(python)) {
  console.error("[ai] Python env missing. Run `npm run ai:setup` first (needs Python 3.11+).");
  process.exit(1);
}

if (cmd === "test") process.exit(run(python, ["-m", "pytest", ...rest]));
if (cmd === "start") process.exit(run(python, ["-m", "app", ...rest]));

console.error("usage: node ai-service/run.mjs setup | test | start");
process.exit(1);
