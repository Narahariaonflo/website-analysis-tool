"""Coordinate per-page agent execution under concurrency and isolation rules."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Callable, FrozenSet, Mapping, Optional, Sequence, Tuple

from application.agents.contracts import (
    AgentFailure,
    AgentResult,
    AgentTask,
    PageEvidenceRef,
)
from domain.entities.analysis_run import PageTarget
from domain.value_objects.enums import (
    AgentKind,
    AgentTaskStatus,
    FailureClassification,
)
from domain.value_objects.scan import ScanPreferences
from ports.outbound.logger import StructuredLoggerPort
from ports.outbound.metrics import MetricsPort


AgentHandler = Callable[[AgentTask], AgentResult]


class AgentExecutionCoordinator:
    """Dispatch enabled agents and isolate task-level failures."""

    def __init__(
        self,
        agents: Mapping[AgentKind, AgentHandler],
        logger: StructuredLoggerPort,
        metrics: MetricsPort,
        max_in_flight: int,
    ) -> None:
        """Store agent handlers and concurrency ceiling."""
        self._agents = dict(agents)
        self._logger = logger
        self._metrics = metrics
        self._max_in_flight = max_in_flight

    async def execute(
        self,
        *,
        tenant_id: str,
        run_id: str,
        pages: Sequence[PageTarget],
        preferences: ScanPreferences,
        evidence_by_url: Mapping[str, PageEvidenceRef],
        deadline_at: Optional[datetime] = None,
        on_task_finished: Optional[Callable[[AgentResult], None]] = None,
        lighthouse_sample_urls: Optional[FrozenSet[str]] = None,
    ) -> Tuple[AgentResult, ...]:
        """Run the enabled agent matrix and return structured results."""
        tasks = []
        for page in pages:
            for agent_name in sorted(
                preferences.enabled_agents,
                key=lambda item: item.value,
            ):
                if agent_name not in self._agents:
                    continue
                if (
                    agent_name is AgentKind.PERFORMANCE
                    and lighthouse_sample_urls is not None
                    and page.url not in lighthouse_sample_urls
                ):
                    continue
                tasks.append(
                    AgentTask(
                        run_id=run_id,
                        tenant_id=tenant_id,
                        agent_name=agent_name,
                        page_target=page,
                        scan_preferences=preferences,
                        page_evidence=evidence_by_url.get(page.url),
                    ),
                )
        semaphore = asyncio.Semaphore(self._max_in_flight)
        notify_lock = asyncio.Lock()
        loop = asyncio.get_running_loop()

        async def _run(task: AgentTask) -> AgentResult:
            async with semaphore:
                if deadline_at is not None and datetime.now(timezone.utc) >= deadline_at:
                    result = self._skipped(task)
                else:
                    result = await loop.run_in_executor(
                        None,
                        self._execute_task,
                        task,
                    )
                await self._notify_finished(on_task_finished, result, notify_lock)
                return result

        return tuple(await asyncio.gather(*(_run(task) for task in tasks)))

    async def _notify_finished(
        self,
        callback: Optional[Callable[[AgentResult], None]],
        result: AgentResult,
        notify_lock: asyncio.Lock,
    ) -> None:
        """Serialize live progress callbacks on the event loop (not the executor)."""
        if callback is None:
            return
        async with notify_lock:
            try:
                callback(result)
            except Exception:
                self._logger.error(
                    "agent_task.progress_persist_failed",
                    {
                        "scan_run_id": result.run_id,
                        "agent_name": result.agent_name.value,
                        "status": result.status.value,
                    },
                )

    def _skipped(self, task: AgentTask) -> AgentResult:
        """Return a deadline skip without invoking the agent handler."""
        now = datetime.now(timezone.utc)
        return AgentResult(
            task_id=task.task_id,
            run_id=task.run_id,
            agent_name=task.agent_name,
            page_url=task.page_target.url,
            status=AgentTaskStatus.SKIPPED,
            warnings=("RUN_TIMEOUT",),
            started_at=now,
            finished_at=now,
        )

    def _execute_task(self, task: AgentTask) -> AgentResult:
        """Execute one agent task and convert unexpected errors into failures."""
        started = datetime.now(timezone.utc)
        handler = self._agents[task.agent_name]
        self._logger.info(
            "agent_task.started",
            {
                "tenant_id": task.tenant_id,
                "scan_run_id": task.run_id,
                "agent_name": task.agent_name.value,
                "page_url": task.page_target.url,
            },
        )
        try:
            result = handler(task)
        except Exception as exc:
            result = AgentResult(
                task_id=task.task_id,
                run_id=task.run_id,
                agent_name=task.agent_name,
                page_url=task.page_target.url,
                status=AgentTaskStatus.FAILED,
                failure=AgentFailure(
                    classification=FailureClassification.PERMANENT,
                    code="AGENT_EXCEPTION",
                    message="agent execution failed",
                    retryable=False,
                ),
                started_at=started,
                finished_at=datetime.now(timezone.utc),
            )
            del exc
        duration_ms = (result.finished_at - result.started_at).total_seconds() * 1000
        dimensions = {
            "tenant_id": task.tenant_id,
            "scan_run_id": task.run_id,
            "agent_name": task.agent_name.value,
            "outcome": result.status.value,
        }
        self._metrics.increment("agent.outcome", dimensions=dimensions)
        self._metrics.observe("agent.duration_ms", duration_ms, dimensions=dimensions)
        self._logger.info(
            "agent_task.finished",
            {
                "tenant_id": task.tenant_id,
                "scan_run_id": task.run_id,
                "agent_name": task.agent_name.value,
                "status": result.status.value,
            },
        )
        return result
