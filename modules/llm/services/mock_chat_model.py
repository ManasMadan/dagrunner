"""A chat model that answers from a function, so runs need no API key and repeat exactly."""

import time
from collections.abc import Callable, Sequence

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from langchain_core.tools import BaseTool
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import BaseModel, TypeAdapter, ValidationError

from modules.llm.errors import InvalidSchema, UnsupportedOption

# A responder answers with text, or with an `AIMessage` when the answer carries tool calls.
type Responder = Callable[[Sequence[BaseMessage]], str | AIMessage]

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
        """Wait for the delay, then answer with the responder's text, its tool calls if it made
        any, and word-count usage.

        A `tools` option from `bind_tools` is ignored: the responder holds the rules.
        """
        if self.delay_s:
            self.sleep(self.delay_s)
        answer = self.responder(messages)
        text, tool_calls = (
            (answer.text, answer.tool_calls) if isinstance(answer, AIMessage) else (answer, [])
        )
        input_tokens = sum(_words(message.text) for message in messages)
        output_tokens = _words(text)
        message = AIMessage(
            text,
            tool_calls=tool_calls,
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

    def bind_tools(
        self,
        tools: Sequence[dict[str, object] | type | Callable[..., object] | BaseTool],
        *,
        tool_choice: str | None = None,
        **kwargs: object,
    ) -> Runnable[LanguageModelInput, AIMessage]:
        """Bind the tools in the form a real model sends them; the responder decides the calls.

        A tool choice or any other option raises `UnsupportedOption`, as in
        `with_structured_output`, since the mock would only ignore it.
        """
        options = (*(["tool_choice"] if tool_choice is not None else []), *sorted(kwargs))
        if options:
            raise UnsupportedOption(options)
        return self.bind(tools=[convert_to_openai_tool(tool) for tool in tools])
