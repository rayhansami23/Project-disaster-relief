"""Deterministic whole-pound relief allocation."""


def proportional(weights, pounds):
    """Split up to the sum of the weights, breaking rounding ties by input order."""
    total = sum(weights)
    if pounds >= total:
        return list(weights)
    shares = [divmod(weight * pounds, total) for weight in weights]
    result = [whole for whole, _ in shares]
    order = sorted(range(len(shares)), key=lambda index: shares[index][1], reverse=True)
    for index in order[:pounds - sum(result)]:
        result[index] += 1
    return result


def propose(requests, lots):
    """Return (delivery, request, minimum, proposed) rows and (lot, delivery, lb) lines."""
    requests = sorted(requests)
    available = sum(weight for _, weight in lots)
    minimums = [minimum for _, _, minimum in requests]
    first = proportional(minimums, available)
    extra = proportional([requested - minimum for _, requested, minimum in requests],
                         max(0, available - sum(first)))
    rows = [(*request, base + remainder)
            for request, base, remainder in zip(requests, first, extra)]
    lines = []
    source = iter(lots)
    lot_id, remaining = next(source, (None, 0))
    for delivery, _, _, proposed in rows:
        while proposed:
            if remaining == 0:
                lot_id, remaining = next(source)
            weight = min(remaining, proposed)
            lines.append((lot_id, delivery, weight))
            remaining -= weight
            proposed -= weight
    return rows, lines
