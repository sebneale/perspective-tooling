"""Module modelrouter.utils._async."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import cast

__all__ = ("bounded_map",)
async def bounded_map[T, R](items: Sequence[T], worker: Callable[[T], Awaitable[R]], *, max_workers: int) -> list[R]:
    """Map with a fixed worker pool, preserving order and draining failures."""
    if max_workers < 1:
        raise ValueError("max_workers must be positive")
    if not items:
        return []
    pending = iter(enumerate(items))
    results = cast(list[R], [None] * len(items))

    async def run() -> None:
        for index, item in pending:
            results[index] = await worker(item)

    tasks = [asyncio.create_task(run()) for _ in range(min(max_workers, len(items)))]
    try:
        await asyncio.gather(*tasks)
    except BaseException:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise
    return results
