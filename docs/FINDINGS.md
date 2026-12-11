# Findings: source numbers for the write-up

All figures come from Sentry's span query API (`/api/0/organizations/glitnir/events/?dataset=spans`)
or the Sentry UI, project `multi-agent-loop`, 2026-12-10/11. Sums are Sentry's own aggregates.
Model on every app call: `gemini-3-flash-preview` (request and response model match).

## Cloud Run runs (environment `cloudrun`)

| Trace | Topic | Judge rounds | Model calls | Tokens in | Tokens out | Cost (Sentry estimate) | Root span |
|---|---|---|---|---|---|---|---|
| 918f7bba | Curling | 1 | 3 | 2,795 | 4,561 | $0.01508 | 42.33 s |
| ac286927 | Sourdough | 1 | 3 | 3,012 | 4,489 | $0.01497 | 36.83 s |
| 7023aea6 | Beekeeping | 2 | 5 | 8,282 | 7,208 | $0.02576 | 1.44 min |
| e1151f9a | Home espresso (browser, cold start) | 2 | 5 | 10,198 | 8,794 | $0.03148 | 124.4 s |
| d917e84c | Birdwatching (browser, after plugin fix) | 1 | 3 | 9.5K total | | $0.0187 | 48.7 s |

First four together: 16 model calls, 24,287 in / 25,052 out, $0.0873 (matches the Agents dashboard).

## Second judge round (wasted tokens)
- Beekeeping round 2 (researcher + judge): $0.006661 + $0.0046315 = $0.01129, 43.8% of the run.
- Espresso round 2: $0.0064515 + $0.003168 = $0.00962.
- Content builder's input grows with the round: 1,366 / 1,503 tokens after one round, 2,907 after two (Beekeeping).

## Cold start (espresso trace e1151f9a, first request after idle)
- Web -> orchestrator `GET /list-apps`: 10.11 s client side, 72.81 ms server side.
- Orchestrator -> researcher agent card GET: 18.79 s; orchestrator's researcher span 27.46 s vs the model call 8.27 s.
- Root 2.07 min vs 37–48 s for warm one-round runs.

## Local ID-token wait (fixed)
- `fetch_id_token_credentials` off GCP: 11.91 s, then DefaultCredentialsError; each A2A hop ~13 s over the remote agent's own span
  (researcher 27.19 vs 14.19 s, judge 23.25 vs 10.61 s, content_builder 25.74 vs 13.01 s).
- After skipping the token for localhost: researcher 14.51 vs 14.27 s.

## Late spans on Cloud Run (fixed)
- CPU throttled between requests: a request's last spans arrived only with the service's next request.
  `--no-cpu-throttling`: Beekeeping trace complete (73 spans) with no follow-up traffic.

## Conversations split four ways (fixed)
- Before: espresso trace carried four conversation ids, one per service session
  (orchestrator 95230490, researcher 02a5145c, judge e7bd015f, content builder 280d8c67).
- After (conversation id = trace id): birdwatching trace, all four services on d917e84c; one conversation, 3 LLM calls, 9.5K tokens, $0.0187.

## Tool Calls empty (fixed)
- `google_search` is Gemini's built-in grounding, run inside the model call; ADK's tool callbacks never fire. Tool Calls: "No data to plot".
- After: span built from `grounding_metadata.web_search_queries`; Tool Calls shows google_search; the birdwatching researcher sent
  queries such as "beginner birdwatching course curriculum outline" and "essential birdwatching equipment for beginners".
  The span records queries and sources only, no duration.

## Probe (not the app)
- Probe asked for `gemini-2.5-flash`; Sentry recorded `gen_ai.response.model` = `gemini-3.5-flash-lite` (6 calls). Sentry shows the model the API reported; why the API answered with that name is untested.
