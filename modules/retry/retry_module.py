"""Builds the retry module's objects.

`ExponentialBackoff` takes its source of randomness and `DefaultErrorClassifier` takes
nothing, so the apps build them where they are used. A policy or classifier that needs wiring
joins here as one line.
"""
