import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests/browser",
  workers: 1,
  use: {
    baseURL: "http://127.0.0.1:3001",
    headless: true,
    launchOptions: {
      ...(process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE
        ? { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE }
        : {}),
      args: ["--no-sandbox"],
    },
    trace: "retain-on-failure",
  },
  webServer: {
    command: "yarn dev",
    url: "http://127.0.0.1:3001",
    reuseExistingServer: false,
    env: {
      CLIENT_ORIGIN: "http://127.0.0.1:3001",
      MQTT_ENABLED: "false",
      PORT: "3001",
    },
    timeout: 30000,
  },
});
