"""Builds the telemetry module's objects.

`build_metrics` builds the instruments, and `MetricsListener` and `NodeTracer` take only those
and the clock, so `apps/platform.py` and the segment app build them from their constructors.
`setup_telemetry` is called once by each app's `main.py`. Nothing else needs building here.
"""
