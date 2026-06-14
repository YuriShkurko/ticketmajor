export type EventSummary = {
  id: string
  name: string
}

export type EventSnapshot = {
  id: string
  capacity: number
  base_price_cents: number
  sold_count: number
  active_hold_count: number
  availability: number
  live_price_cents: number
}

export type CreateEventInput = {
  id: string
  capacity: number
  base_price_cents: number
}

export type Reservation = {
  id: string
  event_id: string
  status: 'held' | 'purchased'
  locked_price_cents: number
  created_at: string
  expires_at: string
}

export type CheckoutResponse = {
  reservation: Reservation
  charged_price_cents: number
  was_newly_purchased: boolean
}

export type HealthResponse = {
  status: string
}

export interface TicketMajorApi {
  health(): Promise<HealthResponse>
  listEvents(): Promise<EventSnapshot[]>
  createEvent(input: CreateEventInput): Promise<EventSnapshot>
  getEvent(eventId: string): Promise<EventSnapshot>
  reserveTicket(eventId: string): Promise<Reservation>
  checkoutReservation(reservationId: string): Promise<CheckoutResponse>
}

export class ApiError extends Error {
  readonly status: number
  readonly details?: unknown

  constructor(status: number, message: string, details?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.details = details
  }
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError
}

export function isApiStatus(error: unknown, status: number): boolean {
  return isApiError(error) && error.status === status
}
