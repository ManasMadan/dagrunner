# modules/llm

This module builds the chat model a manager's nodes call. `build_chat_model(mode, model,
responder, delay_s)` picks one of two factories, and both attach `UsageLogger`, so every call
writes one log line whichever model answered.

- `LLM_MODE=mock`, the default: `MockChatModel` asks a responder function for every answer. It
  knows nothing about any workflow; a manager passes the responder that holds its own rules
  (the triage keyword rules live in `managers/ticket_triage`). Token counts are word counts, so
  a run logs the same numbers every time. `MOCK_LLM_DELAY_S` makes each call wait, which gives
  the failure tests time to kill a worker mid-node; at 0 it does not sleep at all.
  `with_structured_output(schema)` takes a pydantic model class and parses the responder's text
  as JSON into it. Text that is not JSON raises LangChain's `OutputParserException`, the nearest
  thing to a real model that makes no tool call; JSON that does not fit raises pydantic's
  `ValidationError`. The mock does not cover `include_raw`, a `method` or other
  structured-output options, nor a dict schema; it raises `UnsupportedOption` or
  `InvalidSchema`, both permanent, rather than ignore them. A responder that answers with an
  `AIMessage` instead of text gives the model's tool calls too, and `bind_tools(tools)` binds
  the tools in OpenAI form as a real model does; the responder decides the calls, so the mock
  ignores the bound tools, and it refuses a `tool_choice` or any other option the same way.
- `LLM_MODE=real`: `init_chat_model(LLM_MODEL)`, with the model written as `provider:model`,
  for example `anthropic:claude-fable-5-2`. `langchain-anthropic` is installed; another provider
  needs its LangChain package added. The provider reads its own API key from the environment
  (`ANTHROPIC_API_KEY`). I have not run real mode against a live API; the tests only check that
  the client is built, which makes no request. Settings refuse real mode without a model, and
  `RealChatModelFactory` raises `LlmNotConfigured`, a permanent error, for a caller that skips
  them.

A caller of structured output catches `(ValidationError, OutputParserException)`, whichever mode
it runs in. With Anthropic, structured output goes through a tool call, and `claude-fable-5-2`
does not take a forced `tool_choice`, so the model may answer without calling the tool and the
reply then fails to parse.

`UsageLogger` is a LangChain callback, built on the telemetry module's `Metrics`. When a call
ends it writes an `llm_usage` line with `model`, `input_tokens` and `output_tokens`, and counts
the call and its tokens on `dagrunner.llm.calls` and `dagrunner.llm.tokens`. It takes the run
ID and node from the bound log context rather than as arguments, so the worker binds them once
per node.

| Name | Where |
| --- | --- |
| `MockChatModel`, `Responder` | `services/mock_chat_model.py` |
| `MockChatModelFactory`, `RealChatModelFactory` | `services/mock_chat_model_factory.py`, `services/real_chat_model_factory.py` |
| `build_chat_model` | `services/build_chat_model.py` |
| `UsageLogger` | `services/usage_logger.py` |
| `ChatModelFactory` | `protocols/chat_model_factory_protocol.py` |
| `LlmError`, `LlmNotConfigured`, `UnsupportedOption`, `InvalidSchema` | `errors/`, and importable from `modules.llm` |

Everything but the errors names LangChain's types, so it is imported by its file path; importing
`modules.llm` loads no LangChain. The module imports only `core`.

Another provider, or a fallback list, plugs in as another `ChatModelFactory`. `MockChatModel`
and `UsageLogger` have no protocols of their own: their interfaces are LangChain's
`BaseChatModel` and `BaseCallbackHandler`.
