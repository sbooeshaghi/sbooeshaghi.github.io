import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

// The SQLite build and both offline JS projections use the same accepted metadata.
export function siteGraph() {
  const script = fileURLToPath(new URL("../work_bibliography.py", import.meta.url));
  return JSON.parse(execFileSync("python3", [script], {encoding:"utf8", maxBuffer:128 * 1024 * 1024}));
}
