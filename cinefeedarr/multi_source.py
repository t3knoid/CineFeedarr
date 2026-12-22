"""Issue #23: sequential, isolated orchestration of existing source pipelines.

This module deliberately does not alter SyncPipeline's database/matching behavior.
A source is enabled only when its pipeline is explicitly registered.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol


class RunnablePipeline(Protocol):
    def run(self, mode: str = "incremental") -> object: ...


@dataclass(frozen=True)
class SourceRunResult:
    source: str
    status: str
    run: object | None = None
    error: str | None = None


class MultiSourceRunner:
    """Run each source independently; preserve results from successful sources.

    Factories create a fresh SyncPipeline for each source, sharing the database
    session factory but not mutable pipeline state. Runs are sequential to
    respect the existing sync lock. No source is silently enabled.
    """

    def __init__(self, factories: dict[str, Callable[[], RunnablePipeline]]):
        if not factories or any(not name or not callable(factory) for name, factory in factories.items()):
            raise ValueError("Provide at least one named source pipeline factory")
        self.factories = dict(factories)

    def run(self, mode: str = "incremental") -> list[SourceRunResult]:
        if mode not in {"incremental", "full", "refresh"}:
            raise ValueError(f"Unsupported sync mode: {mode}")
        results: list[SourceRunResult] = []
        for source, factory in self.factories.items():
            try:
                run = factory().run(mode)
                status = getattr(run, "status", "unknown")
                results.append(SourceRunResult(source, status, run, getattr(run, "error", None)))
            except Exception as exc:
                results.append(SourceRunResult(source, "failed", error=f"{type(exc).__name__}: {exc}"))
        return results
