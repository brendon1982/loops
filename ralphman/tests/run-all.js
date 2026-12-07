"use strict";

// Runs every *.test.js file in this directory as a child process and
// reports an overall pass/fail. Used by the Ralph loop to verify the
// client code has no bugs.

const { spawnSync } = require("child_process");
const fs = require("fs");
const path = require("path");

const dir = __dirname;
const files = fs.readdirSync(dir)
  .filter((f) => f.endsWith(".test.js"))
  .sort();

let failed = 0;
for (const file of files) {
  console.log("=== " + file + " ===");
  const result = spawnSync(process.execPath, [path.join(dir, file)],
    { stdio: "inherit" });
  if (result.status !== 0) failed++;
}

console.log("\n" + (files.length - failed) + "/" + files.length +
  " test files passed");
process.exit(failed > 0 ? 1 : 0);
