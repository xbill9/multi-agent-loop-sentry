---
title: "Tracing a Four-Agent ADK Course Creator Across Cloud Run With Sentry"
published: false
description: "A Google ADK researcher, judge, content builder and orchestrator talk over A2A on Cloud Run. Sentry Agent Tracing shows every model call, token and dollar in one trace, and the traces showed what to fix."
tags: devchallenge, sentrychallenge, adk, ai
cover_image: https://raw.githubusercontent.com/xbill9/multi-agent-loop-sentry/main/article/devto-cover.ad6f888c.jpg
---

*This is a submission for the [Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02)*

This article traces a multi-agent system built with Google's Agent Development Kit (ADK) through Sentry Agent Tracing. Four agents research a topic, judge the research and write a course, each one its own Cloud Run service, and every request becomes one Sentry trace across all of them.

https://github.com/xbill9/multi-agent-loop-sentry

**Sentry has no ADK integration, so one ADK plugin supplies the agent and tool spans, and Sentry's own Gemini, httpx and FastAPI integrations supply the rest.** The traces then showed where the time and the money went: a wait of 12,680 to 12,817 ms on every local hop, conversations split four ways, a search tool that never appeared as a tool call, and a second judge round that costs 30.7 to 40.5% of a run. Every figure below comes from runs on google-adk 2.16.1 and google-genai 3.9.0, and every span records those versions itself.

---

## What I Built

The agent is the course creator from Google's Production-Ready AI Roadshow codelab, updated for ADK 2.x: type a topic, get a structured course.

| Service | Built with | Role |
| :--- | :--- | :--- |
| Researcher | ADK `Agent` with `google_search` | Gathers information on the topic |
| Judge | ADK `Agent` with `output_schema` | Returns `pass` or `fail` and feedback |
| Content builder | ADK `Agent` | Writes the course from approved research |
| Orchestrator | `SequentialAgent`, `LoopAgent`, `RemoteA2aAgent` | Loops researcher and judge up to three times, then calls the content builder |
| Course creator | FastAPI web app | Streams progress and shows the course |

It is for anyone who wants a first course on a subject in under a minute and a half. Every agent runs `gemini-3-flash-preview` on Vertex AI. The orchestrator reaches the other three over A2A, so one click in the browser crosses five services.

---

## Demo

The app is live on Cloud Run, with no login:

https://sentry-course-creator-wgcq55zbfq-uc.a.run.app

The demo video is one run on Cloud Run, from typing "Watercolor painting for beginners" to the finished course and its trace in Sentry: the waterfall across the five services, the content builder's model call with its tokens, and the researcher's `google_search` call with its queries. Frames were captured every few seconds, so it plays faster than the run. The client IP in the trace header is hidden.

