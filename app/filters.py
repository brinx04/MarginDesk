"""Jinja template filters -- mostly money and date formatting."""

from datetime import date, datetime


def inr(value, decimals=2):
    """Format a number in the Indian digit-grouping system: 12,34,567.89"""
    if value is None:
        return "—"
    try:
        value = float(value)
    except (TypeError, ValueError):
        return str(value)

    sign = "-" if value < 0 else ""
    text = f"{abs(value):.{decimals}f}"
    int_part, _, dec_part = text.partition(".")

    if len(int_part) > 3:
        head, last3 = int_part[:-3], int_part[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        int_part = ",".join(groups + [last3])

    return f"{sign}{int_part}.{dec_part}" if dec_part else f"{sign}{int_part}"


def inr0(value):
    return inr(value, decimals=0)


def rupees(value, decimals=2):
    """inr() with the currency sign after any minus: -₹1,234.00"""
    text = inr(value, decimals)
    return f"-₹{text[1:]}" if text.startswith("-") else f"₹{text}"


def signed(value, decimals=2):
    """Like inr() but with an explicit + on gains."""
    if value is None:
        return "—"
    prefix = "+" if float(value) > 0 else ""
    return prefix + inr(value, decimals)


def dt_short(value):
    if not isinstance(value, (datetime, date)):
        return "—"
    if isinstance(value, datetime):
        return value.strftime("%d %b, %H:%M")
    return value.strftime("%d %b %Y")


def pct(value, decimals=2):
    if value is None:
        return "—"
    v = float(value)
    prefix = "+" if v > 0 else ""
    return f"{prefix}{v:.{decimals}f}%"


def register(app):
    app.jinja_env.filters["inr"] = inr
    app.jinja_env.filters["inr0"] = inr0
    app.jinja_env.filters["rupees"] = rupees
    app.jinja_env.filters["signed"] = signed
    app.jinja_env.filters["dt_short"] = dt_short
    app.jinja_env.filters["pct"] = pct
