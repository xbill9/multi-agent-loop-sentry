# multi-agent-loop-sentry

The ADK course creator from [multi-agent-loop](https://github.com/xbill9/multi-agent-loop) with Sentry Agent Tracing. A researcher, a judge and a content builder run as separate A2A services; an orchestrator loops research and judging up to three times, then builds a course. ADK 2.x, Gemini on Vertex AI, Cloud Run. Pinned to google-adk 2.16.1 and google-genai 3.9.0 or later.

Every request becomes one Sentry trace across all five services, with an `invoke_agent` span per agent run, a `chat` span per Gemini call (model, input and output tokens), and an `execute_tool` span per tool call.

## How the tracing works

| What | Where it comes from |
| --- | --- |
| Gemini calls (`gen_ai.chat`, model, tokens) | Sentry's google-genai integration, from `sentry_sdk.init` alone |
| Agent runs (`gen_ai.invoke_agent`) and tool calls (`gen_ai.execute_tool`) | `SentryPlugin` in [shared/sentry_tracing.py](shared/sentry_tracing.py), an ADK plugin |
| One trace across the A2A hops | Sentry's httpx and FastAPI integrations (`sentry-trace` and `baggage` headers) |
| Gemini's built-in `google_search` | the plugin builds an `execute_tool` span from the response's grounding metadata |
| Conversations | the plugin sets `gen_ai.conversation.id` to the trace id, which every service of one request shares |
| Versions | `release` is `adk-<version>_genai-<version>`, read from the installed packages at start-up |

[shared/adk_app.py](shared/adk_app.py) calls `sentry_tracing.init()` and adds the plugin to both runners the server builds: the ADK API server's (`extra_plugins`) and the A2A endpoint's. Without `SENTRY_DSN` nothing is sent.

## Run it locally

Needs Python 3.11 or later, gcloud with application default credentials (`gcloud auth application-default login`) and Vertex AI enabled in the project.

```bash
make install
echo 'https://<key>@<org>.ingest.us.sentry.io/<project>' > ~/sentry.dsn   # or export SENTRY_DSN
make run          # five services in the background, UI on http://localhost:8000
make ask          # send TOPIC=Curling and print what streams back
make down
```

## Deploy to Cloud Run

```bash
make deploy       # sentry-researcher, sentry-judge, sentry-content-builder, sentry-orchestrator, sentry-course-creator
make url
```

The `sentry-` prefix lets this deploy sit beside the original multi-agent-loop services in the same project. `PREFIX=` changes it.

## Changes from multi-agent-loop

- `shared/sentry_tracing.py`: `init()` and `SentryPlugin`.
- `shared/adk_app.py`, `app/main.py`: call `init()`, register the plugin.
- `authenticated_httpx.py`: no ID token for `localhost`. Off Google Cloud the token lookup first waits for a metadata server that is not there, once per client.
- `run_local.sh`, `ask.sh`, `Makefile`: background local run and a command-line client.
- `deploy.sh`: service-name prefix, Sentry settings on every service.

## License

Apache 2.0. The agents and web app come from Google's [Building a Multi-Agent System](https://codelabs.developers.google.com/codelabs/production-ready-ai-roadshow/1-building-a-multi-agent-system/building-a-multi-agent-system) codelab by way of [multi-agent-loop](https://github.com/xbill9/multi-agent-loop).
