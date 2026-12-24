"""Reading money from forms. Never float: 0.1 + 0.2 must be 0.3 in a ledger."""

import re
from decimal import Decimal


def parse_amount(text):
    """A non-negative amount with at most two decimals, as an exact Decimal."""
    text = (text or "").strip()
    if not re.fullmatch(r"\d{1,13}(\.\d{1,2})?", text, re.ASCII):
        raise ValueError("enter an amount like 2500 or 2500.50")
    return Decimal(text)
