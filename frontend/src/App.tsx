import './App.css'
import type { FormEvent } from 'react'
import { useCallback, useEffect, useState } from 'react'
import {
  createBrowserTicketMajorApi,
  eventCatalogStreamUrl,
  eventSnapshotStreamUrl,
} from './api/browserTicketMajorApi'
import { API_BASE_URL } from './api/config'
import {
  isApiError,
  isApiStatus,
  type CheckoutResponse,
  type EventSummary,
  type EventSnapshot,
  type Reservation,
  type TicketMajorApi,
} from './api/ticketMajorApi'

const defaultApi = createBrowserTicketMajorApi({ baseUrl: API_BASE_URL })
const POLL_INTERVAL_MS = 2000
// Keep local labels as a fallback; the backend catalog is the event source of truth.
const KNOWN_EVENTS_STORAGE_KEY = 'ticketmajor-known-events'
const ACTIVE_HOLD_STORAGE_KEY = 'ticketmajor-active-hold'

const DEMO_EVENTS = [
  {
    id: 'ticketmajor-live',
    name: 'TicketMajor Live',
    capacity: 20,
    base_price_cents: 10_000,
  },
  {
    id: 'summer-festival',
    name: 'Summer Festival',
    capacity: 50,
    base_price_cents: 8_500,
  },
] satisfies Array<EventSummary & { capacity: number; base_price_cents: number }>

type AppStatus = 'event' | 'reservation' | 'sold-out' | 'expired' | 'purchased'
type BackendStatus = 'checking' | 'online' | 'offline'
type LiveUpdateStatus = 'idle' | 'connecting' | 'connected' | 'polling'

type AppProps = {
  api?: TicketMajorApi
  seedDemoEvents?: boolean
}

