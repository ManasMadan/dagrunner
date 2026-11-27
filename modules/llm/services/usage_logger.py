"""One log line and one count per LLM call, with the model and its token counts."""

from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from core.logging import setup_logger
from modules.telemetry import Metrics

logger = setup_logger(__name__)


class UsageLogger(BaseCallbackHandler):
    """Writes an `llm_usage` line and counts the call and its tokens when a chat model call ends.

    The run ID and node are not passed in: the worker binds them to the log context, and the
    line picks them up from there. The metrics carry the model only, to keep their series few.
    """

    def __init__(self, metrics: Metrics) -> None:
        """Count calls and tokens on `metrics`."""
        super().__init__()
        self._metrics = metrics

    def on_llm_end(
        self,
        response: LLMResult,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        **kwargs: object,
    ) -> None:
        """Log and count the usage of each reply that reports it."""
        for generations in response.generations:
            for generation in generations:
                message = generation.message if isinstance(generation, ChatGeneration) else None
                if isinstance(message, AIMessage) and message.usage_metadata is not None:
                    metadata: dict[str, object] = message.response_metadata
                    model = str(metadata.get("model_name", "unknown"))
                    input_tokens = message.usage_metadata["input_tokens"]
                    output_tokens = message.usage_metadata["output_tokens"]
                    logger.info(
                        "llm_usage",
                        model=model,
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                    )
                    self._metrics.llm_calls.add(1, {"model": model})
                    tokens = self._metrics.llm_tokens
                    tokens.add(input_tokens, {"model": model, "direction": "input"})
                    tokens.add(output_tokens, {"model": model, "direction": "output"})
