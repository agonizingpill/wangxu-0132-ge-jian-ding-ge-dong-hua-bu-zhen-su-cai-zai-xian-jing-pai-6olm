"""Compatibility alias for the roll inspection ticket module."""
from domain.roll_inspections import *  # noqa: F401,F403
from domain.roll_inspections import (  # noqa: F401
    browse_orders as browse_roll_tickets,
    get_order as get_roll_ticket,
    inspect_order as inspect_roll,
    issue_order as issue_roll_ticket,
    open_order as register_roll_ticket,
    recover_order as recover_roll_ticket,
)