function App({ api = defaultApi, seedDemoEvents = false }: AppProps) {
  const [restoredReservation] = useState<Reservation | null>(() => loadActiveReservation())
  const [events, setEvents] = useState<EventSummary[]>(() => loadKnownEvents())
  const [selectedEventId, setSelectedEventId] = useState<string | null>(null)
  const [status, setStatus] = useState<AppStatus>('event')
  const [event, setEvent] = useState<EventSnapshot | null>(null)
  const [reservation, setReservation] = useState<Reservation | null>(restoredReservation)
  const [checkoutResult, setCheckoutResult] = useState<CheckoutResponse | null>(null)
  const [backendStatus, setBackendStatus] = useState<BackendStatus>('checking')
  const [liveUpdateStatus, setLiveUpdateStatus] = useState<LiveUpdateStatus>('idle')
  const [isLoadingEvents, setIsLoadingEvents] = useState(true)
  const [isLoadingEvent, setIsLoadingEvent] = useState(false)
  const [isCreatingEvent, setIsCreatingEvent] = useState(false)
  const [isReserving, setIsReserving] = useState(false)
  const [isCheckingOut, setIsCheckingOut] = useState(false)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [confirmedPriceCents, setConfirmedPriceCents] = useState<number | null>(null)
  const [secondsRemaining, setSecondsRemaining] = useState(() =>
    restoredReservation ? calculateRemainingSeconds(restoredReservation.expires_at) : 0,
  )
  const [newEventName, setNewEventName] = useState('')
  const [newEventTicketCount, setNewEventTicketCount] = useState('30')
  const [newEventPrice, setNewEventPrice] = useState('100')

  const applyEventCatalog = useCallback(
    (catalog: readonly EventSnapshot[], labelOverrides: readonly EventSummary[] = []): void => {
      setEvents((currentEvents) => {
        const labeledEvents = mergeKnownEvents(currentEvents, labelOverrides)
        const nextEvents = eventSummariesFromCatalog(catalog, labeledEvents)
        saveKnownEvents(nextEvents)
        return nextEvents
      })
    },
    [],
  )

  const rememberEvent = useCallback((nextEvent: EventSummary): void => {
    setEvents((currentEvents) => {
      const nextEvents = mergeKnownEvents(currentEvents, [nextEvent])
      saveKnownEvents(nextEvents)
      return nextEvents
    })
  }, [])

  const refreshEventCatalog = useCallback(
    async ({ showLoading = false, clearErrors = false } = {}): Promise<EventSnapshot[] | null> => {
      if (showLoading) {
        setIsLoadingEvents(true)
      }

      try {
        const catalog = await api.listEvents()
        applyEventCatalog(catalog)
        setBackendStatus('online')
        if (clearErrors) {
          setErrorMessage(null)
        }
        return catalog
      } catch (error) {
        if (isApiError(error) && error.status === 0) {
          setBackendStatus('offline')
        }
        setErrorMessage(apiErrorMessage(error, 'Could not load events. Please try again.'))
        return null
      } finally {
        if (showLoading) {
          setIsLoadingEvents(false)
        }
      }
    },
    [api, applyEventCatalog],
  )

  const refreshEventSnapshot = useCallback(
    async (
      eventId: string,
      { showLoading = false, clearErrors = false } = {},
    ): Promise<EventSnapshot | null> => {
      if (showLoading) {
        setIsLoadingEvent(true)
      }

      try {
        const snapshot = await api.getEvent(eventId)
        setEvent(snapshot)
        setBackendStatus('online')
        if (clearErrors) {
          setErrorMessage(null)
        }
        return snapshot
      } catch (error) {
        if (isApiError(error) && error.status === 0) {
          setBackendStatus('offline')
        }
        setEvent(null)
        setErrorMessage(apiErrorMessage(error, 'Could not load event. Please try again.'))
        return null
      } finally {
        setIsLoadingEvent(false)
      }
    },
    [api],
  )

  useEffect(() => {
    let isActive = true

    async function initializeBackend(): Promise<void> {
      setIsLoadingEvents(true)

      try {
        await api.health()

        if (!isActive) {
          return
        }

        setBackendStatus('online')

        if (seedDemoEvents) {
          for (const demoEvent of DEMO_EVENTS) {
            try {
              await api.createEvent({
                id: demoEvent.id,
                capacity: demoEvent.capacity,
                base_price_cents: demoEvent.base_price_cents,
              })
            } catch (error) {
              if (!isApiStatus(error, 409)) {
                throw error
              }
            }
          }
        }

        const catalog = await api.listEvents()

        if (isActive) {
          applyEventCatalog(catalog, seedDemoEvents ? DEMO_EVENTS : [])
          setErrorMessage(null)
        }
      } catch (error) {
        if (!isActive) {
          return
        }
        setBackendStatus('offline')
        setErrorMessage(apiErrorMessage(error, 'Cannot reach backend. Is the API server running?'))
      } finally {
        if (isActive) {
          setIsLoadingEvents(false)
        }
      }
    }

    void initializeBackend()

    return () => {
      isActive = false
    }
  }, [api, applyEventCatalog, seedDemoEvents])

  useEffect(() => {
    if (typeof EventSource === 'undefined') {
      return
    }

    let isActive = true
    let eventSource: EventSource | null = new EventSource(eventCatalogStreamUrl(API_BASE_URL))

    eventSource.addEventListener('catalog', (message) => {
      if (!isActive) {
        return
      }

      try {
        const catalog = parseEventCatalog((message as MessageEvent).data)
        applyEventCatalog(catalog)
        setBackendStatus('online')
        setErrorMessage(null)
      } catch {
        eventSource?.close()
        eventSource = null
        void refreshEventCatalog()
      }
    })

    eventSource.onerror = () => {
      if (!isActive) {
        return
      }

      eventSource?.close()
      eventSource = null
      void refreshEventCatalog()
    }

    return () => {
      isActive = false
      eventSource?.close()
    }
  }, [applyEventCatalog, refreshEventCatalog])

  // Prefer SSE for live snapshots; fall back to REST polling when EventSource
  // is unavailable, malformed, or disconnected.
  useEffect(() => {
    if (!selectedEventId) {
      return
    }

    let isActive = true
    let isFetching = false
    let eventSource: EventSource | null = null
    let intervalId: number | null = null

    async function loadEvent(showLoading = false): Promise<void> {
      if (isFetching || !isActive || !selectedEventId) {
        return
      }

      // Avoid overlapping GETs when an interval fires during a slow request.
      isFetching = true
      await refreshEventSnapshot(selectedEventId, {
        showLoading,
      })
      isFetching = false
    }

    function startPollingFallback({ updateStatus = true } = {}): void {
      if (!isActive || intervalId !== null) {
        return
      }

      if (updateStatus) {
        setLiveUpdateStatus('polling')
      }
      intervalId = window.setInterval(() => {
        void loadEvent()
      }, POLL_INTERVAL_MS)
    }

    void loadEvent(true)

    if (typeof EventSource === 'undefined') {
      startPollingFallback({ updateStatus: false })
    } else {
      eventSource = new EventSource(eventSnapshotStreamUrl(API_BASE_URL, selectedEventId))

      // The backend emits named SSE events (`event: snapshot`), not default messages.
      eventSource.addEventListener('snapshot', (message) => {
        if (!isActive) {
          return
        }

        try {
          const snapshot = parseEventSnapshot((message as MessageEvent).data)
          setEvent(snapshot)
          setBackendStatus('online')
          setLiveUpdateStatus('connected')
        } catch {
          eventSource?.close()
          eventSource = null
          startPollingFallback()
        }
      })

      eventSource.onerror = () => {
        if (!isActive) {
          return
        }

        // EventSource error details are limited, so close and stay on polling.
        eventSource?.close()
        eventSource = null
        startPollingFallback()
        void loadEvent()
      }
    }

    return () => {
      isActive = false
      eventSource?.close()
      if (intervalId !== null) {
        window.clearInterval(intervalId)
      }
    }
  }, [refreshEventSnapshot, selectedEventId])

  useEffect(() => {
    if (reservation?.status === 'held' && calculateRemainingSeconds(reservation.expires_at) > 0) {
      saveActiveReservation(reservation)
    } else {
      clearActiveReservation()
    }
  }, [reservation])

  useEffect(() => {
    if (reservation?.status !== 'held') {
      return
    }

    const intervalId = window.setInterval(() => {
      setSecondsRemaining(calculateRemainingSeconds(reservation.expires_at))
    }, 250)

    return () => window.clearInterval(intervalId)
  }, [reservation])

  // Timers are owner-session UX only; checkout validity remains server-side.
  useEffect(() => {
    if (reservation?.status !== 'held') {
      return
    }

    // Capture this hold so the timeout cannot expire a later reservation.
    const heldReservation = reservation
    const expiresInMs = Date.parse(heldReservation.expires_at) - Date.now()

    function expireHeldReservation(): void {
      const eventId = heldReservation.event_id
      setReservation((currentReservation) =>
        currentReservation?.id === heldReservation.id ? null : currentReservation,
      )
      setSecondsRemaining(0)
      setErrorMessage('Your hold expired. We refreshed the event availability.')
      if (selectedEventId === eventId) {
        setStatus('expired')
      }
      void refreshEventSnapshot(eventId)
      void refreshEventCatalog()
    }

    if (expiresInMs <= 0) {
      expireHeldReservation()
      return
    }

    const timeoutId = window.setTimeout(expireHeldReservation, expiresInMs)
    return () => window.clearTimeout(timeoutId)
  }, [refreshEventCatalog, refreshEventSnapshot, reservation, selectedEventId])

  const soldOut = status === 'sold-out'
  const expired = status === 'expired'
  const selectedEvent = selectedEventId ? events.find((knownEvent) => knownEvent.id === selectedEventId) : null
  const selectedEventName = selectedEvent?.name ?? (selectedEventId ? humanizeEventId(selectedEventId) : 'TicketMajor Live')
  const activeHeldReservation = reservation?.status === 'held' ? reservation : null
  const hasActiveHold = activeHeldReservation !== null && secondsRemaining > 0
  const activeHoldEventName = activeHeldReservation
    ? eventNameForId(activeHeldReservation.event_id, events)
    : ''
  const generatedEventId = slugifyEventId(newEventName)
  const canReserve =
    status === 'event' &&
    event !== null &&
    event.availability > 0 &&
    !hasActiveHold &&
    !isReserving
  const parsedTicketCount = Number(newEventTicketCount)
  const parsedPrice = Number(newEventPrice)
  const canCreateEvent =
    newEventName.trim().length > 0 &&
    generatedEventId.length > 0 &&
    Number.isInteger(parsedTicketCount) &&
    parsedTicketCount > 0 &&
    Number.isFinite(parsedPrice) &&
    parsedPrice > 0 &&
    !isCreatingEvent

  async function createEvent(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()

    if (newEventName.trim().length > 0 && !generatedEventId) {
      setErrorMessage('Event name must include at least one letter or number.')
      return
    }

    if (!canCreateEvent) {
      return
    }

    setIsCreatingEvent(true)
    setErrorMessage(null)

    try {
      const eventName = newEventName.trim()
      const snapshot = await api.createEvent({
        id: generatedEventId,
        capacity: parsedTicketCount,
        base_price_cents: Math.round(parsedPrice * 100),
      })
      rememberEvent({ id: snapshot.id, name: eventName })
      setNewEventName('')
      setNewEventTicketCount('30')
      setNewEventPrice('100')
      openEvent(snapshot.id, snapshot)
      void refreshEventSnapshot(snapshot.id)
      void refreshEventCatalog()
    } catch (error) {
      if (isApiStatus(error, 409)) {
        const eventName = newEventName.trim()
        rememberEvent({ id: generatedEventId, name: eventName })
        openEvent(generatedEventId)
        setErrorMessage(`An event named "${eventName}" already exists. Opening it now.`)
        void refreshEventSnapshot(generatedEventId, { showLoading: true })
        void refreshEventCatalog()
      } else {
        setErrorMessage(apiErrorMessage(error, 'Could not create event. Please try again.'))
      }
    } finally {
      setIsCreatingEvent(false)
    }
  }

  function selectEvent(eventId: string): void {
    setSelectedEventId(eventId)
    setEvent(null)
    setCheckoutResult(null)
    setConfirmedPriceCents(null)
    setIsLoadingEvent(true)
    setStatus(reservation?.status === 'held' && reservation.event_id === eventId ? 'reservation' : 'event')
    setLiveUpdateStatus(initialLiveUpdateStatus())
    setErrorMessage(null)
  }

  function openEvent(eventId: string, snapshot?: EventSnapshot): void {
    setSelectedEventId(eventId)
    setEvent(snapshot ?? null)
    setCheckoutResult(null)
    setConfirmedPriceCents(null)
    setIsLoadingEvent(!snapshot)
    setStatus('event')
    setLiveUpdateStatus(initialLiveUpdateStatus())
    if (snapshot) {
      setBackendStatus('online')
    }
  }

  function returnToEventList(): void {
    setSelectedEventId(null)
    setEvent(null)
    setCheckoutResult(null)
    setConfirmedPriceCents(null)
    setStatus('event')
    setLiveUpdateStatus('idle')
  }

  async function reserveTicket(): Promise<void> {
    if (!selectedEventId) {
      return
    }

    if (hasActiveHold) {
      setErrorMessage('Finish or let your current hold expire before reserving another ticket.')
      return
    }

    setIsReserving(true)
    setErrorMessage(null)

    try {
      const nextReservation = await api.reserveTicket(selectedEventId)
      setReservation(nextReservation)
      setCheckoutResult(null)
      setSecondsRemaining(calculateRemainingSeconds(nextReservation.expires_at))
      setStatus('reservation')
      void refreshEventSnapshot(selectedEventId)
      void refreshEventCatalog()
    } catch (error) {
      if (isApiStatus(error, 409)) {
        setStatus('sold-out')
        void refreshEventSnapshot(selectedEventId)
        void refreshEventCatalog()
      } else if (isApiStatus(error, 404)) {
        setErrorMessage('Event not found. It may not have been created yet.')
      } else {
        setErrorMessage(apiErrorMessage(error, 'Could not reserve a ticket. Please try again.'))
      }
    } finally {
      setIsReserving(false)
    }
  }

  async function checkout(): Promise<void> {
    if (!reservation) {
      return
    }

    setIsCheckingOut(true)
    setErrorMessage(null)

    try {
      const result = await api.checkoutReservation(reservation.id)
      setCheckoutResult(result)
      setConfirmedPriceCents(result.charged_price_cents)
      setReservation(result.reservation)
      setSelectedEventId(result.reservation.event_id)
      setStatus('purchased')
      void refreshEventSnapshot(result.reservation.event_id)
      void refreshEventCatalog()
    } catch (error) {
      if (isApiStatus(error, 409)) {
        setStatus('expired')
        setReservation(null)
        setErrorMessage(apiErrorMessage(error, 'Reservation hold has expired.'))
        void refreshEventSnapshot(reservation.event_id)
        void refreshEventCatalog()
      } else if (isApiStatus(error, 404)) {
        setErrorMessage('Reservation not found. Please reserve again.')
      } else {
        setErrorMessage(apiErrorMessage(error, 'Could not complete checkout. Please try again.'))
      }
    } finally {
      setIsCheckingOut(false)
    }
  }

  function returnToEventView(): void {
    setReservation((currentReservation) =>
      currentReservation?.status === 'purchased' ? null : currentReservation,
    )
    setCheckoutResult(null)
    setIsLoadingEvent(true)
    setStatus('event')
    if (selectedEventId) {
      void refreshEventSnapshot(selectedEventId, { showLoading: true, clearErrors: true })
    }
  }

  function resetDemo(): void {
    setReservation(null)
    setSecondsRemaining(0)
    returnToEventView()
  }

  return (
    <main className={selectedEventId ? 'app-shell app-shell--centered' : 'app-shell'}>
      {!selectedEventId && (
        <div className="page-shell">
          <header className="setup-header" aria-labelledby="events-title">
            <p className="eyebrow">TicketMajor</p>
            <h1 id="events-title">Events</h1>
          </header>

          {errorMessage && <p className="error-text setup-error">{errorMessage}</p>}
          <p className={`backend-status backend-status--${backendStatus}`}>
            {backendStatusLabel(backendStatus)}
          </p>

          {activeHeldReservation && (
            <ActiveHoldCard
              eventName={activeHoldEventName}
              reservation={activeHeldReservation}
              secondsRemaining={secondsRemaining}
              isCheckingOut={isCheckingOut}
              onCheckout={checkout}
              onOpenEvent={() => selectEvent(activeHeldReservation.event_id)}
            />
          )}

          <div className="event-setup-layout">
            <section className="panel" aria-labelledby="existing-events-title">
              <div className="panel-heading">
                <p className="eyebrow">Choose event</p>
                <h2 id="existing-events-title">Existing events</h2>
              </div>

              <div className="event-list">
                {isLoadingEvents && <p className="helper-text">Loading events...</p>}
                {!isLoadingEvents && events.length === 0 && <p className="helper-text">No events yet.</p>}
                {!isLoadingEvents &&
                  events.map((availableEvent) => (
                    <button
                      aria-label={availableEvent.name}
                      className="event-button"
                      key={availableEvent.id}
                      type="button"
                      onClick={() => selectEvent(availableEvent.id)}
                    >
                      <span className="event-button-title">{availableEvent.name}</span>
                    </button>
                  ))}
              </div>
            </section>

            <section className="panel create-event-panel" aria-labelledby="create-event-title">
              <div className="panel-heading">
                <p className="eyebrow">Create event</p>
                <h2 id="create-event-title">New event</h2>
              </div>

              <form className="create-event-form" onSubmit={createEvent}>
                <label>
                  Event name
                  <input
                    value={newEventName}
                    onChange={(event) => setNewEventName(event.target.value)}
                    placeholder="New event"
                  />
                </label>

                <div className="form-row">
                  <label>
                    Tickets
                    <input
                      min="1"
                      inputMode="numeric"
                      type="number"
                      value={newEventTicketCount}
                      onChange={(event) => setNewEventTicketCount(event.target.value)}
                    />
                  </label>

                  <label>
                    Price
                    <input
                      min="0.01"
                      inputMode="decimal"
                      step="0.01"
                      type="number"
                      value={newEventPrice}
                      onChange={(event) => setNewEventPrice(event.target.value)}
                    />
                  </label>
                </div>

                <button className="primary-button" type="submit" disabled={!canCreateEvent}>
                  {isCreatingEvent ? 'Creating event...' : 'Create event'}
                </button>
              </form>
            </section>
          </div>
        </div>
      )}

      {selectedEventId && (
      <section className="ticket-card" aria-labelledby="event-title">
        <button className="link-button" type="button" onClick={returnToEventList}>
          Change event
        </button>
        <p className="eyebrow">TicketMajor</p>
        <h1 id="event-title">{selectedEventName}</h1>
        <p className={`live-status live-status--${liveStatusClass(backendStatus, liveUpdateStatus)}`}>
          {liveStatusLabel(backendStatus, liveUpdateStatus)}
        </p>

        {activeHeldReservation && activeHeldReservation.event_id !== selectedEventId && (
          <ActiveHoldCard
            eventName={activeHoldEventName}
            reservation={activeHeldReservation}
            secondsRemaining={secondsRemaining}
            isCheckingOut={isCheckingOut}
            onCheckout={checkout}
            onOpenEvent={() => selectEvent(activeHeldReservation.event_id)}
          />
        )}

        {status === 'event' && (
          <>
            <div className="metric-grid" aria-live="polite">
              <Metric label="Tickets available" value={isLoadingEvent ? '...' : event?.availability ?? '-'} />
              <Metric label="Live price" value={event ? formatMoney(event.live_price_cents) : '...'} />
            </div>

            {errorMessage && <p className="error-text">{errorMessage}</p>}

            {hasActiveHold && (
              <p className="helper-text">
                Finish or let your current hold expire before reserving another ticket.
              </p>
            )}

            <button className="primary-button" type="button" disabled={!canReserve} onClick={reserveTicket}>
              {isReserving ? 'Reserving...' : event?.availability === 0 ? 'Sold Out' : 'Reserve ticket'}
            </button>
          </>
        )}

        {status === 'reservation' && reservation && (
          <>
            <div className="reservation-panel">
              <Metric label="Locked price" value={formatMoney(reservation.locked_price_cents)} />
              <Metric label="Time left" value={formatDuration(secondsRemaining)} />
            </div>

            <p className="helper-text">
              Hold expires at {formatTime(reservation.expires_at)}. The backend decides whether checkout is still valid.
            </p>

            {errorMessage && <p className="error-text">{errorMessage}</p>}

            <button
              className="primary-button"
              type="button"
              disabled={isCheckingOut || secondsRemaining === 0}
              onClick={checkout}
            >
              {isCheckingOut ? 'Checking out...' : 'Checkout'}
            </button>
          </>
        )}

        {soldOut && (
          <section className="state-panel" aria-live="assertive">
            <h2>Sold Out</h2>
            <p>This event is currently out of stock.</p>
            <button className="secondary-button" type="button" onClick={returnToEventView}>
              Back to event
            </button>
          </section>
        )}

        {expired && (
          <section className="state-panel" aria-live="assertive">
            <h2>Reservation expired</h2>
            <p>{errorMessage ?? 'Your hold expired before checkout completed.'}</p>
            <button className="secondary-button" type="button" onClick={returnToEventView}>
              Back to event
            </button>
          </section>
        )}

        {status === 'purchased' && (
          <section className="state-panel" aria-live="polite">
            <h2>Purchase confirmed</h2>
            <p>
              Charged price: <strong>{confirmedPriceCents ? formatMoney(confirmedPriceCents) : '-'}</strong>
            </p>
            {checkoutResult && !checkoutResult.was_newly_purchased && (
              <p>This reservation was already completed.</p>
            )}
            <button className="secondary-button" type="button" onClick={resetDemo}>
              Back to event
            </button>
          </section>
        )}
      </section>
      )}

    </main>
  )
}

