import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import App from './App'
import {
  ApiError,
  type CheckoutResponse,
  type CreateEventInput,
  type EventSnapshot,
  type Reservation,
  type TicketMajorApi,
} from './api/ticketMajorApi'

const baseEvent: EventSnapshot = {
  id: 'ticketmajor-live',
  capacity: 20,
  base_price_cents: 10000,
  sold_count: 10,
  active_hold_count: 2,
  availability: 8,
  live_price_cents: 12500,
}
const ACTIVE_HOLD_STORAGE_KEY = 'ticketmajor-active-hold'

beforeEach(() => {
  vi.stubGlobal('EventSource', undefined)
})

afterEach(() => {
  cleanup()
  window.sessionStorage.clear()
  vi.clearAllTimers()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('TicketMajor frontend flow', () => {
  test('does not seed demo events by default', async () => {
    const api = createTestApi()

    render(<App api={api} />)
    await flushReact()

    expect(api.createEvent).not.toHaveBeenCalled()
  })

  test('lists events and can create a configured mock event', async () => {
    const api = createTestApi()

    render(<App api={api} seedDemoEvents={false} />)
    await flushReact()

    expect(screen.getByRole('heading', { name: 'Events' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'TicketMajor Live' })).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Event name'), {
      target: { value: 'Jazz Night' },
    })
    fireEvent.change(screen.getByLabelText('Tickets'), {
      target: { value: '42' },
    })
    fireEvent.change(screen.getByLabelText('Price'), {
      target: { value: '75.50' },
    })
    fireEvent.click(screen.getByRole('button', { name: /create event/i }))
    await flushReact()

    expect(api.createEvent).toHaveBeenCalledWith({
      id: 'jazz-night',
      capacity: 42,
      base_price_cents: 7550,
    })
    expect(screen.getByRole('heading', { name: 'Jazz Night' })).toBeInTheDocument()
    expect(screen.getByText('42')).toBeInTheDocument()
    expect(screen.getByText('$75.50')).toBeInTheDocument()
    expect(api.getEvent).toHaveBeenCalledWith('jazz-night')
  })

  test('polls event data when EventSource is unavailable', async () => {
    // This exercises the polling fallback path when EventSource is unavailable.
    vi.useFakeTimers()
    const api = createTestApi({
      eventSnapshots: [
        baseEvent,
        { ...baseEvent, availability: 7, live_price_cents: 13000 },
      ],
    })

    render(<App api={api} seedDemoEvents={false} />)
    await selectFirstEvent()

    expect(screen.getByText('$125.00')).toBeInTheDocument()
    expect(screen.getByText('8')).toBeInTheDocument()

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000)
    })

    expect(screen.getByText('$130.00')).toBeInTheDocument()
    expect(screen.getByText('7')).toBeInTheDocument()
  })

  test('applies valid EventSource snapshot updates to the selected event', async () => {
    const eventSources = mockEventSourceInstances()
    const api = createTestApi()

    render(<App api={api} seedDemoEvents={false} />)
    await selectFirstEvent()

    expect(screen.getByText('$125.00')).toBeInTheDocument()
    expect(screen.getByText('8')).toBeInTheDocument()

    act(() => {
      eventSnapshotSource(eventSources).emitSnapshot({
        ...baseEvent,
        availability: 6,
        live_price_cents: 13500,
      })
    })

    expect(screen.getByText('Live')).toBeInTheDocument()
    expect(screen.getByText('$135.00')).toBeInTheDocument()
    expect(screen.getByText('6')).toBeInTheDocument()
  })

  test('falls back to polling when EventSource reports an error', async () => {
    vi.useFakeTimers()
    const eventSources = mockEventSourceInstances()
    const api = createTestApi({
      eventSnapshots: [
        baseEvent,
        { ...baseEvent, availability: 7, live_price_cents: 13000 },
      ],
    })

    render(<App api={api} seedDemoEvents={false} />)
    await selectFirstEvent()

    act(() => {
      eventSnapshotSource(eventSources).fail()
    })
    await flushReact()

    expect(screen.getByText('Live')).toBeInTheDocument()
    expect(screen.getByText('$130.00')).toBeInTheDocument()
    expect(screen.getByText('7')).toBeInTheDocument()
  })

  test('applies catalog EventSource updates to the event list', async () => {
    const eventSources = mockEventSourceInstances()
    const api = createTestApi()

    render(<App api={api} seedDemoEvents={false} />)
    await flushReact()

    act(() => {
      eventCatalogSource(eventSources).emitCatalog([
        baseEvent,
        {
          id: 'new-stage',
          capacity: 25,
          base_price_cents: 5000,
          sold_count: 0,
          active_hold_count: 0,
          availability: 25,
          live_price_cents: 5000,
        },
      ])
    })

    expect(screen.getByRole('button', { name: 'New Stage' })).toBeInTheDocument()
  })

  test('reserves a ticket with locked price and countdown', async () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-06-12T12:00:00Z'))
    const api = createTestApi({ reservationExpiresInMs: 120000 })

    render(<App api={api} seedDemoEvents={false} />)
    await selectFirstEvent()
    fireEvent.click(screen.getByRole('button', { name: /reserve ticket/i }))
    await flushReact()

    expect(screen.getByText('Locked price')).toBeInTheDocument()
    expect(screen.getByText('$125.00')).toBeInTheDocument()
    expect(screen.getByText('2:00')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /checkout/i })).toBeInTheDocument()
  })

  test('keeps one active hold visible when browsing other events', async () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-06-12T12:00:00Z'))
    const api = createTestApi({ reservationExpiresInMs: 120000 })

    render(<App api={api} seedDemoEvents={false} />)
    await flushReact()

    fireEvent.change(screen.getByLabelText('Event name'), {
      target: { value: 'Jazz Night' },
    })
    fireEvent.click(screen.getByRole('button', { name: /create event/i }))
    await flushReact()
    fireEvent.click(screen.getByRole('button', { name: /reserve ticket/i }))
    await flushReact()

    fireEvent.click(screen.getByRole('button', { name: /change event/i }))
    expect(screen.getByRole('heading', { name: 'Jazz Night' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /checkout/i })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'TicketMajor Live' }))
    await flushReact()

    expect(screen.getByText(/finish or let your current hold expire/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /reserve ticket/i })).toBeDisabled()
    expect(screen.getByRole('button', { name: /checkout/i })).toBeInTheDocument()
  })

  test('restores an active hold from session storage after refresh', async () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-06-12T12:00:00Z'))
    window.sessionStorage.setItem(
      ACTIVE_HOLD_STORAGE_KEY,
      JSON.stringify(
        reservationFor(
          'ticketmajor-live',
          baseEvent.live_price_cents,
          120000,
        ),
      ),
    )
    const api = createTestApi()

    render(<App api={api} seedDemoEvents={false} />)
    await flushReact()

    expect(screen.getByRole('heading', { name: 'TicketMajor Live' })).toBeInTheDocument()
    expect(screen.getByText('Locked price')).toBeInTheDocument()
    expect(screen.getByText('$125.00')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /checkout/i })).toBeInTheDocument()
  })

  test('shows expiry state and returns to event view', async () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-06-12T12:00:00Z'))
    const api = createTestApi({ reservationExpiresInMs: 1000 })

    render(<App api={api} seedDemoEvents={false} />)
    await reserveTicketForFirstEvent()

    expect(screen.getByText('0:01')).toBeInTheDocument()

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000)
    })

    expect(screen.getByRole('heading', { name: 'Reservation expired' })).toBeInTheDocument()
    expect(screen.getByText(/refreshed the event availability/i)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /back to event/i }))

    expect(screen.getByRole('button', { name: /reserve ticket/i })).toBeInTheDocument()
  })

  test('shows Sold Out when reserve returns a conflict', async () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-06-12T12:00:00Z'))
    const api = createTestApi({ reserveSoldOut: true })

    render(<App api={api} seedDemoEvents={false} />)
    await selectFirstEvent()
    fireEvent.click(screen.getByRole('button', { name: /reserve ticket/i }))
    await flushReact()

    expect(screen.getByRole('heading', { name: 'Sold Out' })).toBeInTheDocument()
  })

  test('checks out a reservation at the locked price', async () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-06-12T12:00:00Z'))
    const api = createTestApi({ reservationExpiresInMs: 120000 })

    render(<App api={api} seedDemoEvents={false} />)
    await reserveTicketForFirstEvent()
    fireEvent.click(screen.getByRole('button', { name: /checkout/i }))
    await flushReact()

    expect(screen.getByRole('heading', { name: 'Purchase confirmed' })).toBeInTheDocument()
    expect(screen.getByText('$125.00')).toBeInTheDocument()
  })

  test('shows expired state when checkout returns an expired-hold conflict', async () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-06-12T12:00:00Z'))
    const api = createTestApi({
      checkoutExpired: true,
      reservationExpiresInMs: 120000,
    })

    render(<App api={api} seedDemoEvents={false} />)
    await reserveTicketForFirstEvent()
    fireEvent.click(screen.getByRole('button', { name: /checkout/i }))
    await flushReact()

    expect(screen.getByRole('heading', { name: 'Reservation expired' })).toBeInTheDocument()
    expect(screen.getByText('reservation hold has expired')).toBeInTheDocument()
    expect(window.sessionStorage.getItem(ACTIVE_HOLD_STORAGE_KEY)).toBeNull()
  })

  test('opens an existing event when create returns duplicate', async () => {
    const api = createTestApi({ duplicateCreate: true })

    render(<App api={api} seedDemoEvents={false} />)
    await flushReact()

    fireEvent.change(screen.getByLabelText('Event name'), {
      target: { value: 'TicketMajor Live' },
    })
    fireEvent.click(screen.getByRole('button', { name: /create event/i }))
    await flushReact()

    expect(screen.getByRole('heading', { name: 'TicketMajor Live' })).toBeInTheDocument()
    expect(screen.getByText(/already exists/i)).toBeInTheDocument()
  })
})

