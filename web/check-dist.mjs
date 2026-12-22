import { readFileSync, readdirSync } from "node:fs";
const { answers } = JSON.parse(readFileSync("demo/recording.json", "utf8"));

const markers = [answers["/v1/regressions/4"].trace_id, answers["/v1/eval-runs/6"].label];
for (const path of readdirSync("dist", { recursive: true, withFileTypes: true })) {
  if (!path.isFile()) continue;
  const contents = readFileSync(`${path.parentPath}/${path.name}`);
  if (path.name === "recording.json" || markers.some(value => contents.includes(value))) {
    throw Error(`Demo data found in ${path.name}`);
  }
}