function Metric({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="metric">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  )
}

function ActiveHoldCard({
  eventName,
  reservation,
  secondsRemaining,
  isCheckingOut,
  onCheckout,
  onOpenEvent,
}: {
  eventName: string
  reservation: Reservation
  secondsRemaining: number
  isCheckingOut: boolean
  onCheckout: () => void
  onOpenEvent: () => void
}) {
  return (
    <section className="active-hold-card" aria-labelledby="active-hold-title">
      <p className="eyebrow">Active hold</p>
      <h2 id="active-hold-title">{eventName}</h2>
      <div className="reservation-panel">
        <Metric label="Locked price" value={formatMoney(reservation.locked_price_cents)} />
        <Metric label="Time left" value={formatDuration(secondsRemaining)} />
      </div>
      <p className="helper-text">
        Hold expires at {formatTime(reservation.expires_at)}. This browser keeps the checkout handle.
      </p>
      <div className="active-hold-actions">
        <button
          className="primary-button"
          type="button"
          disabled={isCheckingOut || secondsRemaining === 0}
          onClick={onCheckout}
        >
          {isCheckingOut ? 'Checking out...' : 'Checkout'}
        </button>
        <button className="secondary-button" type="button" onClick={onOpenEvent}>
          Open held event
        </button>
      </div>
    </section>
  )
}

