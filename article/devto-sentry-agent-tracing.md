---
title: "Tracing a Four-Agent ADK Course Creator Across Cloud Run With Sentry"
published: false
description: "A Google ADK researcher, judge, content builder and orchestrator talk over A2A on Cloud Run. Sentry Agent Tracing shows every model call, token and dollar in one trace, and the traces led to four fixes."
tags: devchallenge, sentrychallenge, adk, ai
cover_image: https://raw.githubusercontent.com/xbill9/multi-agent-loop-sentry/main/article/devto-cover.ad6f888c.jpg
---

*This is a submission for the [Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02)*

This article traces a multi-agent system built with Google's Agent Development Kit (ADK) through Sentry Agent Tracing. Four agents research a topic, judge the research and write a course, each one its own Cloud Run service, and every request becomes one Sentry trace across all of them.

https://github.com/xbill9/multi-agent-loop-sentry

**Sentry has no ADK integration, so one ADK plugin supplies the agent and tool spans, and Sentry's own Gemini, httpx and FastAPI integrations supply the rest.** The traces then showed where the time and the money went: a 13-second wait on every local hop, cold starts worth up to 18.8 seconds per agent, a second judge round that costs 30 to 44% of a run, conversations split four ways, and a search tool that never appeared as a tool call. Each one is fixed or measured below.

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

It is for anyone who wants a first course on a subject in about a minute. Every agent runs `gemini-3-flash-preview` on Vertex AI. The orchestrator reaches the other three over A2A, so one click in the browser crosses five services.

---

## Demo

The app is live on Cloud Run, with no login:

https://sentry-course-creator-wgcq55zbfq-uc.a.run.app

Type a topic and press **Start Building**. The progress card steps through Researching, Fact-Checking and Writing:

