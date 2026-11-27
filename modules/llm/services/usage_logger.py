"""One log line per LLM call, with the model and its token counts."""

from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from core.logging import setup_logger

logger = setup_logger(__name__)


class UsageLogger(BaseCallbackHandler):
    """Writes an `llm_usage` line when a chat model call ends.

    The run ID and node are not passed in: the worker binds them to the log context, and the
    line picks them up from there.
    """

    def on_llm_end(
        self,
        response: LLMResult,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        **kwargs: object,
    ) -> None:
        """Log the usage of each reply that reports it."""
        for generations in response.generations:
            for generation in generations:
                message = generation.message if isinstance(generation, ChatGeneration) else None
                if isinstance(message, AIMessage) and message.usage_metadata is not None:
                    metadata: dict[str, object] = message.response_metadata
                    model = metadata.get("model_name", "unknown")
                    logger.info(
                        "llm_usage",
                        model=model,
                        input_tokens=message.usage_metadata["input_tokens"],
                        output_tokens=message.usage_metadata["output_tokens"],
                    )
