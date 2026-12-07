"""Index immutable collection items without expanding compute-heavy inputs."""

from math import comb


def count_items(execution, source):
    if execution["mode"] == "combinations":
        return comb(len(source), execution["combination_size"])
    return len(source)


def item_at(execution, source, ordinal, *, block_size=None):
    if block_size is not None:
        start = ordinal * block_size
        return source[start : start + block_size], None
    if execution["mode"] != "combinations":
        return source[ordinal], None
    length = len(source)
    start = 0
    positions = []
    for remaining in range(execution["combination_size"], 0, -1):
        total = comb(length - start, remaining)
        low, high = start, length - remaining + 1
        # Count the prefix of groups before a position using the binomial identity.
        while high - low > 1:
            mid = (low + high) // 2
            skipped = total - comb(length - mid, remaining)
            if skipped <= ordinal:
                low = mid
            else:
                high = mid
        ordinal -= total - comb(length - low, remaining)
        positions.append(low)
        start = low + 1
    return [source[index] for index in positions], positions
