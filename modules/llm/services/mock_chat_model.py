"""A chat model that answers from a function, so runs need no API key and repeat exactly."""

import time
from collections.abc import Callable, Sequence

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import BaseModel, TypeAdapter, ValidationError

from modules.llm.errors import InvalidSchema, UnsupportedOption

type Responder = Callable[[Sequence[BaseMessage]], str]

# Reads any JSON value, typed as object rather than the Any `json.loads` returns.
_JSON = TypeAdapter(object)


def _words(text: str) -> int:
    """Count words, which stand in for tokens so the counts are the same on every run."""
    return len(text.split())


class MockChatModel(BaseChatModel):
    """A LangChain chat model that asks its responder for every answer.

    It knows nothing about any workflow: a manager passes the responder that holds its rules.
    """

    responder: Responder
    delay_s: float = 0.0
    sleep: Callable[[float], None] = time.sleep

    @property
    def _llm_type(self) -> str:
        """Name the model kind, as LangChain asks every chat model to."""
        return "mock"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: object,
    ) -> ChatResult:
        """Wait for the delay, then answer with the responder's text and word-count usage."""
        if self.delay_s:
            self.sleep(self.delay_s)
        text = self.responder(messages)
        input_tokens = sum(_words(message.text) for message in messages)
        output_tokens = _words(text)
        message = AIMessage(
            text,
            usage_metadata={
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "total_tokens": input_tokens + output_tokens,
            },
            response_metadata={"model_name": "mock"},
        )
        return ChatResult(generations=[ChatGeneration(message=message)])

    def with_structured_output(
        self,
        schema: dict[str, object] | type,
        *,
        include_raw: bool = False,
        **kwargs: object,
    ) -> Runnable[LanguageModelInput, dict[str, object] | BaseModel]:
        """Parse the responder's text as JSON into a pydantic schema.

        Text that is not JSON raises `OutputParserException`, the nearest thing to a real model
        that makes no tool call. JSON that does not fit raises pydantic's `ValidationError`, as
        a real model's structured output does, so a caller handles both models the same way.
        """
        options = (*(["include_raw"] if include_raw else []), *sorted(kwargs))
        if options:
            raise UnsupportedOption(options)
        if not (isinstance(schema, type) and issubclass(schema, BaseModel)):
            raise InvalidSchema
        pydantic_schema = schema

        def parse(message: BaseMessage) -> BaseModel:
            """Read the reply's text as JSON, then validate it against the schema."""
            try:
                data = _JSON.validate_json(message.text)
            except ValidationError as error:
                raise OutputParserException(
                    f"the reply is not JSON: {error}", llm_output=message.text
                ) from error
            return pydantic_schema.model_validate(data)

        return self | RunnableLambda(parse)
