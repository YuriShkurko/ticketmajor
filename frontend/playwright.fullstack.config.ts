/// <reference types="node" />

import { defineConfig, devices } from '@playwright/test'

const backendUrl = process.env.VITE_API_BASE_URL ?? 'http://127.0.0.1:8000'
const backend = new URL(backendUrl)
const frontendUrl = 'http://127.0.0.1:5173'
const databaseUrl = process.env.DATABASE_URL

if (!databaseUrl) {
  throw new Error('DATABASE_URL is required for the full-stack Playwright smoke test.')
}

export default defineConfig({
  testDir: './e2e',
  testMatch: 'fullstack.spec.ts',
  use: {
    baseURL: frontendUrl,
    trace: 'on-first-retry',
  },
  webServer: [
    {
      command: `cd .. && DATABASE_URL=${databaseUrl} .venv/bin/uvicorn ticketmajor.main:app --host ${backend.hostname} --port ${backend.port}`,
      url: `${backendUrl}/health`,
      reuseExistingServer: false,
      timeout: 30_000,
    },
    {
      command: `VITE_API_BASE_URL=${backendUrl} npm run dev -- --host 127.0.0.1 --port 5173 --strictPort`,
      url: frontendUrl,
      reuseExistingServer: false,
      timeout: 30_000,
    },
  ],
  projects: [
    {
      name: 'chromium',
      use: {
        ...devices['Desktop Chrome'],
      },
    },
  ],
})
