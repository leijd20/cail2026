from __future__ import annotations


def ordered(ask, first, second, pool=None):
    """No worker may block on a sibling still queued behind its own task.

    The service supplies an ask function with an absolute deadline. If the second
    call is still queued when needed, take it back and run it in this worker.
    A failed speculative call only matters when the original logic needs it.
    """
    job = pool.submit(ask, *second) if pool is not None else None
    try:
        yield ask(*first)
        if job is None or job.cancel():
            yield ask(*second)
        else:
            yield job.result()
    finally:
        if job is not None:
            job.cancel()
