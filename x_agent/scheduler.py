def resolve_schedule_start_due(now_unix: float, interval_sec: int, immediate_first: bool) -> float:
    return now_unix if immediate_first else now_unix + interval_sec


def resolve_schedule_next_due(now_unix: float, interval_sec: int) -> float:
    return now_unix + interval_sec
