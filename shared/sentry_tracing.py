"""Sentry Agent Tracing for the ADK services.

Two pieces:

* init(): sentry_sdk.init from SENTRY_DSN. Sentry's google-genai integration then
  records every Gemini call ADK makes as a gen_ai.chat span with model and tokens,
  and its httpx and FastAPI integrations carry the trace across the A2A hops.
* SentryPlugin: an ADK plugin that adds the spans Sentry's Agents views read and
  that no integration records for ADK: gen_ai.invoke_agent per agent run and
  gen_ai.execute_tool per tool call. Gemini's built-in google_search runs inside
  the model call, so it gets an execute_tool span built from the response's
  grounding metadata (the queries and the sources), with no duration of its own.
  The conversation id is the trace id: every service of one request shares it,
  where each service's own ADK session id would split a request four ways.

Every event and span carries release "adk-<version>_genai-<version>", read from
the installed packages, so each trace records which versions produced it.

Without SENTRY_DSN, init() does nothing and the plugin records nothing.
"""

import json
import os
from importlib import metadata

import sentry_sdk

try:  # The web app imports init() only and does not install ADK.
    from google.adk.plugins.base_plugin import BasePlugin
except ImportError:
    BasePlugin = object

MAX_ATTR = 4000  # characters kept of a tool argument or result


def _version(package: str) -> str:
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return "none"


def release() -> str:
    """The installed google-adk and google-genai versions, read at start-up."""
    return f"adk-{_version('google-adk')}_genai-{_version('google-genai')}"


def init(service: str) -> bool:
    dsn = os.environ.get("SENTRY_DSN")
    if not dsn:
        return False
    sentry_sdk.init(
        dsn=dsn,
        environment=os.environ.get("SENTRY_ENVIRONMENT", "local"),
        server_name=service,
        release=release(),
        traces_sample_rate=1.0,
    )
    sentry_sdk.set_tag("service", service)
    return True


def _json(value) -> str:
    return json.dumps(value, default=str)[:MAX_ATTR]


class SentryPlugin(BasePlugin):
    def __init__(self, name: str = "sentry"):
        super().__init__(name=name)
        self._spans = {}

    def _start(self, key, name, attributes):
        if sentry_sdk.is_initialized():
            self._spans[key] = sentry_sdk.start_span(name=name, attributes=attributes)

    def _end(self, key, error=None):
        span = self._spans.pop(key, None)
        if span is None:
            return
        if error is not None:
            span.status = "error"
            span.set_attribute("error.type", type(error).__name__)
        span.end()

    async def before_agent_callback(self, *, agent, callback_context):
        traceparent = sentry_sdk.get_traceparent()
        sentry_sdk.ai.set_conversation_id(traceparent.split("-")[0] if traceparent else callback_context.session.id)
        attributes = {
            "sentry.op": "gen_ai.invoke_agent",
            "gen_ai.operation.name": "invoke_agent",
            "gen_ai.agent.name": agent.name,
        }
        model = getattr(agent, "model", None)
        if isinstance(model, str) and model:
            attributes["gen_ai.request.model"] = model
        self._start(("agent", callback_context.invocation_id, agent.name), f"invoke_agent {agent.name}", attributes)

    async def after_agent_callback(self, *, agent, callback_context):
        self._end(("agent", callback_context.invocation_id, agent.name))

    async def before_tool_callback(self, *, tool, tool_args, tool_context):
        self._start(
            ("tool", tool_context.function_call_id),
            f"execute_tool {tool.name}",
            {
                "sentry.op": "gen_ai.execute_tool",
                "gen_ai.operation.name": "execute_tool",
                "gen_ai.tool.name": tool.name,
                "gen_ai.tool.description": tool.description or "",
                "gen_ai.tool.call.arguments": _json(tool_args),
            },
        )

    async def after_tool_callback(self, *, tool, tool_args, tool_context, result):
        span = self._spans.get(("tool", tool_context.function_call_id))
        if span is not None:
            span.set_attribute("gen_ai.tool.call.result", _json(result))
        self._end(("tool", tool_context.function_call_id))

    async def on_tool_error_callback(self, *, tool, tool_args, tool_context, error):
        self._end(("tool", tool_context.function_call_id), error)

    async def after_model_callback(self, *, callback_context, llm_response):
        grounding = llm_response.grounding_metadata
        if not sentry_sdk.is_initialized() or llm_response.partial or not grounding or not grounding.web_search_queries:
            return None
        sources = [
            {"title": chunk.web.title, "domain": chunk.web.domain}
            for chunk in grounding.grounding_chunks or []
            if chunk.web
        ]
        span = sentry_sdk.start_span(
            name="execute_tool google_search",
            attributes={
                "sentry.op": "gen_ai.execute_tool",
                "gen_ai.operation.name": "execute_tool",
                "gen_ai.tool.name": "google_search",
                "gen_ai.tool.description": "Gemini built-in Google Search grounding, run inside the model call",
                "gen_ai.tool.call.arguments": _json({"queries": grounding.web_search_queries}),
                "gen_ai.tool.call.result": _json(sources),
            },
        )
        span.end()
        return None