function calculateRemainingSeconds(expiresAt: string): number {
  return Math.max(0, Math.ceil((Date.parse(expiresAt) - Date.now()) / 1000))
}

function formatMoney(cents: number): string {
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
  }).format(cents / 100)
}

function formatDuration(totalSeconds: number): string {
  const minutes = Math.floor(totalSeconds / 60)
  const seconds = totalSeconds % 60
  return `${minutes}:${seconds.toString().padStart(2, '0')}`
}

function formatTime(isoTimestamp: string): string {
  return new Intl.DateTimeFormat(undefined, {
    hour: 'numeric',
    minute: '2-digit',
  }).format(new Date(isoTimestamp))
}

function backendStatusLabel(status: BackendStatus): string {
  switch (status) {
    case 'online':
      return 'Live'
    case 'offline':
      return 'Offline'
    case 'checking':
      return 'Connecting'
  }
}

function liveStatusLabel(backendStatus: BackendStatus, liveUpdateStatus: LiveUpdateStatus): string {
  if (backendStatus === 'offline') {
    return 'Offline'
  }
  if (liveUpdateStatus === 'connecting') {
    return 'Connecting'
  }
  return 'Live'
}

function liveStatusClass(
  backendStatus: BackendStatus,
  liveUpdateStatus: LiveUpdateStatus,
): 'online' | 'offline' | 'checking' {
  if (backendStatus === 'offline') {
    return 'offline'
  }
  if (liveUpdateStatus === 'connecting') {
    return 'checking'
  }
  return 'online'
}

