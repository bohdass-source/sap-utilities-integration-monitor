import { defineConfig } from "@playwright/test";

import base from "./playwright.config";

/** Renews the pictures in docs/images. No test, so it is not part of the normal run. */
export default defineConfig({ ...base, testDir: "./screenshots", use: { ...base.use, trace: "off", screenshot: "off" } });