async function flushReact(): Promise<void> {
  await act(async () => {
    await Promise.resolve()
    await Promise.resolve()
  })
}

async function selectFirstEvent(): Promise<void> {
  await flushReact()
  fireEvent.click(screen.getByRole('button', { name: 'TicketMajor Live' }))
  await flushReact()
}

async function reserveTicketForFirstEvent(): Promise<void> {
  await selectFirstEvent()
  fireEvent.click(screen.getByRole('button', { name: /reserve ticket/i }))
  await flushReact()
}

function createTestApi({
  eventSnapshots = [baseEvent],
  reservationExpiresInMs = 120000,
  reserveSoldOut = false,
  checkoutExpired = false,
  duplicateCreate = false,
}: {
  eventSnapshots?: EventSnapshot[]
  reservationExpiresInMs?: number
  reserveSoldOut?: boolean
  checkoutExpired?: boolean
  duplicateCreate?: boolean
} = {}): TicketMajorApi {
  let eventCallCount = 0
  const createdEvents = new Map<string, EventSnapshot>()

  return {
    health: vi.fn(async () => ({ status: 'ok' })),
    listEvents: vi.fn(async () =>
      Array.from(new Map([baseEvent, ...createdEvents.values()].map((event) => [event.id, event])).values()),
    ),
    createEvent: vi.fn(async (input: CreateEventInput) => {
      if (duplicateCreate) {
        throw new ApiError(409, 'event_id already exists')
      }

      const snapshot: EventSnapshot = {
        id: input.id,
        capacity: input.capacity,
        base_price_cents: input.base_price_cents,
        sold_count: 0,
        active_hold_count: 0,
        availability: input.capacity,
        live_price_cents: input.base_price_cents,
      }
      createdEvents.set(input.id, snapshot)
      return snapshot
    }),
    getEvent: vi.fn(async (eventId: string) => {
      const createdEvent = createdEvents.get(eventId)
      if (createdEvent) {
        return createdEvent
      }

      // Later GETs return later snapshots to simulate live availability updates.
      const snapshot = eventSnapshots[Math.min(eventCallCount, eventSnapshots.length - 1)]
      eventCallCount += 1
      return { ...snapshot, id: eventId }
    }),
    reserveTicket: vi.fn(async (eventId: string) => {
      if (reserveSoldOut) {
        throw new ApiError(409, 'no ticket is currently available to reserve')
      }

      return reservationFor(eventId, eventSnapshots[0].live_price_cents, reservationExpiresInMs)
    }),
    checkoutReservation: vi.fn(async (reservationId: string) => {
      if (checkoutExpired) {
        throw new ApiError(409, 'reservation hold has expired')
      }

      const reservation = reservationFor(
        'ticketmajor-live',
        eventSnapshots[0].live_price_cents,
        reservationExpiresInMs,
        'purchased',
      )
      return {
        reservation: { ...reservation, id: reservationId },
        charged_price_cents: eventSnapshots[0].live_price_cents,
        was_newly_purchased: true,
      } satisfies CheckoutResponse
    }),
  }
}

