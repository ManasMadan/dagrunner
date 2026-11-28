"""Builds the retry module's objects.

`ExponentialBackoff` takes its source of randomness, so the apps build it where they use it.
The error classifier is built here, since it is a chain of classifiers. A policy or classifier
that needs wiring joins here as one line.
"""

from modules.retry.protocols.error_classifier_protocol import ErrorClassifier
from modules.retry.services.default_error_classifier import DefaultErrorClassifier
from modules.retry.services.provider_error_classifier import ProviderErrorClassifier


def build_error_classifier() -> ErrorClassifier:
    """Return the classifier a segment uses: the default rules, plus LLM provider refusals."""
    return ProviderErrorClassifier(DefaultErrorClassifier())
