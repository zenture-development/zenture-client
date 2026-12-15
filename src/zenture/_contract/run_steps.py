"""Step events of a Run: the typed step layer, analysis progress and the German/English wording."""

from __future__ import annotations

from typing import Final, Literal, get_args

from pydantic import Field

from zenture._contract.response_base import RunResponseModel

RunStepLayer = Literal["comprehend", "analyze", "conclude"]

STEP_MESSAGE_PREFIX: Final = "run.step."
BILLING_SETTLED_MESSAGE_KEY: Final = "run.billing.settled"
_STEP_LAYERS: Final = frozenset(get_args(RunStepLayer))


class PublicRunProgress(RunResponseModel):
    """Analysis progress inside an analyze step: finished analyze jobs of all analyze jobs of the Run."""

    done: int = Field(ge=0, le=100_000)
    total: int = Field(ge=0, le=100_000)


def step_layer(message_key: str) -> RunStepLayer | None:
    """The layer of a `run.step.<layer>` message key; None for every other event."""

    if not message_key.startswith(STEP_MESSAGE_PREFIX):
        return None
    layer = message_key[len(STEP_MESSAGE_PREFIX) :]
    return layer if layer in _STEP_LAYERS else None  # type: ignore[return-value]


_LABELS: Final[dict[str, dict[str, str]]] = {
    "en": {
        "run.status.queued": "Queued",
        "run.status.running": "Running",
        "run.status.completed": "Completed",
        "run.status.degraded": "Completed with limits",
        "run.status.failed": "Failed",
        "run.status.cancelled": "Cancelled",
        "run.status.cancel_requested": "Cancellation requested",
        "run.status.expired": "Expired",
        "run.status.budget_exhausted": "Budget exhausted",
        "run.step.comprehend": "Understanding the task",
        "run.step.analyze": "Checking the answer",
        "run.step.conclude": "Concluding",
        "run.billing.settled": "Billing settled",
    },
    "de": {
        "run.status.queued": "In der Warteschlange",
        "run.status.running": "Läuft",
        "run.status.completed": "Abgeschlossen",
        "run.status.degraded": "Mit Einschränkungen abgeschlossen",
        "run.status.failed": "Fehlgeschlagen",
        "run.status.cancelled": "Abgebrochen",
        "run.status.cancel_requested": "Abbruch angefordert",
        "run.status.expired": "Abgelaufen",
        "run.status.budget_exhausted": "Budget ausgeschöpft",
        "run.step.comprehend": "Aufgabe wird verstanden",
        "run.step.analyze": "Antwort wird geprüft",
        "run.step.conclude": "Ergebnis wird zusammengeführt",
        "run.billing.settled": "Abrechnung abgeschlossen",
    },
}


def event_label(message_key: str, progress: PublicRunProgress | None, language: str) -> str:
    """Human wording of one event in `de` or `en` (a region suffix is ignored, any other language is English).

    A message key without wording is returned as it is; progress is appended as `(done/total)`.
    """

    table = _LABELS["de" if language.lower().replace("_", "-").split("-")[0] == "de" else "en"]
    text = table.get(message_key, message_key)
    if progress is not None:
        text = f"{text} ({progress.done}/{progress.total})"
    return text
