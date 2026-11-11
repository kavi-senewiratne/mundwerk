// @ts-check
const { defineConfig } = require("@playwright/test");

module.exports = defineConfig({
  testDir: "./tests",
  timeout: 60_000,
  retries: 0,
  workers: 1,
  reporter: [["list"]],
  use: { trace: "retain-on-failure" },
  projects: [
    { name: "fake-server", testMatch: /.*\.spec\.js/, grepInvert: /@real|@xvfb/ },
    { name: "real-server", testMatch: /.*\.spec\.js/, grep: /@real/ },
    { name: "xvfb", testMatch: /.*\.spec\.js/, grep: /@xvfb/ },
  ],
});
