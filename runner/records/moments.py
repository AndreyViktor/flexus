"""Date and time as the state, the events and the reports record them.

It imports nothing of the Runner, so that both runner.machine.state and runner.records.telemetry may use it.
"""
from __future__ import annotations

import datetime

MOMENT = "%Y-%m-%dT%H:%M:%SZ"


class StateError(RuntimeError):
    """The state cannot be trusted or written. No session follows."""


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime(MOMENT)


def parse_moment(text: str) -> datetime.datetime:
    """The schema checks the format, which still admits dates that do not exist."""
    try:
        return datetime.datetime.strptime(text, MOMENT)
    except ValueError:
        raise StateError(f"Estado da execução recusado: horário inválido {text}. O arquivo foi preservado.") from None
