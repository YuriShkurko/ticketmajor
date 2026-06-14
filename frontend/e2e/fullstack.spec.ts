/// <reference types="node" />

import { expect, test } from '@playwright/test'
import { execFileSync } from 'node:child_process'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const currentDir = dirname(fileURLToPath(import.meta.url))
const repoRoot = resolve(currentDir, '../..')
const cleanupScript = join(repoRoot, 'tests/e2e/db_cleanup.py')
const pythonExecutable = join(repoRoot, '.venv/bin/python')
const fullstackSmokeEventPrefix = 'fullstack-smoke-'

test.beforeEach(() => {
  cleanupFullstackSmokeEvents()
})

test.afterEach(async ({ page }) => {
  await page.close()
  cleanupFullstackSmokeEvents()
})

test('real frontend can purchase a ticket through FastAPI and PostgreSQL', async ({ page }) => {
  const eventName = makeUniqueEventName()

  await page.goto('/')

  await expect(page.getByRole('heading', { name: 'Events', exact: true })).toBeVisible()
  await expect(page.getByText('Live')).toBeVisible()

  await page.getByLabel('Event name').fill(eventName)
  await page.getByLabel('Tickets').fill('1')
  await page.getByLabel('Price').fill('100.00')
  await page.getByRole('button', { name: 'Create event' }).click()

  await expect(page.getByRole('heading', { name: eventName })).toBeVisible()
  await expect(page.getByText('Tickets available')).toBeVisible()
  await expect(page.getByText('Live price')).toBeVisible()
  await expect(page.getByText('$100.00')).toBeVisible()

  await page.getByRole('button', { name: /reserve ticket/i }).click()

  await expect(page.getByText('Locked price')).toBeVisible()
  await expect(page.getByText('Time left')).toBeVisible()
  await expect(page.getByRole('button', { name: /checkout/i })).toBeVisible()

  await page.getByRole('button', { name: /checkout/i }).click()

  await expect(page.getByRole('heading', { name: 'Purchase confirmed' })).toBeVisible()
  await expect(page.getByText('Charged price:')).toBeVisible()
  await expect(page.getByText('$100.00')).toBeVisible()
})

function makeUniqueEventName(): string {
  const uniqueSuffix = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
  return `Fullstack Smoke ${uniqueSuffix}`
}

function cleanupFullstackSmokeEvents(): void {
  const databaseUrl = process.env.DATABASE_URL
  if (!databaseUrl) {
    throw new Error('DATABASE_URL is required to clean full-stack smoke test data.')
  }

  execFileSync(
    pythonExecutable,
    [cleanupScript, '--event-prefix', fullstackSmokeEventPrefix],
    {
      cwd: repoRoot,
      env: { ...process.env, DATABASE_URL: databaseUrl },
      stdio: 'inherit',
    },
  )
}
