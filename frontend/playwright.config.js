import { defineConfig } from "@playwright/test";
import { resolve } from "node:path";

export default defineConfig({
  testDir: "./tests",
  timeout: 40000,
  expect: { timeout: 12000 },
  fullyParallel: false,
  workers: 1,
  reporter: "list",
  outputDir: "./test-results",
  use: {
    baseURL: "http://127.0.0.1:8062",
    viewport: { width: 1440, height: 1000 },
    channel: process.platform === "win32" ? "msedge" : undefined,
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
  webServer: {
    command: `"${process.env.PAPERDESK_TEST_PYTHON || resolve("../.paperdesk-venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python")}" "${resolve("../tests/frontend_server.py")}"`,
    url: "http://127.0.0.1:8062/api/status",
    reuseExistingServer: false,
    timeout: 40000,
  },
});
