def expand_span(location, limit) -> list[int]:
    """Validate the interval sizes before expanding the inclusive ranges."""
    if not isinstance(location, list) or not location:
        raise ValueError("Expected non-empty span list")
    pids = []
    last = -1
    for pair in location:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("Malformed span")
        a, b = pair
        if type(a) is not int or type(b) is not int or not last < a <= b:
            raise ValueError("Invalid or overlapping intervals")
        if len(pids) + b - a + 1 > limit:
            raise ValueError("Interval exceeds contract size")
        pids.extend(range(a, b + 1))
        last = b
    return pids
