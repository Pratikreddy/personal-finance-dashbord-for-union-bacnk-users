from __future__ import annotations

import time
from contextlib import contextmanager


@contextmanager
def time_block():
    start = time.time()
    yield lambda: time.time() - start
