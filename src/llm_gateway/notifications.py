from dataclasses import dataclass
from enum import Enum
from typing import Protocol


class AlertLevel(str, Enum):
    AUTH_FAILURE = "auth_failure"
    ALL_MODELS_DOWN = "all_models_down"


@dataclass(frozen=True)
class GatewayAlert:
    level: AlertLevel
    model_key: str | None   # set for AUTH_FAILURE, None for ALL_MODELS_DOWN
    purpose: str | None
    message: str


class AlertSink(Protocol):
    async def __call__(self, alert: GatewayAlert) -> None: ...


async def _noop_sink(alert: GatewayAlert) -> None:
    pass
