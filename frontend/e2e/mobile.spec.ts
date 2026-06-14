import { expect, test, type Page } from '@playwright/test'

test('mocked ticket flow is usable at 375px width', async ({ page }) => {
  await mockTicketMajorApi(page)
  await page.goto('/')

  await expect(page.getByRole('heading', { name: 'Events', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Create event' })).toBeVisible()
  await page.getByLabel('Event name').fill('TicketMajor Live')
  await page.getByRole('button', { name: 'Create event' }).click()

  await expect(page.getByRole('heading', { name: 'TicketMajor Live' })).toBeVisible()
  await expect(page.getByText('Live price')).toBeVisible()
  await expect(page.getByRole('button', { name: /reserve ticket/i })).toBeVisible()

  const hasHorizontalScroll = await page.evaluate(
    () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
  )
  expect(hasHorizontalScroll).toBe(false)

  await page.getByRole('button', { name: /reserve ticket/i }).click()

  await expect(page.getByText('Locked price')).toBeVisible()
  await expect(page.getByText('Time left')).toBeVisible()
  await expect(page.getByRole('button', { name: /checkout/i })).toBeVisible()

  // This layout smoke uses bounding boxes because accessible locators cannot detect visual overlap.
  const reservationMetricsOverlap = await page.locator('.reservation-panel .metric').evaluateAll((metrics) => {
    const [first, second] = metrics.map((metric) => metric.getBoundingClientRect())
    return first.bottom > second.top
  })

  expect(reservationMetricsOverlap).toBe(false)
})

type EventSnapshot = {
  id: string
  capacity: number
  base_price_cents: number
  sold_count: number
  active_hold_count: number
  availability: number
  live_price_cents: number
}

type CreateEventRequest = {
  id: string
  capacity: number
  base_price_cents: number
}

async function mockTicketMajorApi(page: Page): Promise<void> {
  await page.addInitScript(() => {
    // Keep this layout smoke test on the polling path; no live SSE server needed.
    Object.defineProperty(window, 'EventSource', { value: undefined })
  })

  const events = new Map<string, EventSnapshot>()

  await page.route('**/*', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const method = request.method()

    if (url.pathname === '/health') {
      await route.fulfill({ json: { status: 'ok' } })
      return
    }

    if (url.pathname === '/events' && method === 'GET') {
      await route.fulfill({ json: Array.from(events.values()) })
      return
    }

    if (url.pathname === '/events' && method === 'POST') {
      const input = request.postDataJSON() as CreateEventRequest
      const snapshot: EventSnapshot = {
        id: input.id,
        capacity: input.capacity,
        base_price_cents: input.base_price_cents,
        sold_count: 0,
        active_hold_count: 0,
        availability: input.capacity,
        live_price_cents: input.base_price_cents,
      }
      events.set(input.id, snapshot)
      await route.fulfill({ status: 201, json: snapshot })
      return
    }

    if (url.pathname === '/events/ticketmajor-live' && method === 'GET') {
      await route.fulfill({ json: eventSnapshot(events, 'ticketmajor-live') })
      return
    }

    if (url.pathname === '/events/ticketmajor-live/reserve' && method === 'POST') {
      const snapshot = eventSnapshot(events, 'ticketmajor-live')
      const nextSnapshot = {
        ...snapshot,
        active_hold_count: snapshot.active_hold_count + 1,
        availability: snapshot.availability - 1,
      }
      events.set(snapshot.id, nextSnapshot)

      await route.fulfill({
        status: 201,
        json: {
          id: 'reservation-1',
          event_id: snapshot.id,
          status: 'held',
          locked_price_cents: snapshot.live_price_cents,
          created_at: new Date().toISOString(),
          expires_at: new Date(Date.now() + 5 * 60 * 1000).toISOString(),
        },
      })
      return
    }

    // Let Vite assets and unrelated browser requests pass through.
    await route.continue()
  })
}

function eventSnapshot(events: Map<string, EventSnapshot>, eventId: string): EventSnapshot {
  const snapshot = events.get(eventId)
  if (!snapshot) {
    throw new Error(`Missing mocked event ${eventId}`)
  }
  return snapshot
}
