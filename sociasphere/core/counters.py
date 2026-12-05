"""In-process counters for the /healthz/metrics endpoint."""

from collections import Counter

_counters = Counter()


def bump(name, amount=1):
    _counters[name] += amount


def snapshot():
    return dict(_counters)


def reset():
    _counters.clear()