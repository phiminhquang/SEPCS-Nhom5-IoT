import dotenv from "dotenv";
import { join } from "node:path";
export function loadEnvironment(root, environment = process.env) {
  const inherited = new Set(Object.keys(environment));
  dotenv.config({
    path: join(root, ".env"),
    processEnv: environment,
    quiet: true,
  });
  const legacy =
    dotenv.config({
      path: join(root, "cloud_hub", ".env.local"),
      processEnv: {},
      quiet: true,
    }).parsed || {};
  for (const [key, value] of Object.entries(legacy))
    if (value && !inherited.has(key) && !environment[key])
      environment[key] = value;
  return environment;
}