function initialLiveUpdateStatus(): LiveUpdateStatus {
  return typeof EventSource === 'undefined' ? 'polling' : 'connecting'
}

function parseEventSnapshot(rawSnapshot: string): EventSnapshot {
  const snapshot = JSON.parse(rawSnapshot) as unknown
  if (!isEventSnapshot(snapshot)) {
    // Malformed SSE payloads should not update state; caller switches to polling.
    throw new Error('Invalid event snapshot')
  }
  return snapshot
}

function parseEventCatalog(rawCatalog: string): EventSnapshot[] {
  const catalog = JSON.parse(rawCatalog) as unknown
  if (!Array.isArray(catalog) || !catalog.every(isEventSnapshot)) {
    throw new Error('Invalid event catalog')
  }
  return catalog
}

function slugifyEventId(name: string): string {
  return name
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
}

function humanizeEventId(eventId: string): string {
  return eventId
    .split('-')
    .filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(' ')
}

function apiErrorMessage(error: unknown, fallback: string): string {
  if (isApiError(error)) {
    return error.message
  }
  return fallback
}

function mergeKnownEvents(
  currentEvents: readonly EventSummary[],
  nextEvents: readonly EventSummary[],
): EventSummary[] {
  const byId = new Map(currentEvents.map((event) => [event.id, event]))
  for (const event of nextEvents) {
    byId.set(event.id, event)
  }
  return Array.from(byId.values())
}

