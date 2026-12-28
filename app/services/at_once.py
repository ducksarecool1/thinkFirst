import threading
from collections.abc import Callable
from typing import Any


# Run server calls side by side
def at_once(*calls: Callable[[], Any]) -> list:
    results: list[Any] = [None] * len(calls)
    errors: list[Exception | None] = [None] * len(calls)

    def run(index: int) -> None:
        try:
            results[index] = calls[index]()
        except Exception as exc:
            errors[index] = exc

    # Daemon threads never delay closing
    threads = [threading.Thread(target=run, args=(i,), daemon=True) for i in range(1, len(calls))]
    for thread in threads:
        thread.start()
    run(0)
    for thread in threads:
        thread.join()
    # First failed call wins, as in a plain sequence
    for error in errors:
        if error is not None:
            raise error
    return results
