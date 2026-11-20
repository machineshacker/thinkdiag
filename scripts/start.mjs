#!/usr/bin/env node
// One-command launcher for the Think Diag web tool.
//
//   macOS / Linux:  ./start.sh
//   Windows:        start.cmd   (or double-click it)
//   Any platform:   npm start
//
// It checks Node, makes sure node_modules matches this OS/CPU and the
// lockfile (reinstalling from scratch if not), then starts Vite and opens
// the browser. Uses only Node built-ins so it runs before anything is installed.

import { spawn, spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const modules = join(root, "node_modules");
const lockfile = join(root, "package-lock.json");
const stampFile = join(modules, ".think-diag-install");
const isWindows = process.platform === "win32";

const log = (msg) => console.log(`\x1b[36m[think-diag]\x1b[0m ${msg}`);
const fail = (msg) => {
  console.error(`\x1b[31m[think-diag] ${msg}\x1b[0m`);
  process.exit(1);
};

// 1. Node version (Vite 8 / Rolldown need ^20.19 or >=22.12).
const [major, minor] = process.versions.node.split(".").map(Number);
if (!(major > 22 || (major === 22 && minor >= 12) || (major === 20 && minor >= 19))) {
  fail(
    `Node ${process.versions.node} is too old. Install Node 22 LTS or newer from https://nodejs.org and try again.`,
  );
}

// 2. Is node_modules valid for this machine and this lockfile?
function expectedStamp() {
  const lock = existsSync(lockfile) ? readFileSync(lockfile) : Buffer.from("");
  return JSON.stringify({
    platform: process.platform,
    arch: process.arch,
    node: major,
    lock: createHash("sha256").update(lock).digest("hex"),
  });
}

async function viteLoads() {
  // Importing vite also loads Rolldown's native binary, so this catches
  // missing dist folders and binaries built for another OS.
  const entry = join(modules, "vite", "dist", "node", "index.js");
  if (!existsSync(entry)) return false;
  const probe = spawnSync(
    process.execPath,
    ["--input-type=module", "-e", `await import(${JSON.stringify(pathToFileURL(entry).href)})`],
    { cwd: root, stdio: "ignore" },
  );
  return probe.status === 0;
}

function install() {
  log("Installing dependencies (first run or after an update; takes a minute)...");
  rmSync(modules, { recursive: true, force: true });
  const args = existsSync(lockfile) ? ["ci"] : ["install"];
  const res = spawnSync("npm", [...args, "--no-audit", "--no-fund"], {
    cwd: root,
    stdio: "inherit",
    shell: isWindows, // npm is npm.cmd on Windows
  });
  if (res.error) fail(`Could not run npm: ${res.error.message}. Is Node.js installed correctly?`);
  if (res.status !== 0) fail("npm install failed. Check your internet connection and the messages above.");
  writeFileSync(stampFile, expectedStamp());
}

const stampOk = existsSync(stampFile) && readFileSync(stampFile, "utf8") === expectedStamp();
if (!stampOk || !(await viteLoads())) {
  install();
  if (!(await viteLoads())) fail("Vite still fails to load after a clean install. Please report this.");
}

// 3. Start the dev server and open the browser.
log("Starting the web tool. Use Chrome or Edge, since Web Serial needs a Chromium browser.");
log("Press Ctrl+C to stop.");
const vite = spawn(
  process.execPath,
  [join(modules, "vite", "bin", "vite.js"), "--open", ...process.argv.slice(2)],
  { cwd: root, stdio: "inherit" },
);
for (const sig of ["SIGINT", "SIGTERM"]) process.on(sig, () => vite.kill(sig));
vite.on("exit", (code) => process.exit(code ?? 0));
