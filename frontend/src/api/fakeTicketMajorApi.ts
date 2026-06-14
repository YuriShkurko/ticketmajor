import {
  ApiError,
  type CheckoutResponse,
  type CreateEventInput,
  type EventSnapshot,
  type Reservation,
  type TicketMajorApi,
} from './ticketMajorApi'

const EVENT_ID = 'ticketmajor-live'
const HOLD_DURATION_MS = 5 * 60 * 1000

type FakeEvent = {
  id: string
  capacity: number
  soldCount: number
  activeHoldCount: number
  basePriceCents: number
  livePriceCents: number
}

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms))
}

export function createFakeTicketMajorApi(): TicketMajorApi {
  let nextReservationNumber = 1
  const events = new Map<string, FakeEvent>([
    [
      EVENT_ID,
      {
        id: EVENT_ID,
        capacity: 20,
        soldCount: 10,
        activeHoldCount: 0,
        basePriceCents: 10_000,
        livePriceCents: 12500,
      },
    ],
    [
      'summer-festival',
      {
        id: 'summer-festival',
        capacity: 50,
        soldCount: 16,
        activeHoldCount: 0,
        basePriceCents: 8_500,
        livePriceCents: 8500,
      },
    ],
  ])
  const reservations = new Map<string, Reservation>()

  return {
    async health() {
      await delay(20)
      return { status: 'ok' }
    },

    async listEvents(): Promise<EventSnapshot[]> {
      await delay(80)
      return Array.from(events.values()).map((event) => buildSnapshot(event, reservations))
    },

    async createEvent(input: CreateEventInput): Promise<EventSnapshot> {
      await delay(120)

      if (events.has(input.id)) {
        throw new ApiError(409, 'event_id already exists')
      }

      const event: FakeEvent = {
        id: input.id,
        capacity: input.capacity,
        soldCount: 0,
        activeHoldCount: 0,
        basePriceCents: input.base_price_cents,
        livePriceCents: input.base_price_cents,
      }
      events.set(event.id, event)

      return buildSnapshot(event, reservations)
    },

    async getEvent(eventId: string): Promise<EventSnapshot> {
      await delay(80)
      const event = getEvent(events, eventId)
      return buildSnapshot(event, reservations)
    },

    async reserveTicket(eventId: string): Promise<Reservation> {
      const event = getEvent(events, eventId)
      await delay(180)

      if (availableTickets(event, reservations) <= 0) {
        throw new ApiError(409, 'no ticket is currently available to reserve')
      }

      const reservation: Reservation = {
        id: `reservation-${nextReservationNumber}`,
        event_id: eventId,
        status: 'held',
        locked_price_cents: event.livePriceCents,
        created_at: new Date().toISOString(),
        expires_at: new Date(Date.now() + HOLD_DURATION_MS).toISOString(),
      }
      nextReservationNumber += 1
      reservations.set(reservation.id, reservation)
      event.activeHoldCount += 1
      return reservation
    },

    async checkoutReservation(reservationId: string): Promise<CheckoutResponse> {
      await delay(180)

      const reservation = reservations.get(reservationId)
      if (!reservation) {
        throw new ApiError(404, `${reservationId} not found`)
      }
      if (Date.parse(reservation.expires_at) <= Date.now()) {
        throw new ApiError(409, 'reservation hold has expired')
      }

      const event = getEvent(events, reservation.event_id)
      event.soldCount += 1
      event.activeHoldCount = Math.max(0, event.activeHoldCount - 1)
      reservations.delete(reservationId)

      const purchasedReservation: Reservation = {
        ...reservation,
        status: 'purchased',
      }

      return {
        reservation: purchasedReservation,
        charged_price_cents: reservation.locked_price_cents,
        was_newly_purchased: true,
      }
    },
  }
}

function buildSnapshot(
  event: FakeEvent,
  reservations: Map<string, Reservation>,
): EventSnapshot {
  return {
    id: event.id,
    capacity: event.capacity,
    base_price_cents: event.basePriceCents,
    sold_count: event.soldCount,
    active_hold_count: activeHoldCount(event.id, reservations),
    availability: availableTickets(event, reservations),
    live_price_cents: event.livePriceCents,
  }
}

function availableTickets(
  event: FakeEvent,
  reservations: Map<string, Reservation>,
): number {
  return Math.max(0, event.capacity - event.soldCount - activeHoldCount(event.id, reservations))
}

function activeHoldCount(eventId: string, reservations: Map<string, Reservation>): number {
  const now = Date.now()
  return Array.from(reservations.values()).filter(
    (reservation) =>
      reservation.event_id === eventId &&
      reservation.status === 'held' &&
      Date.parse(reservation.expires_at) > now,
  ).length
}

function getEvent(events: Map<string, FakeEvent>, eventId: string): FakeEvent {
  const event = events.get(eventId)
  if (!event) {
    throw new Error(`Unknown event: ${eventId}`)
  }
  return event
}

export { EVENT_ID }
