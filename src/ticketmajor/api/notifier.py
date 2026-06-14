from threading import Condition


class EventChangeNotifier:
    """Process-local wake-up mechanism for event snapshot streams.

    The notifier is process-local for this take-home. The periodic fallback
    refresh in each stream corrects missed local notifications and catches hold
    expiry. In a multi-worker deployment, this would be replaced with
    PostgreSQL LISTEN/NOTIFY, Redis pub/sub, or another shared event bus.
    """

    def __init__(self) -> None:
        self._condition = Condition()
        self._versions: dict[str, int] = {}

    def publish(self, event_id: str) -> None:
        with self._condition:
            self._versions[event_id] = self.current_version(event_id) + 1
            self._condition.notify_all()

    def wait_for_change(
        self,
        event_id: str,
        last_seen_version: int,
        timeout_seconds: float,
    ) -> int:
        with self._condition:
            self._condition.wait_for(
                lambda: self.current_version(event_id) > last_seen_version,
                timeout=timeout_seconds,
            )
            return self.current_version(event_id)

    def current_version(self, event_id: str) -> int:
        return self._versions.get(event_id, 0)
