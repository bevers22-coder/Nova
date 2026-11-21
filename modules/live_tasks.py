from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Callable, TypeVar


_Result = TypeVar("_Result")
_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="nova-live")


def submit_live_task(
    function: Callable[..., _Result],
    *args: Any,
) -> Future[_Result]:
    return _EXECUTOR.submit(function, *args)
