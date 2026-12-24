import { defineConfig } from "@playwright/test";

// Real Chrome, with its built-in fake microphone and camera (a beep and a test
// pattern) and a simulated VerboTech server. This checks how the website
// behaves. It says nothing about real microphones, phones or scoring.
export default defineConfig({
  testDir: ".",
  outputDir: "../test-results",
  timeout: 40_000,
  fullyParallel: true,
  workers: 4,
  forbidOnly: true,
  reporter: "line",
  use: {
    baseURL: "http://127.0.0.1:5299",
    channel: "chrome",
    launchOptions: { args: ["--use-fake-device-for-media-stream", "--autoplay-policy=no-user-gesture-required"] },
  },
  webServer: { command: "npx vite --config e2e/vite.config.js", cwd: "..", url: "http://127.0.0.1:5299", reuseExistingServer: false },
});
