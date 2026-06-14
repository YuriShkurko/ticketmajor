class InventoryInvariantError(Exception):
    """Raised when inventory counts describe an impossible state."""


class ExpiredHoldError(Exception):
    """Raised when checkout is attempted for an expired hold."""


class SoldOutError(Exception):
    """Raised when no ticket is currently available to reserve."""