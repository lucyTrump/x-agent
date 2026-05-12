from typing import Any, Callable


def open_new_chrome_home(*, target_home_url: str, run_process: Callable[..., Any]) -> None:
    run_process(
        ["open", "-n", "-a", "Google Chrome", "--args", target_home_url],
        check=True,
    )