"""What can go wrong while printing. Only these codes are stored and shown, never what a printer sent."""

NO_ANSWER = "no_answer"
UNKNOWN_HOST = "unknown_host"
ADDRESS_REFUSED = "address_refused"
NO_TAPE = "no_tape"
TAPE_END = "tape_end"
WRONG_LABEL = "wrong_label"
COVER_OPEN = "cover_open"
CUTTER = "cutter"
POWER = "power"
TOO_HOT = "too_hot"
PRINTER_ERROR = "printer_error"
NOT_DRAWABLE = "not_drawable"
# The connection broke, or the printer stopped taking data.
INTERRUPTED = "interrupted"
# OpenInvento was stopped in the middle.
STOPPED = "stopped"
# It waited too long, for example because the scheduler didn't run.
EXPIRED = "expired"
# The printer was switched off or taken away from the inventory in the meantime.
NOT_AVAILABLE = "not_available"
# Whoever printed it lost the role for it, or left the inventory.
NOT_ALLOWED = "not_allowed"
# Labels printed in advance: some codes were assigned or voided while the job waited. Printing it again leaves them out.
CODES_NOT_FREE = "codes_not_free"

# Goes away on its own, so the job is tried again for a while: printers sleep.
TEMPORARY = frozenset({NO_ANSWER, UNKNOWN_HOST, TOO_HOT})


class PrintProblem(Exception):
    """Why a job stopped. With started, labels may have come out, so it must not be repeated on its own."""

    def __init__(self, code, params=None, *, started=False):
        super().__init__(code)
        self.code = code
        self.params = params or {}
        self.started = started
