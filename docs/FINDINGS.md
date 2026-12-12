# Findings: source numbers for the write-up

All runs on 2026-12-11 with google-adk 2.16.1, google-genai 3.9.0 and sentry-sdk 3.1.0. Every span carries
`release` = `adk-2.16.1_genai-3.9.0` (agents) or `adk-none_genai-3.9.0` (web app), read from the installed packages.

- Raw data: every span of the nine traces, from Sentry's span query API: `article/evidence/sentry-spans.psv`
- Every sum, difference and range: `python3 article/analyze_spans.py` -> `article/evidence/analysis.txt`
- Screenshot readings: `article/evidence/screenshot-readings.txt`
- ID-token lookup timing off Google Cloud: `article/evidence/idtoken-timing.txt`

Environments: `cloudrun` (six runs), `local` (two runs on the current code), `local-before` (one Curling run on a
copy with the earlier plugin, which used the ADK session id as conversation id and recorded no search span, and with
the ID token fetched for localhost services too).

Findings, all computed in `analysis.txt`:

- Cloud Run: 24 model calls, 36,294 tokens in, 38,854 out, $0.134709 across six courses; $0.014385 to $0.034211 per course.
- One judge round: 32.4 to 40.6 s; two rounds: 48.7 to 75.2 s. Gemini calls are 99.0 to 99.2% of a one-round request.
- Second judge round: five runs of nine, 30.7 to 40.5% of the run's cost.
- Local ID-token wait: 12,680 to 12,817 ms per hop with the token fetch, 35 to 275 ms without.
- Conversations: four ids for one request with session ids; one id, equal to the trace id, in the other eight runs.
- Tool calls: no execute_tool span in `local-before`; 11 google_search spans for 12 researcher calls in the other eight runs (the plugin records a search only when the response lists queries).
- Release: agents report adk-2.16.1_genai-3.9.0 everywhere; the Cloud Run web app image reports adk-none_genai-3.9.0; the local web app runs on the workstation python3, which has ADK, and reports adk-2.16.1_genai-3.9.0.
- Cold start (trace 9b7105ff, `article/evidence/sentry-spans-cold.psv`, `cold-start-logs.txt`): after 30 idle minutes one request took 79.5 s with one judge round. The orchestrator, judge and content builder started cold and their first callers waited 11.5 s, 12.4 s and 15.3 s; the four first calls waited 39.36 s in all, 49.5% of the run.