![Demo: a course built on Cloud Run, then its trace in Sentry's waterfall and Agent Activity views](https://raw.githubusercontent.com/xbill9/multi-agent-loop-sentry/main/docs/video/course-creator-sentry-demo.gif)

The same recording as MP4: https://github.com/xbill9/multi-agent-loop-sentry/blob/main/docs/video/course-creator-sentry-demo.mp4

Type a topic and press **Start Building**. The progress card steps through Researching, Fact-Checking and Writing:

![The course creator on Cloud Run while the agents work on "Knife sharpening basics"](https://raw.githubusercontent.com/xbill9/multi-agent-loop-sentry/main/docs/img/ui-building.jpg)

Then the course opens with its table of contents:

![The finished course, "Home Espresso Mastery: From Novice to Barista", served from Cloud Run](https://raw.githubusercontent.com/xbill9/multi-agent-loop-sentry/main/docs/img/ui-course.jpg)

A course takes 32.4 to 40.6 seconds when the judge passes the research on the first round, and 48.7 to 75.2 seconds when it asks for a second.

---

## Code

https://github.com/xbill9/multi-agent-loop-sentry

The repository starts from the updated codelab (https://github.com/xbill9/multi-agent-loop). Everything Sentry-specific is in `shared/sentry_tracing.py`, the localhost change in `shared/authenticated_httpx.py`, and the deploy flags in `deploy.sh`. `make run` starts all five services locally, `make ask` sends one topic, and `make deploy` builds the five Cloud Run services. Every service pins google-adk 2.16.1 and google-genai 3.9.0 or later.

---

## How I Traced My Agent with Sentry

#### Step 1 — Initialise the Sentry SDK in Every Service

Each service calls one `init()` at startup. The DSN comes from `SENTRY_DSN`, the service name goes in `server_name`, and `release` is built from the installed package versions, so every span says which container produced it and on which versions:

```python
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
```

Every agent service, local and on Cloud Run, reports `adk-2.16.1_genai-3.9.0`; the web app's Cloud Run image, which has no ADK, reports `adk-none_genai-3.9.0`. With `init()` alone, Sentry Python SDK 3.1.0 turns on three integrations:

- **google-genai** records every Gemini call as a `gen_ai.chat` span with the model, input and output tokens, and Sentry's cost estimate.
- **httpx** puts the `sentry-trace` and `baggage` headers on every outgoing request, including the A2A calls between agents.
- **FastAPI** reads those headers on the way in, so the remote agent's spans join the caller's trace.

That gives one trace per request across five services. Agents and tools need more: Sentry has integrations for OpenAI Agents and Pydantic AI, and none for ADK.

#### Step 2 — Add the Agent and Tool Spans With an ADK Plugin

ADK plugins get a callback before and after every agent run and every tool call, in every agent of the app. `SentryPlugin` opens a span in the `before_` callback and closes it in the `after_` one, with the attribute names Sentry's Agents views read:

```python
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
```

Tool calls get `gen_ai.execute_tool` spans with `gen_ai.tool.name`, the arguments and the result, and a tool that raises gets `status = "error"`. The Bonus section covers the conversation id and the search tool.

The plugin goes in two places: ADK's FastAPI app takes it as an extra plugin, and the A2A routes each agent serves get it on their own `Runner`:

```python
import sentry_tracing
if sentry_tracing.init(os.environ.get("K_SERVICE") or os.path.basename(agents_dir)):
    extra_plugins = [*(extra_plugins or []), "sentry_tracing.SentryPlugin"]
```

#### Step 3 — Deploy With the DSN

`deploy.sh` passes the DSN and an environment name to each of the five services:

```bash
--set-env-vars SENTRY_DSN="${SENTRY_DSN}",SENTRY_ENVIRONMENT=cloudrun \
--no-cpu-throttling \
```

`--no-cpu-throttling` switches the service to instance-based billing. Under Cloud Run's default, request-based billing, the CPU is cut back once the response is sent, and background threads stay suspended until the next request reaches that instance; with the flag the CPU stays allocated for the instance's whole life, and the instance is billed for it ([Cloud Run billing settings](https://docs.cloud.google.com/run/docs/configuring/billing-settings)). The Sentry SDK sends spans from a background thread, so the flag lets a request's last spans go out after the response. How many spans this app loses without it is untested here.

#### Where Each Signal Shows Up

| Signal | Comes from | Sentry view |
| :--- | :--- | :--- |
| Model calls, tokens, cost | google-genai integration (`gen_ai.chat`) | Agents → LLM Calls; trace → Agent Activity |
| Agent runs | `SentryPlugin` (`gen_ai.invoke_agent`) | Agents → Agent Runs |
| Tool calls | `SentryPlugin` (`gen_ai.execute_tool`) | Agents → Tool Calls |
| One request across five services | httpx and FastAPI integrations | Traces → waterfall |
| Conversations | `gen_ai.conversation.id` set by the plugin | Agents → Conversations |
| Package versions | `release` set by `init()` | every span, trace header |

---

## What the Traces Showed

#### How the Agent Performs

Six runs on Cloud Run, two from the browser and four from the command line. Tokens and cost are summed over each trace's `gen_ai.chat` spans:

| Topic | Judge rounds | Model calls | Tokens in / out | Cost | Total time |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Curling | 1 | 3 | 2,607 / 4,410 | $0.014534 | 32.4 s |
| Intro to birdwatching | 1 | 3 | 2,880 / 4,315 | $0.014385 | 35.2 s |
| Knife sharpening basics | 1 | 3 | 3,468 / 4,423 | $0.015003 | 40.6 s |
| Sourdough bread baking | 2 | 5 | 8,285 / 6,725 | $0.024317 | 48.7 s |
| Home espresso for beginners | 2 | 5 | 10,213 / 9,051 | $0.032259 | 74.3 s |
| Beekeeping for beginners | 2 | 5 | 8,841 / 9,930 | $0.034211 | 75.2 s |

A course costs $0.014385 to $0.034211. Almost all the time is model time: in the three one-round runs the Gemini calls add up to 99.0 to 99.2% of the request.

The researcher's first call sends 102 to 110 input tokens and gets 1,290 to 2,132 back. The judge and content builder each read the research, so their input is 1,220 tokens or more on every run, and it grows with every judge round.

#### What Went Wrong, and How Each One Was Fixed

**1. Every local hop waited more than 12 seconds before it started.** The same Curling topic ran locally twice: once with the HTTP client fetching a Google ID token for every remote service, and once with the change below. With the token fetch, each orchestrator span for a remote agent was 12,680 to 12,817 ms longer than that agent's own span, and the gap sits on the first request to each service:

![Local trace before the change: GET /list-apps takes 12.89 s on the client and 0.81 ms on the server, and the researcher's agent card 12.59 s against 1.12 ms](https://raw.githubusercontent.com/xbill9/multi-agent-loop-sentry/main/docs/img/local-before-trace-idtoken-wait.jpg)

| Hop | With the token fetch | Without |
| :--- | :---: | :---: |
| Web app → orchestrator `/list-apps`, client | 12,886.92 ms | 3.14 ms |
| Orchestrator → agent card fetches | 12,591 to 12,785 ms | 3 to 4 ms |
| Orchestrator's span minus the agent's own span | 12,680 to 12,817 ms | 35 to 275 ms |

Off Google Cloud, the auth library first waits for a metadata server that is not there:

```python
t = time.time()
try:
    fetch_id_token_credentials("https://sentry-researcher-289270257791.us-central1.run.app", request=Request())
except Exception as e:
    print(type(e).__name__)
print(f"fetch_id_token_credentials: {time.time()-t:.2f} s")
```

```plaintext
# env: google-auth 2.63.5; google-adk 2.16.1; google-genai 3.9.0; sentry-sdk 3.1.0
2026-12-11T22:37:28Z workstation, off Google Cloud
DefaultCredentialsError
fetch_id_token_credentials: 12.09 s
```

A service on `localhost` needs no token, so the client skips it there:

```python
host = urlparse(remote_service_url).hostname
local = host in ("localhost", "127.0.0.1", "::1")
return httpx.AsyncClient(
    auth=None if local else _IdentityTokenAuth(remote_service_url),
```

On Cloud Run the token comes from the metadata server, whose calls took 1.42 to 21.64 ms in the espresso trace, and the orchestrator's spans run 64 to 370 ms longer than the agents' own.

**2. A second judge round takes 30.7 to 40.5% of a run's cost.** When the judge returns `fail`, the loop runs the researcher and the judge again, and the content builder then reads the longer research. Five of the nine runs needed a second round, a 95% Wilson interval of 26.67 to 81.12% for how often it happens:

- The second round cost $0.008144 to $0.013859, 30.7 to 40.5% of its run
- The content builder read 1,285 to 1,717 input tokens after one round, and 2,822 to 3,604 after two

The Agent Activity view shows the loop call by call, with the search queries of each round:

![Agent Activity for the beekeeping trace on Cloud Run: researcher with google_search, judge, escalation check, then researcher and judge again](https://raw.githubusercontent.com/xbill9/multi-agent-loop-sentry/main/docs/img/cloudrun-beekeeping-agent-activity.jpg)

**3. The first course after a quiet half hour took 79.5 seconds, and half of that was services starting.** Cloud Run scales an idle service to zero. One "Pour-over coffee basics" request went out after 30 minutes with no run. A page fetch at 23:17:00 had already started the web app and the researcher, so the orchestrator, judge and content builder started cold. Each one shows up where it is first called: the caller's GET runs for seconds while the service's own span takes 39.6 to 60.5 ms.

![Cold trace on Cloud Run: the web app's GET /list-apps to the orchestrator takes 11.57 s, the orchestrator's own GET /list-apps 60.52 ms](https://raw.githubusercontent.com/xbill9/multi-agent-loop-sentry/main/docs/img/cloudrun-cold-orchestrator-wait.jpg)

| First call | Caller waited |
| :--- | :---: |
| Web app → orchestrator `/list-apps` | 11.5 s |
| Orchestrator → researcher agent card (already running) | 74.9 ms |
| Orchestrator → judge agent card | 12.4 s |
| Orchestrator → content builder agent card | 15.3 s |

The pipeline calls the agents one after another, so each starts only when the step before it is done and the waits add up: 39.36 s in all, 49.5% of the run. The other 40.18 s match the slowest one-round run. Cloud Run's logs record the three instances passing their startup check at 23:20:49, 23:21:19 and 23:21:44, in step with the three waits.

![Cold trace, content builder: the orchestrator's GET for the agent card takes 15.40 s and the content builder's own span 52.39 ms](https://raw.githubusercontent.com/xbill9/multi-agent-loop-sentry/main/docs/img/cloudrun-cold-content-builder-wait.jpg)

`--min-instances 1` keeps one instance of each service running, billed while idle. This deployment stays at zero, so the first course after a quiet period takes about this long; the effect of the setting is untested here. The trace is archived in `article/evidence/sentry-spans-cold.psv` and the Cloud Run log lines in `article/evidence/cold-start-logs.txt`.

---

## Traces and Screenshots

The Agents dashboard for the six Cloud Run runs: 24 LLM calls, all on `gemini-3-flash-preview`, 75,148 tokens, and 9 `google_search` tool calls:

![Sentry AI Agents dashboard, environment cloudrun: LLM Calls 24, Tokens Used 75,148, Tool Calls 9 google_search](https://raw.githubusercontent.com/xbill9/multi-agent-loop-sentry/main/docs/img/cloudrun-agents-dashboard.jpg)

Its trace table gives each run's LLM calls, tool calls, tokens and cost:

![Sentry traces table for the six Cloud Run runs with root duration, LLM calls, tool calls, tokens and cost](https://raw.githubusercontent.com/xbill9/multi-agent-loop-sentry/main/docs/img/cloudrun-agents-traces.jpg)

The beekeeping trace, one request across all five services, with the `google_search` span under the researcher:

![The beekeeping trace on Cloud Run: web app, orchestrator, researcher with its Gemini call and google_search span, then the judge](https://raw.githubusercontent.com/xbill9/multi-agent-loop-sentry/main/docs/img/cloudrun-beekeeping-trace.jpg)

The figures in this article come from Sentry's span query, the same data the Explore views use. All 463 spans of the nine traces are archived in `article/evidence/sentry-spans.psv`, and `article/analyze_spans.py` computes every sum and range from them:

```plaintext
CLOUD RUN totals: model_calls 24 tokens_in 36294 tokens_out 38854 cost_usd 0.134709
```

---

## Bonus

#### Conversations: One Request Showed Up as Four

With the ADK session id as the conversation id, one Curling request listed four conversations. Each service runs its own ADK session, so the orchestrator, researcher, judge and content builder each report a different id:

![Sentry Conversations for the run with session ids: one Curling request listed as four conversations](https://raw.githubusercontent.com/xbill9/multi-agent-loop-sentry/main/docs/img/local-before-conversations.jpg)

Every service already shares the trace id, which Sentry's headers carry across each A2A hop, so the plugin uses it as the conversation id. All eight runs with the change report one id across the four services, equal to the trace id, and each course is one conversation:

![Sentry Conversations on Cloud Run: six courses, six conversations, each with google_search](https://raw.githubusercontent.com/xbill9/multi-agent-loop-sentry/main/docs/img/cloudrun-conversations.jpg)

The web app starts a new ADK session for every course, so for this app one trace and one conversation are the same thing. A chat app with many turns per session would want the orchestrator's session id passed along instead.

#### Tool Calls: The Search Tool Never Appeared

The researcher has one tool, `google_search`, and with tool callbacks alone the Tool Calls panel has no data:

![Sentry AI Agents dashboard for the run without the search span: LLM Calls 5, Tool Calls no data to plot](https://raw.githubusercontent.com/xbill9/multi-agent-loop-sentry/main/docs/img/local-before-agents-dashboard.jpg)

ADK hands `google_search` to Gemini as built-in grounding: the search runs inside the model call on Google's side, so no tool callback fires on ours. The search does leave a record. Gemini returns the queries it ran and the pages it used as `grounding_metadata` on the response, and ADK's `after_model_callback` sees it. The plugin turns that into an `execute_tool google_search` span:

```python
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
```

The eight runs with the change have 11 search spans for 12 researcher calls: the plugin records a search only when the response lists its queries, and one second-round call in the composting run listed none. On the knife-sharpening run the span's arguments start with "knife sharpening basics course outline" and "whetstone sharpening techniques step by step", and the result holds the source sites. The span has no duration of its own, because the search time is inside the model call's span.

#### Wasted Tokens: The Second Judge Round

The second round's research replaces the first round's, so the first round's tokens buy only the judge's feedback: 30.7 to 40.5% of a run, in five runs of nine. A sharper researcher prompt, or the judge's checklist given to the researcher up front, are the obvious next tests.

---

🔎 Tip: Sentry's Explore views run on a span query API, and the browser session that shows the dashboard can call it from the page with `fetch('/api/0/organizations/<org>/events/?dataset=spans&field=sum(gen_ai.cost.total_tokens)&field=trace&query=span.op:gen_ai.chat')`. Adding `release:<release>` to the query keeps the figures to one set of package versions.

---

## Compare and Contrast: Sentry and Google Cloud's Own Tracing

The Cloud Run images also run with `--trace_to_cloud`, so the same requests go to Cloud Trace through ADK's OpenTelemetry export. The comparison below is from Google's documentation; the Cloud Trace side was not measured for this article.

| | Sentry Agent Tracing | Google Cloud |
| :--- | :--- | :--- |
| Span waterfall across services | 🥇 One trace across all five services | 🥇 Cloud Trace, through ADK's OpenTelemetry export |
| Dollar cost per call and per run | 🥇 Built in, per model | Token counts on the Agent Engine dashboards; no dollar view found in the docs |
| Conversations view | 🥇 Built in, keyed on `gen_ai.conversation.id` | Agent Engine session view |
| Works for agents outside Google Cloud | 🥇 Same SDK anywhere | Agent Engine for its own runtime; Agent Gateway covers agents outside Google Cloud for security and governance |
| ADK support | Plugin needed for agents and tools | 🥇 Built into ADK |

---

## So, Which One?

For an ADK agent on Cloud Run, Sentry adds the views Cloud Trace leaves out: dollars per call, per run and per conversation, and one place for agents running anywhere. The price is the plugin, since ADK's agent and tool callbacks are the only way in. Cloud Trace keeps running alongside it.

---

## Summary

The goal of this article was to trace a four-agent ADK system on Cloud Run with Sentry Agent Tracing and use the traces to find what to fix. The key to the solution was one ADK plugin for agent and tool spans, on top of Sentry's Gemini, httpx and FastAPI integrations, which carry the trace across every A2A hop. The results were:

- 🟢 One Sentry trace per course across five services, with every Gemini call's model, tokens and cost, and the package versions in `release`
- 🟢 A course costs $0.014385 to $0.034211 and takes 32.4 to 40.6 seconds for one judge round
- 🟢 Local A2A hops lost 12,680 to 12,817 ms each to an ID-token lookup; skipping it on `localhost` cut that to 275 ms or less
- 🟢 One conversation per course, using the trace id, where ADK sessions gave four
- 🟢 Gemini's built-in `google_search` shows up in Tool Calls with its real queries
- ⚠️ A second judge round costs 30.7 to 40.5% of a run and happened in five runs of nine
- ⚠️ The first course after 30 idle minutes took 79.5 seconds, 39.36 of them waiting for three services to start
- ❌ Sentry has no ADK integration; agent and tool spans need the plugin

The runs used one Google Cloud project in `us-central1`, five Cloud Run services and one workstation, with `gemini-3-flash-preview` on Vertex AI, google-adk 2.16.1, google-genai 3.9.0 and sentry-sdk 3.1.0, as each span's `release` and SDK version record. The Cloud Run images run CPython 3.12.16 and the workstation CPython 3.14.7. Each topic ran once: six runs on Cloud Run and three locally, plus the cold-start run on Cloud Run, kept apart from the nine, so the figures are single runs, not averages; `article/evidence/stat_audit.json` holds the interval and the exact tests behind each comparison. Costs are Sentry's estimates from its model price table.

The strategy for tracing a multi-agent ADK system on Cloud Run with Sentry was validated with an incremental step by step approach.

---

#### References

- Repository: https://github.com/xbill9/multi-agent-loop-sentry
- Live app: https://sentry-course-creator-wgcq55zbfq-uc.a.run.app
- ADK 2.x version of the codelab this builds on: https://github.com/xbill9/multi-agent-loop
- Original codelab: https://codelabs.developers.google.com/codelabs/production-ready-ai-roadshow/1-building-a-multi-agent-system/building-a-multi-agent-system
- Sentry AI Agents getting started: https://docs.sentry.io/product/agents/getting-started/
- Sentry agent tracing key terms: https://docs.sentry.io/concepts/key-terms/agent-tracing/
- Sentry Python SDK: https://github.com/getsentry/sentry-python
- Agent Development Kit: https://github.com/google/adk-python
- Cloud Run billing settings and CPU allocation: https://docs.cloud.google.com/run/docs/configuring/billing-settings