function eventSummariesFromCatalog(
  catalog: readonly EventSnapshot[],
  knownEvents: readonly EventSummary[],
): EventSummary[] {
  const namesById = new Map(DEMO_EVENTS.map((event) => [event.id, event.name]))
  for (const event of knownEvents) {
    namesById.set(event.id, event.name)
  }
  return catalog.map((snapshot) => ({
    id: snapshot.id,
    name: namesById.get(snapshot.id) ?? humanizeEventId(snapshot.id),
  }))
}

function eventNameForId(eventId: string, events: readonly EventSummary[]): string {
  return events.find((event) => event.id === eventId)?.name ?? humanizeEventId(eventId)
}

function loadKnownEvents(): EventSummary[] {
  if (typeof window === 'undefined') {
    return []
  }

  try {
    const rawEvents = window.sessionStorage.getItem(KNOWN_EVENTS_STORAGE_KEY)
    if (!rawEvents) {
      return []
    }
    const parsedEvents = JSON.parse(rawEvents) as unknown
    if (!Array.isArray(parsedEvents)) {
      return []
    }
    return parsedEvents.filter(isEventSummary)
  } catch {
    return []
  }
}

function saveKnownEvents(events: readonly EventSummary[]): void {
  try {
    window.sessionStorage.setItem(KNOWN_EVENTS_STORAGE_KEY, JSON.stringify(events))
  } catch {
    // Session storage is only a convenience for the current browser session.
  }
}

