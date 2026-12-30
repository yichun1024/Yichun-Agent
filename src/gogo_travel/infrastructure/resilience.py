"""Resilience primitives: circuit breaker with exponential backoff (tool level)."""

from __future__ import annotations

import time
from collections.abc import Callable
from enum import StrEnum


class CircuitState(StrEnum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


class CircuitBreaker:
    """Tool-level circuit breaker: closed -> open after threshold -> half-open probe after cooldown."""

    def __init__(
        self,
        name: str,
        *,
        failure_threshold: int = 3,
        cooldown_seconds: float = 60.0,
        max_cooldown_seconds: float = 600.0,
        backoff_multiplier: float = 2.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.name = name
        self.failure_threshold = max(1, failure_threshold)
        self.cooldown_seconds = cooldown_seconds
        self.max_cooldown_seconds = max_cooldown_seconds
        self.backoff_multiplier = backoff_multiplier
        self._clock = clock
        self._failures = 0
        self._opened_at: float | None = None
        self._current_cooldown = cooldown_seconds
        self._half_open = False

    @property
    def state(self) -> CircuitState:
        if self._opened_at is None:
            return CircuitState.CLOSED
        if self._half_open:
            return CircuitState.HALF_OPEN
        if self._clock() - self._opened_at >= self._current_cooldown:
            return CircuitState.HALF_OPEN
        return CircuitState.OPEN

    def allow(self) -> bool:
        state = self.state
        if state == CircuitState.CLOSED:
            return True
        if state == CircuitState.HALF_OPEN:
            self._half_open = True
            return True
        return False

    def record_success(self) -> None:
        self._failures = 0
        self._opened_at = None
        self._half_open = False
        self._current_cooldown = self.cooldown_seconds

    def record_failure(self) -> None:
        self._failures += 1
        if self._half_open:
            # Probe failed: reopen with exponential backoff
            self._current_cooldown = min(self._current_cooldown * self.backoff_multiplier, self.max_cooldown_seconds)
            self._opened_at = self._clock()
            self._half_open = False
            return
        if self._failures >= self.failure_threshold:
            self._opened_at = self._clock()
            self._half_open = False


class CircuitBreakerRegistry:
    def __init__(
        self,
        *,
        failure_threshold: int = 3,
        cooldown_seconds: float = 60.0,
        max_cooldown_seconds: float = 600.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._failure_threshold = failure_threshold
        self._cooldown_seconds = cooldown_seconds
        self._max_cooldown_seconds = max_cooldown_seconds
        self._clock = clock
        self._breakers: dict[str, CircuitBreaker] = {}

    def get(self, name: str) -> CircuitBreaker:
        if name not in self._breakers:
            self._breakers[name] = CircuitBreaker(
                name,
                failure_threshold=self._failure_threshold,
                cooldown_seconds=self._cooldown_seconds,
                max_cooldown_seconds=self._max_cooldown_seconds,
                clock=self._clock,
            )
        return self._breakers[name]

    def status(self) -> dict[str, str]:
        return {name: breaker.state.value for name, breaker in self._breakers.items()}
