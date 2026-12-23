import { readdirSync } from "node:fs";
import { join } from "node:path";
import { execFileSync } from "node:child_process";
function checkDirectory(directory) {
  for (const entry of readdirSync(directory, { withFileTypes: true })) {
    const path = join(directory, entry.name);
    if (entry.isDirectory() && entry.name !== "views") checkDirectory(path);
    else if (entry.isFile() && path.endsWith(".js"))
      execFileSync(process.execPath, ["--check", path], { stdio: "inherit" });
  }
}
checkDirectory("src");
checkDirectory("scripts");
execFileSync(process.execPath, ["--check", "server.js"], { stdio: "inherit" });
console.log(
  "Backend JavaScript syntax passed. Run yarn build to validate React.",
);