![The course creator on Cloud Run while the agents work on "Home espresso for beginners"](https://raw.githubusercontent.com/xbill9/multi-agent-loop-sentry/main/docs/img/ui-building.jpg)

Then the course opens with its table of contents:

![The finished course, "Mastering Home Espresso", served from Cloud Run](https://raw.githubusercontent.com/xbill9/multi-agent-loop-sentry/main/docs/img/ui-course.jpg)

The services scale to zero when idle, so the first request after a quiet spell takes about two minutes while the containers start. Later requests take 37 to 49 seconds for one judge round.

---

## Code

https://github.com/xbill9/multi-agent-loop-sentry

The repository starts from the updated codelab (https://github.com/xbill9/multi-agent-loop). Everything Sentry-specific is in `shared/sentry_tracing.py`, the localhost change in `shared/authenticated_httpx.py`, and the deploy flags in `deploy.sh`. `make run` starts all five services locally, `make ask` sends one topic, and `make deploy` builds the five Cloud Run services.

---

## How I Traced My Agent with Sentry

#### Step 1 — Initialise the Sentry SDK in Every Service

Each service calls one `init()` at startup. The DSN comes from `SENTRY_DSN`, and the service name goes in `server_name`, so every span says which container produced it:

```python
def init(service: str) -> bool:
    dsn = os.environ.get("SENTRY_DSN")
    if not dsn:
        return False
    sentry_sdk.init(
        dsn=dsn,
        environment=os.environ.get("SENTRY_ENVIRONMENT", "local"),
        server_name=service,
        traces_sample_rate=1.0,
    )
    sentry_sdk.set_tag("service", service)
    return True
```

With that alone, Sentry Python SDK 3.1.0 turns on three integrations:

- **google-genai** records every Gemini call as a `gen_ai.chat` span with the model, input and output tokens, and Sentry's cost estimate. It wraps `generate_content` and `generate_content_stream`, sync and async, which covers the async client ADK uses.
- **httpx** puts the `sentry-trace` and `baggage` headers on every outgoing request, including the A2A calls between agents.
- **FastAPI** reads those headers on the way in, so the remote agent's spans join the caller's trace.

That gives one trace per request across five services. It does not give agents or tools: Sentry has integrations for OpenAI Agents and Pydantic AI, and none for ADK.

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

Tool calls get `gen_ai.execute_tool` spans with `gen_ai.tool.name`, the arguments and the result, and a tool that raises gets `status = "error"`. Steps 3 and 4 below cover the conversation id and the search tool.

The plugin goes in two places: ADK's FastAPI app takes it as an extra plugin, and the A2A routes each agent serves get it on their own `Runner`:

```python
import sentry_tracing
if sentry_tracing.init(os.environ.get("K_SERVICE") or os.path.basename(agents_dir)):
    extra_plugins = [*(extra_plugins or []), "sentry_tracing.SentryPlugin"]
```

#### Step 3 — Deploy With the DSN and CPU Always Allocated

`deploy.sh` passes the DSN and an environment name to each of the five services:

```bash
--set-env-vars SENTRY_DSN="${SENTRY_DSN}",SENTRY_ENVIRONMENT=cloudrun \
--no-cpu-throttling \
```

`--no-cpu-throttling` is there because of what the traces showed, in the next section.

#### Where Each Signal Shows Up

| Signal | Comes from | Sentry view |
| :--- | :--- | :--- |
| Model calls, tokens, cost | google-genai integration (`gen_ai.chat`) | Agents → LLM Calls; trace → Agent Activity |
| Agent runs | `SentryPlugin` (`gen_ai.invoke_agent`) | Agents → Agent Runs |
| Tool calls | `SentryPlugin` (`gen_ai.execute_tool`) | Agents → Tool Calls |
| One request across five services | httpx and FastAPI integrations | Traces → waterfall |
| Conversations | `gen_ai.conversation.id` set by the plugin | Agents → Conversations |

---

## What the Traces Showed

#### How the Agent Performs

Five runs on Cloud Run, three from the command line and two from the browser. Tokens and cost are Sentry's own sums over each trace's `gen_ai.chat` spans:

| Topic | Judge rounds | Model calls | Tokens in / out | Cost | Total time |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Curling | 1 | 3 | 2,795 / 4,561 | $0.015081 | 42.3 s |
| Sourdough bread baking | 1 | 3 | 3,012 / 4,489 | $0.014973 | 36.8 s |
| Intro to birdwatching | 1 | 3 | 3,950 / 5,584 | $0.018727 | 48.7 s |
| Beekeeping for beginners | 2 | 5 | 8,282 / 7,208 | $0.025765 | 86.5 s |
| Home espresso for beginners | 2 | 5 | 10,198 / 8,794 | $0.031481 | 124.4 s |

A course costs between one and a half and three cents. Almost all the time is model time: in the Curling run the researcher's Gemini call took 14,992 ms, the judge's 9,215 ms and the content builder's 13,399 ms, against a 42.3-second request.

The researcher's first call sends 102 to 110 input tokens and gets 1,378 to 2,521 back. The judge and content builder each read the research, so their input is 1,280 tokens or more on every run, and it grows with every judge round.

#### What Went Wrong, and How Each One Was Fixed

**1. Every local hop waited 13 seconds before it started.** Run locally, each orchestrator span for a remote agent was about 13 seconds longer than that agent's own span:

| Agent | Orchestrator's span | Agent's own span | Difference |
| :--- | :---: | :---: | :---: |
| Researcher | 27,895 ms | 14,988 ms | 12,907 ms |
| Judge | 16,730 ms | 3,935 ms | 12,795 ms |
| Content builder | 25,288 ms | 12,797 ms | 12,491 ms |

The waterfall puts the gap on the first request to each service: the agent-card fetches took 12.5 to 13.0 seconds, and the web app's `/list-apps` took 12.99 s on the client against 0.86 ms on the server:

![Local trace: the web app's GET /list-apps takes 12.99 s on the client and 0.86 ms on the server](https://raw.githubusercontent.com/xbill9/multi-agent-loop-sentry/main/docs/img/local-trace-idtoken-wait.jpg)

The time goes to the HTTP client's auth: it fetches a Google ID token for every remote service, and off Google Cloud the library first waits for a metadata server that is not there:

```python
t = time.time()
try:
    fetch_id_token_credentials("https://sentry-researcher-289270257791.us-central1.run.app", request=Request())
except Exception as e:
    print(type(e).__name__)
print(f"fetch_id_token_credentials: {time.time()-t:.2f} s")
```

```plaintext
google-auth 2.63.5 2026-12-11T20:15:09Z workstation, off Google Cloud
DefaultCredentialsError
fetch_id_token_credentials: 12.03 s
```

A service on `localhost` needs no token, so the client now skips it there:

```python
host = urlparse(remote_service_url).hostname
local = host in ("localhost", "127.0.0.1", "::1")
return httpx.AsyncClient(
    auth=None if local else _IdentityTokenAuth(remote_service_url),
```

After the change, the differences are 262 ms, 26 ms and 34 ms. On Cloud Run the token comes from the metadata server, whose calls took 2.69 ms and 25.09 ms in the Beekeeping waterfall below, so the deployed services never had the wait.

**2. On Cloud Run, the last spans of a request arrived with the next request.** Sentry's SDK sends spans from a background thread. Cloud Run throttles a container's CPU once its response is done, so the root span of a request sat in memory until that service got more traffic. `--no-cpu-throttling` keeps CPU allocated while an instance is alive, and the 73-span Beekeeping trace then arrived complete with no follow-up request:

![The 73-span Beekeeping trace on Cloud Run: two researcher and judge rounds, then the content builder](https://raw.githubusercontent.com/xbill9/multi-agent-loop-sentry/main/docs/img/cloudrun-beekeeping-trace.jpg)

Instances still scale to zero when idle.

**3. Cold starts cost up to 18.8 seconds per agent.** The espresso run was the first request after the services had scaled to zero. Its waterfall shows each hop waiting for a container to start:

| Hop | Cold (espresso) | Warm (other runs) |
| :--- | :---: | :---: |
| Web app → orchestrator `/list-apps` | 10,114 ms | 192–355 ms |
| Orchestrator → researcher agent card | 18,786 ms | 142–243 ms |
| Orchestrator → judge agent card | 11,983 ms | 119–248 ms |
| Orchestrator → content builder agent card | 13,515 ms | 133–199 ms |

On the server side `/list-apps` took 72.81 ms on the same request, so the rest is container start. Each agent starts only when the orchestrator first calls it, so the waits add up one after another along the pipeline:

![Espresso trace on Cloud Run: /list-apps 10.11 s on the client, then an 18.79 s agent-card fetch to the researcher](https://raw.githubusercontent.com/xbill9/multi-agent-loop-sentry/main/docs/img/cloudrun-espresso-waterfall.jpg)

This one is measured and left as is. `--min-instances 1` on the four agent services would remove it, and bills for four idle containers around the clock.

**4. The judge's second round is the costliest choice the agent makes.** When the judge returns `fail`, the loop runs the researcher and the judge again, and the content builder then reads the longer research. Sentry's per-call costs, summed in `article/evidence/arithmetic.txt`:

- Beekeeping: the second round cost $0.011293, 43.8% of the run
- Espresso: the second round cost $0.009619, 30.6% of the run
- The content builder read 1,366 and 1,503 input tokens after one round, and 2,907 and 3,434 after two

The Agent Activity view shows the loop call by call, with each call's model, tokens and cost:

![Agent Activity for the espresso trace: researcher, judge, escalation check, researcher again, judge again](https://raw.githubusercontent.com/xbill9/multi-agent-loop-sentry/main/docs/img/cloudrun-espresso-agent-activity.jpg)

The judge's feedback on the espresso run named inaccuracies in the research, and the second round passed. So the extra round buys a better course, and its price is now a number: about a cent.

---

## Traces and Screenshots

The Agents dashboard for the four Cloud Run runs before the plugin change: $0.0873 estimated, every call on `gemini-3-flash-preview`, 46 agent runs, and an empty Tool Calls panel:

![Sentry Agents dashboard, environment cloudrun: Estimated Cost $0.0873, Agent Runs 46, Tool Calls no data](https://raw.githubusercontent.com/xbill9/multi-agent-loop-sentry/main/docs/img/cloudrun-agents-dashboard.jpg)

The same dashboard after the birdwatching run, with `google_search` in Tool Calls and the run listed as one conversation:

![Sentry Agents dashboard after the change: Estimated Cost $0.106, Agent Runs 55, Tool Calls 1 google_search, one conversation with google_search](https://raw.githubusercontent.com/xbill9/multi-agent-loop-sentry/main/docs/img/cloudrun-agents-dashboard-after.jpg)

The birdwatching conversation: one trace, three LLM calls, 9.5K tokens, $0.0187, with the research loop and the content builder as its two steps:

![Sentry Conversation view for the birdwatching course: LLM Calls 3, Tokens 9.5K, Cost $0.0187, Traces 1, Tools google_search](https://raw.githubusercontent.com/xbill9/multi-agent-loop-sentry/main/docs/img/cloudrun-conversation-birdwatching.jpg)

The figures in this article come from Sentry's span query, the same data the Explore views use, and are archived in `article/evidence/` in the repository:

```plaintext
PER TRACE, environment cloudrun, span.op:gen_ai.chat, Sentry aggregates: trace calls in out cost_usd
918f7bba 3 2795 4561 0.015081
ac286927 3 3012 4489 0.014973
7023aea6 5 8282 7208 0.025765
e1151f9a 5 10198 8794 0.031481
d917e84c 3 3950 5584 0.018727
```

---

## Bonus

#### Conversations: One Request Showed Up as Four

With the ADK session id as the conversation id, the espresso run listed four conversations. Each service runs its own ADK session, so the orchestrator, researcher, judge and content builder each reported a different id:

```plaintext
e1151f9a orchestrator 95230490-d75d-4fdc-8669-d639474b4874 9
e1151f9a judge e7bd015f-ecef-4c21-bb70-1d447ad25274 4
e1151f9a content-builder 280d8c67-c1c4-47fd-b9be-15f4553fa36c 2
e1151f9a researcher 02a5145c-2c15-4624-bf9f-54021249ecec 4
```

Every service already shares the trace id, which Sentry's headers carry across each A2A hop, so the plugin now uses it as the conversation id. The birdwatching run reports one id in all four services, and the Conversations view shows it as one course:

```plaintext
d917e84c content-builder d917e84cc6f44baca236ab2ad04eb5e3 2
d917e84c judge d917e84cc6f44baca236ab2ad04eb5e3 2
d917e84c orchestrator d917e84cc6f44baca236ab2ad04eb5e3 6
d917e84c researcher d917e84cc6f44baca236ab2ad04eb5e3 3
```

The web app starts a new ADK session for every course, so for this app one trace and one conversation are the same thing. A chat app with many turns per session would want the orchestrator's session id passed along instead.

#### Tool Calls: The Search Tool Never Appeared

The researcher has one tool, `google_search`, and the Tool Calls panel had no data. ADK hands `google_search` to Gemini as built-in grounding: the search runs inside the model call on Google's side, so no tool callback fires on ours.

The search does leave a record. Gemini returns the queries it ran and the pages it used as `grounding_metadata` on the response, and ADK's `after_model_callback` sees it. The plugin turns that into an `execute_tool google_search` span:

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

On the birdwatching run the span's arguments hold the researcher's real queries, starting with "beginner birdwatching course curriculum outline" and "essential birdwatching equipment for beginners", and the result holds the source sites. The span has no duration of its own, because the search time is inside the model call's span.

#### Wasted Tokens: The Second Judge Round

The second judge round is covered under What Went Wrong: 30.6% and 43.8% of the two runs that needed one. The second round's research replaces the first round's, so the first round's tokens buy only the judge's feedback. A sharper researcher prompt, or the judge's checklist given to the researcher up front, are the obvious next tests.

---

🔎 Tip: Sentry's Explore views run on a span query API, and the browser session that shows the dashboard can call it from the page with `fetch('/api/0/organizations/<org>/events/?dataset=spans&field=sum(gen_ai.cost.total_tokens)&field=trace&query=span.op:gen_ai.chat')`. Sentry then does the sums, and the figures match the dashboard: the four earlier Cloud Run runs sum to $0.0872995, which the Agents dashboard shows as $0.0873.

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

- 🟢 One Sentry trace per course across five services, with every Gemini call's model, tokens and cost
- 🟢 A course costs $0.015 to $0.031 and takes 37 to 49 seconds warm for one judge round
- 🟢 Local A2A hops lost 12.5 to 12.9 seconds each to an ID-token lookup; skipping it on `localhost` cut that to 262 ms or less
- 🟢 `--no-cpu-throttling` delivers each request's last spans without waiting for the next request
- 🟢 One conversation per course, using the trace id, where ADK sessions gave four
- 🟢 Gemini's built-in `google_search` shows up in Tool Calls with its real queries
- ⚠️ A second judge round costs 30.6% to 43.8% of a run
- ⚠️ Cold starts add 10.1 to 18.8 seconds per hop on the first request after idle
- ❌ Sentry has no ADK integration; agent and tool spans need the plugin

The runs used one Google Cloud project in `us-central1`, five Cloud Run services and one workstation, with `gemini-3-flash-preview` on Vertex AI and sentry-sdk 3.1.0. The Cloud Run images ran google-adk 2.15.0 and the local runs google-adk 2.16.1. Each topic ran once: five runs on Cloud Run and four locally, so the figures are single runs, not averages. Costs are Sentry's estimates from its model price table.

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