type SnapshotListener = (message: MessageEvent<string>) => void

class MockEventSource {
  readonly url: string
  onerror: ((event: Event) => void) | null = null
  private snapshotListeners: SnapshotListener[] = []
  private catalogListeners: SnapshotListener[] = []

  constructor(url: string) {
    this.url = url
  }

  addEventListener(eventName: 'snapshot' | 'catalog', listener: SnapshotListener): void {
    if (eventName === 'snapshot') {
      this.snapshotListeners.push(listener)
    } else {
      this.catalogListeners.push(listener)
    }
  }

  close(): void {
    this.snapshotListeners = []
    this.catalogListeners = []
  }

  fail(): void {
    this.onerror?.(new Event('error'))
  }

  emitSnapshot(snapshot: EventSnapshot): void {
    for (const listener of this.snapshotListeners) {
      listener(new MessageEvent('snapshot', { data: JSON.stringify(snapshot) }))
    }
  }

  emitCatalog(catalog: EventSnapshot[]): void {
    for (const listener of this.catalogListeners) {
      listener(new MessageEvent('catalog', { data: JSON.stringify(catalog) }))
    }
  }
}

function mockEventSourceInstances(): MockEventSource[] {
  const eventSources: MockEventSource[] = []
  vi.stubGlobal(
    'EventSource',
    class extends MockEventSource {
      constructor(url: string) {
        super(url)
        eventSources.push(this)
      }
    },
  )
  return eventSources
}

function eventSnapshotSource(eventSources: MockEventSource[]): MockEventSource {
  const eventSource = eventSources.find((source) => source.url.endsWith('/events/ticketmajor-live/stream'))
  if (!eventSource) {
    throw new Error('Missing event snapshot source')
  }
  return eventSource
}

function eventCatalogSource(eventSources: MockEventSource[]): MockEventSource {
  const eventSource = eventSources.find((source) => source.url.endsWith('/events/stream'))
  if (!eventSource) {
    throw new Error('Missing event catalog source')
  }
  return eventSource
}

function reservationFor(
  eventId: string,
  lockedPriceCents: number,
  expiresInMs: number,
  status: Reservation['status'] = 'held',
): Reservation {
  return {
    id: 'reservation-1',
    event_id: eventId,
    status,
    locked_price_cents: lockedPriceCents,
    created_at: new Date().toISOString(),
    expires_at: new Date(Date.now() + expiresInMs).toISOString(),
  }
}
