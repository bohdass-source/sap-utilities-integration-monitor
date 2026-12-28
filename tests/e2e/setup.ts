import { execSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";

export const ROOT = path.resolve(import.meta.dirname, "../..");

/** Creates fresh demo workspaces, so a run never depends on, or changes, what a person did before. */
export default function setup(): void {
  const run = Date.now().toString(36);
  process.env.E2E_STORY = `e2e-story-${run}`;
  process.env.E2E_READ = `e2e-read-${run}`;
  process.env.E2E_WORK = `e2e-work-${run}`;
  process.env.DEMO_USER_PASSWORD ??= passwordFromEnvFile();
  const cli = process.env.E2E_CLI ?? "docker compose exec -T api python -m app.cli";
  for (const workspace of [process.env.E2E_STORY, process.env.E2E_READ, process.env.E2E_WORK]) {
    execSync(`${cli} demo seed --profile quick --workspace ${workspace}`, {
      cwd: process.env.E2E_CLI_DIR ?? ROOT,
      stdio: "inherit",
    });
  }
}

function passwordFromEnvFile(): string {
  const file = path.join(ROOT, ".env");
  const line = existsSync(file)
    ? readFileSync(file, "utf8")
        .split("\n")
        .find((text) => text.startsWith("DEMO_USER_PASSWORD="))
    : undefined;
  const value = line?.slice(line.indexOf("=") + 1).trim();
  if (!value) throw new Error("DEMO_USER_PASSWORD is missing. Run scripts/init_demo.py first.");
  return value;
}
