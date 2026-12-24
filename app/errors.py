"""What a user may be told about a database error."""

import logging

from mysql.connector import errorcode

log = logging.getLogger(__name__)


def user_message(exc):
    """Our own business rules (raised with SIGNAL) are written for people.
    Anything else goes to the log, not to the page."""
    if exc.errno == errorcode.ER_SIGNAL_EXCEPTION:
        return exc.msg
    if exc.errno == errorcode.ER_DUP_ENTRY:
        return "A client with that email, phone or PAN already exists."
    log.error("database error %s: %s", exc.errno, exc.msg)
    return "The database could not complete that. Nothing was changed."
