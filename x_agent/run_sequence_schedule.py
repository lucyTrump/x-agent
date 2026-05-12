from dataclasses import dataclass, field
from typing import Any, Dict, Optional


@dataclass
class RunSequenceScheduleState:
    thread: Any = None
    enabled: bool = False
    interval_sec: int = 0
    last_immediate: bool = False
    template_body: Dict[str, Any] = field(default_factory=dict)
    last_run_at_iso: Optional[str] = None
    next_due_unix: float = 0.0
    last_error: str = ""
    is_collecting: bool = False


@dataclass
class AnalysisScheduleState:
    thread: Any = None
    interval_sec: int = 0
    next_due_unix: float = 0.0
    last_schedule_at_iso: Optional[str] = None
    dispatch_inflight: bool = False