function loadActiveReservation(): Reservation | null {
  if (typeof window === 'undefined') {
    return null
  }

  try {
    const rawReservation = window.sessionStorage.getItem(ACTIVE_HOLD_STORAGE_KEY)
    if (!rawReservation) {
      return null
    }
    const parsedReservation = JSON.parse(rawReservation) as unknown
    if (!isReservation(parsedReservation)) {
      return null
    }
    return parsedReservation
  } catch {
    return null
  }
}

function saveActiveReservation(reservation: Reservation): void {
  try {
    window.sessionStorage.setItem(ACTIVE_HOLD_STORAGE_KEY, JSON.stringify(reservation))
  } catch {
    // Session storage keeps the demo checkout handle across refreshes.
  }
}

function clearActiveReservation(): void {
  try {
    window.sessionStorage.removeItem(ACTIVE_HOLD_STORAGE_KEY)
  } catch {
    // Session storage is best-effort only.
  }
}

function isEventSummary(value: unknown): value is EventSummary {
  return (
    value !== null &&
    typeof value === 'object' &&
    'id' in value &&
    'name' in value &&
    typeof value.id === 'string' &&
    typeof value.name === 'string'
  )
}

function isReservation(value: unknown): value is Reservation {
  return (
    value !== null &&
    typeof value === 'object' &&
    'id' in value &&
    'event_id' in value &&
    'status' in value &&
    'locked_price_cents' in value &&
    'created_at' in value &&
    'expires_at' in value &&
    typeof value.id === 'string' &&
    typeof value.event_id === 'string' &&
    (value.status === 'held' || value.status === 'purchased') &&
    typeof value.locked_price_cents === 'number' &&
    typeof value.created_at === 'string' &&
    typeof value.expires_at === 'string'
  )
}

function isEventSnapshot(value: unknown): value is EventSnapshot {
  return (
    value !== null &&
    typeof value === 'object' &&
    'id' in value &&
    'capacity' in value &&
    'base_price_cents' in value &&
    'sold_count' in value &&
    'active_hold_count' in value &&
    'availability' in value &&
    'live_price_cents' in value &&
    typeof value.id === 'string' &&
    typeof value.capacity === 'number' &&
    typeof value.base_price_cents === 'number' &&
    typeof value.sold_count === 'number' &&
    typeof value.active_hold_count === 'number' &&
    typeof value.availability === 'number' &&
    typeof value.live_price_cents === 'number'
  )
}

export default App
