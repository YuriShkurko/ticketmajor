import {
  ApiError,
  type CheckoutResponse,
  type CreateEventInput,
  type EventSnapshot,
  type HealthResponse,
  type Reservation,
  type TicketMajorApi,
} from './ticketMajorApi'

type BrowserTicketMajorApiOptions = {
  baseUrl: string
}

export function createBrowserTicketMajorApi({
  baseUrl,
}: BrowserTicketMajorApiOptions): TicketMajorApi {
  const apiBaseUrl = baseUrl.replace(/\/+$/, '')

  return {
    async health(): Promise<HealthResponse> {
      return requestJson<HealthResponse>(`${apiBaseUrl}/health`)
    },

    async listEvents(): Promise<EventSnapshot[]> {
      return requestJson<EventSnapshot[]>(`${apiBaseUrl}/events`)
    },

    async createEvent(input: CreateEventInput): Promise<EventSnapshot> {
      return postJson<EventSnapshot>(`${apiBaseUrl}/events`, input)
    },

    async getEvent(eventId: string): Promise<EventSnapshot> {
      return requestJson<EventSnapshot>(`${apiBaseUrl}/events/${encodeURIComponent(eventId)}`)
    },

    async reserveTicket(eventId: string): Promise<Reservation> {
      return postJson<Reservation>(
        `${apiBaseUrl}/events/${encodeURIComponent(eventId)}/reserve`,
      )
    },

    async checkoutReservation(reservationId: string): Promise<CheckoutResponse> {
      return postJson<CheckoutResponse>(
        `${apiBaseUrl}/reservations/${encodeURIComponent(reservationId)}/checkout`,
      )
    },
  }
}

export function eventSnapshotStreamUrl(baseUrl: string, eventId: string): string {
  // Client code listens for named SSE events: `event: snapshot`.
  const apiBaseUrl = baseUrl.replace(/\/+$/, '')
  return `${apiBaseUrl}/events/${encodeURIComponent(eventId)}/stream`
}

export function eventCatalogStreamUrl(baseUrl: string): string {
  // Client code listens for named SSE events: `event: catalog`.
  const apiBaseUrl = baseUrl.replace(/\/+$/, '')
  return `${apiBaseUrl}/events/stream`
}

async function postJson<TResponse>(url: string, body?: unknown): Promise<TResponse> {
  return requestJson<TResponse>(url, {
    method: 'POST',
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  })
}

async function requestJson<TResponse>(url: string, init?: RequestInit): Promise<TResponse> {
  let response: Response

  try {
    response = await fetch(url, init)
  } catch (error) {
    // status 0 means fetch failed before HTTP response handling (network/CORS).
    throw new ApiError(
      0,
      'Cannot reach backend. Is the API server running?',
      error,
    )
  }

  if (!response.ok) {
    const errorBody = await readErrorBody(response)
    throw new ApiError(
      response.status,
      detailMessage(errorBody) ?? `Request failed with status ${response.status}`,
      errorBody,
    )
  }

  return response.json() as Promise<TResponse>
}

async function readErrorBody(response: Response): Promise<unknown> {
  const text = await response.text()
  if (!text) {
    return undefined
  }

  try {
    return JSON.parse(text) as unknown
  } catch {
    return text
  }
}

function detailMessage(errorBody: unknown): string | undefined {
  if (typeof errorBody === 'string') {
    return errorBody
  }

  if (
    errorBody &&
    typeof errorBody === 'object' &&
    'detail' in errorBody
  ) {
    const detail = errorBody.detail
    if (typeof detail === 'string') {
      return detail
    }
    return 'Request validation failed.'
  }

  return undefined
}
