"""Independent audit of the article's numeric claims, recomputed from the raw spans.

    python3 article/verify_math.py

Reads only article/evidence/sentry-spans.psv (not analyze_spans.py or its output) and writes
article/evidence/eq_verified_numbers.json: one record per claim with the article's value,
the recomputed value and a verdict. Deterministic: no sampling, so seed and Monte Carlo
error do not apply.
"""

import json
import os
from collections import defaultdict

# The spans record these versions in their release and sdk.version fields.
ENV = "sentry-sdk 3.1.0; google-adk 2.16.1; google-genai 3.9.0 (from the spans' release field)"
HERE = os.path.dirname(os.path.abspath(__file__))
SPANS = os.path.join(HERE, "evidence", "sentry-spans.psv")
OUT = os.path.join(HERE, "evidence", "eq_verified_numbers.json")
ARTICLE = "article/devto-sentry-agent-tracing.md"

BEFORE = "76485f84"  # local-before run: earlier plugin, ID token fetched for localhost
CLOUD_TOPICS = {
    "b5dbee78": "Curling", "b35e3a3c": "Intro to birdwatching", "51126d56": "Knife sharpening basics",
    "51d66008": "Sourdough bread baking", "b4354600": "Home espresso for beginners",
    "31220aa7": "Beekeeping for beginners",
}


def read_spans():
    header, spans = None, []
    with open(SPANS) as f:
        for line in f:
            if line.startswith("#"):
                continue
            cells = line.rstrip("\n").split("|")
            if header is None:
                header = cells
                continue
            spans.append(dict(zip(header, cells)))
    by_trace = defaultdict(list)
    for s in spans:
        s["ms"] = float(s["span.duration"])
        s["t0"] = float(s["precise.start_ts"])
        s["svc"] = s["server_name"].replace("sentry-", "").replace("-", "_")
        by_trace[s["trace"][:8]].append(s)
    for v in by_trace.values():
        v.sort(key=lambda s: s["t0"])
    return spans, by_trace


def f(s, key):
    v = s[key]
    return 0.0 if v in ("-", "") else float(v)


records = []


def record(rid, statement, paper_value, computed, ok, reason=""):
    records.append({
        "id": rid,
        "statement": statement,
        "paper_value": paper_value,
        "paper_source": ARTICLE,
        "computed": computed,
        "verdict": "VERIFIED" if ok else "MISMATCH",
        "reason": reason or ("recomputed from evidence/sentry-spans.psv" if ok else "recomputed value differs"),
    })


def close(a, b, tol):
    return abs(a - b) <= tol


def main():
    spans, T = read_spans()
    chats = {t: [s for s in v if s["span.op"] == "gen_ai.chat"] for t, v in T.items()}
    root = {t: next(s for s in v if s["span.description"] == "POST /api/chat_stream")["ms"] for t, v in T.items()}
    rounds = {t: sum(1 for s in c if s["svc"] == "judge") for t, c in chats.items()}
    env = {t: v[0]["environment"] for t, v in T.items()}
    cloud = [t for t in T if env[t] == "cloudrun"]

    record("span-count", "All 463 spans of the nine traces", {"spans": 463, "traces": 9},
           {"spans": len(spans), "traces": len(T)}, len(spans) == 463 and len(T) == 9)

    # Per-run table on Cloud Run.
    for t, topic in CLOUD_TOPICS.items():
        c = chats[t]
        got = {"rounds": rounds[t], "calls": len(c),
               "tokens_in": round(sum(f(s, "gen_ai.usage.input_tokens") for s in c)),
               "tokens_out": round(sum(f(s, "gen_ai.usage.output_tokens") for s in c)),
               "cost_usd": round(sum(f(s, "gen_ai.cost.total_tokens") for s in c), 6),
               "total_s": round(root[t] / 1000, 1)}
        record(f"table-{t}", f"Cloud Run table row: {topic}", None, got, True,
               "row values recomputed; compared below")
    paper_rows = {
        "b5dbee78": (1, 3, 2607, 4410, 0.014534, 32.4), "b35e3a3c": (1, 3, 2880, 4315, 0.014385, 35.2),
        "51126d56": (1, 3, 3468, 4423, 0.015003, 40.6), "51d66008": (2, 5, 8285, 6725, 0.024317, 48.7),
        "b4354600": (2, 5, 10213, 9051, 0.032259, 74.3), "31220aa7": (2, 5, 8841, 9930, 0.034211, 75.2),
    }
    for r in records:
        if r["id"].startswith("table-"):
            t = r["id"][6:]
            pv = dict(zip(("rounds", "calls", "tokens_in", "tokens_out", "cost_usd", "total_s"), paper_rows[t]))
            r["paper_value"] = pv
            ok = all(close(pv[k], r["computed"][k], 1e-6 if k == "cost_usd" else 0.05 if k == "total_s" else 0) for k in pv)
            r["verdict"] = "VERIFIED" if ok else "MISMATCH"
            r["reason"] = "recomputed from evidence/sentry-spans.psv" if ok else "row differs"

    c_all = [s for t in cloud for s in chats[t]]
    tin = round(sum(f(s, "gen_ai.usage.input_tokens") for s in c_all))
    tout = round(sum(f(s, "gen_ai.usage.output_tokens") for s in c_all))
    cost = round(sum(f(s, "gen_ai.cost.total_tokens") for s in c_all), 6)
    record("cloud-totals", "Cloud Run: 24 LLM calls, 75,148 tokens, $0.134709",
           {"calls": 24, "tokens_in": 36294, "tokens_out": 38854, "tokens": 75148, "cost_usd": 0.134709},
           {"calls": len(c_all), "tokens_in": tin, "tokens_out": tout, "tokens": tin + tout, "cost_usd": cost},
           len(c_all) == 24 and tin == 36294 and tout == 38854 and close(cost, 0.134709, 1e-6))

    costs = [round(sum(f(s, "gen_ai.cost.total_tokens") for s in chats[t]), 6) for t in cloud]
    record("cost-range", "A course costs $0.014385 to $0.034211", [0.014385, 0.034211], [min(costs), max(costs)],
           close(min(costs), 0.014385, 1e-6) and close(max(costs), 0.034211, 1e-6))

    for n, pv in ((1, [32.4, 40.6]), (2, [48.7, 75.2])):
        secs = [round(root[t] / 1000, 1) for t in cloud if rounds[t] == n]
        record(f"time-{n}-round", f"{n} judge round(s) on Cloud Run: {pv[0]} to {pv[1]} s", pv, [min(secs), max(secs)],
               [min(secs), max(secs)] == pv)

    shares = [round(100 * sum(s["ms"] for s in chats[t]) / root[t], 1) for t in cloud if rounds[t] == 1]
    record("model-share", "Gemini calls are 99.0 to 99.2% of a one-round request", [99.0, 99.2],
           [min(shares), max(shares)], [min(shares), max(shares)] == [99.0, 99.2])

    first = [chats[t][0] for t in T]
    fi = [round(f(s, "gen_ai.usage.input_tokens")) for s in first]
    fo = [round(f(s, "gen_ai.usage.output_tokens")) for s in first]
    record("researcher-first", "Researcher's first call: 102 to 110 in, 1,290 to 2,132 out",
           {"in": [102, 110], "out": [1290, 2132]}, {"in": [min(fi), max(fi)], "out": [min(fo), max(fo)]},
           [min(fi), max(fi)] == [102, 110] and [min(fo), max(fo)] == [1290, 2132]
           and all(s["svc"] == "researcher" for s in first))
    later = [round(f(s, "gen_ai.usage.input_tokens")) for c in chats.values() for s in c if s["svc"] in ("judge", "content_builder")]
    record("judge-cb-input", "Judge and content builder input is 1,220 tokens or more", 1220, min(later), min(later) == 1220)

    # Local hops: orchestrator's invoke_agent span minus the agent's own.
    def hop(t, agent):
        o = next(s for s in T[t] if s["svc"] == "orchestrator" and s["span.description"] == f"invoke_agent {agent}")
        a = next(s for s in T[t] if s["svc"] == agent and s["span.description"] == f"invoke_agent {agent}")
        return o["ms"] - a["ms"]
    agents = ("researcher", "judge", "content_builder")
    before = [round(hop(BEFORE, a)) for a in agents]
    after = [round(hop(t, a)) for t in T if env[t] == "local" for a in agents]
    cloudh = [round(hop(t, a)) for t in cloud for a in agents]
    record("hop-before", "Local hop wait with the token fetch: 12,680 to 12,817 ms", [12680, 12817], [min(before), max(before)],
           [min(before), max(before)] == [12680, 12817])
    record("hop-after", "Local hop without the token fetch: 35 to 275 ms", [35, 275], [min(after), max(after)],
           [min(after), max(after)] == [35, 275])
    record("hop-cloud", "Cloud Run orchestrator spans 64 to 370 ms longer than the agents' own", [64, 370],
           [min(cloudh), max(cloudh)], [min(cloudh), max(cloudh)] == [64, 370])

    def first_ms(t, pred):
        return next(s["ms"] for s in T[t] if pred(s))
    la_c = round(first_ms(BEFORE, lambda s: s["span.op"] == "http.client" and s["span.description"].endswith("/list-apps")), 2)
    la_s = round(first_ms(BEFORE, lambda s: s["span.description"] == "GET /list-apps"), 2)
    la_after = round(first_ms("34e41978", lambda s: s["span.op"] == "http.client" and s["span.description"].endswith("/list-apps")), 2)
    record("list-apps", "/list-apps: 12,886.92 ms client and 0.81 ms server with the token fetch, 3.14 ms without",
           {"before_client": 12886.92, "before_server": 0.81, "after_client": 3.14},
           {"before_client": la_c, "before_server": la_s, "after_client": la_after},
           (la_c, la_s, la_after) == (12886.92, 0.81, 3.14))
    cards_b = [round(s["ms"]) for s in T[BEFORE] if s["span.op"] == "http.client" and "agent-card" in s["span.description"]]
    cards_a = [round(s["ms"]) for t in T if env[t] == "local" for s in T[t] if s["span.op"] == "http.client" and "agent-card" in s["span.description"]]
    record("agent-cards", "Agent card fetches: 12,591 to 12,785 ms with the token fetch, 3 to 4 ms without",
           {"before": [12591, 12785], "after": [3, 4]}, {"before": [min(cards_b), max(cards_b)], "after": [min(cards_a), max(cards_a)]},
           [min(cards_b), max(cards_b)] == [12591, 12785] and [min(cards_a), max(cards_a)] == [3, 4])
    shot = {"list_apps_s": round(la_c / 1000, 2), "card_s": round(cards_b[0] / 1000, 2),
            "card_server_ms": round(first_ms(BEFORE, lambda s: s["svc"] == "researcher" and s["span.description"].startswith("GET /a2a")), 2)}
    record("screenshot-caption", "Caption: 12.89 s vs 0.81 ms, agent card 12.59 s vs 1.12 ms",
           {"list_apps_s": 12.89, "card_s": 12.59, "card_server_ms": 1.12}, shot,
           shot == {"list_apps_s": 12.89, "card_s": 12.59, "card_server_ms": 1.12})

    meta = [round(s["ms"], 2) for t in cloud for s in T[t] if "metadata.google.internal" in s["span.description"]]
    record("metadata", "Metadata server calls took 1.42 to 21.64 ms", [1.42, 21.64], [min(meta), max(meta)],
           [min(meta), max(meta)] == [1.42, 21.64])

    two = [t for t in T if rounds[t] == 2]
    sec = [sum(f(s, "gen_ai.cost.total_tokens") for s in chats[t][2:4]) for t in two]
    share = [round(100 * x / sum(f(s, "gen_ai.cost.total_tokens") for s in chats[t]), 1) for x, t in zip(sec, two)]
    record("second-round", "Second round: five runs of nine, $0.008144 to $0.013859, 30.7 to 40.5%",
           {"runs": 5, "of": 9, "cost": [0.008144, 0.013859], "share_pct": [30.7, 40.5]},
           {"runs": len(two), "of": len(T), "cost": [round(min(sec), 6), round(max(sec), 6)], "share_pct": [min(share), max(share)]},
           len(two) == 5 and len(T) == 9 and close(min(sec), 0.008144, 1e-6) and close(max(sec), 0.013859, 1e-6)
           and [min(share), max(share)] == [30.7, 40.5]
           and all([s["svc"] for s in chats[t][2:4]] == ["researcher", "judge"] for t in two))
    cb1 = [round(f(chats[t][-1], "gen_ai.usage.input_tokens")) for t in T if rounds[t] == 1]
    cb2 = [round(f(chats[t][-1], "gen_ai.usage.input_tokens")) for t in two]
    record("cb-input", "Content builder input: 1,285 to 1,717 after one round, 2,822 to 3,604 after two",
           {"one": [1285, 1717], "two": [2822, 3604]}, {"one": [min(cb1), max(cb1)], "two": [min(cb2), max(cb2)]},
           [min(cb1), max(cb1)] == [1285, 1717] and [min(cb2), max(cb2)] == [2822, 3604])

    conv = {t: {s["gen_ai.conversation.id"] for s in v if s["gen_ai.conversation.id"] not in ("-", "")} for t, v in T.items()}
    one = [t for t in T if conv[t] == {T[t][0]["trace"]}]
    record("conversations", "Four conversation ids for one request before; one id equal to the trace id in the other eight runs",
           {"before": 4, "runs_with_trace_id": 8}, {"before": len(conv[BEFORE]), "runs_with_trace_id": len(one)},
           len(conv[BEFORE]) == 4 and len(one) == 8 and BEFORE not in one)

    tools = {t: [s for s in v if s["span.op"] == "gen_ai.execute_tool"] for t, v in T.items()}
    after_runs = [t for t in T if t != BEFORE]
    spans_after = sum(len(tools[t]) for t in after_runs)
    calls_after = sum(1 for t in after_runs for s in chats[t] if s["svc"] == "researcher")
    record("tool-calls", "9 google_search calls on Cloud Run, none before; 11 search spans for 12 researcher calls in the eight runs after",
           {"cloud": 9, "before": 0, "search_spans": 11, "researcher_calls": 12},
           {"cloud": sum(len(tools[t]) for t in cloud), "before": len(tools[BEFORE]), "search_spans": spans_after, "researcher_calls": calls_after},
           sum(len(tools[t]) for t in cloud) == 9 and not tools[BEFORE] and spans_after == 11 and calls_after == 12)

    rel = sorted({s["release"] for s in spans})
    web_cloud = {s["release"] for s in spans if s["svc"] == "course_creator"}
    agents_rel = {s["release"] for s in spans if s["svc"] in ("orchestrator", "researcher", "judge", "content_builder")}
    record("release", "Agents report adk-2.16.1_genai-3.9.0 everywhere; the Cloud Run web app image, which has no ADK, adk-none_genai-3.9.0",
           {"agents": ["adk-2.16.1_genai-3.9.0"], "cloud_web_app": ["adk-none_genai-3.9.0"]},
           {"agents": sorted(agents_rel), "cloud_web_app": sorted(web_cloud)},
           agents_rel == {"adk-2.16.1_genai-3.9.0"} and web_cloud == {"adk-none_genai-3.9.0"})

    models = sorted({(s["gen_ai.request.model"], s["gen_ai.response.model"]) for c in chats.values() for s in c})
    record("model", "Every agent runs gemini-3-flash-preview", "gemini-3-flash-preview", models,
           models == [("gemini-3-flash-preview", "gemini-3-flash-preview")])

    # Cold start: the separate trace file, read on its own.
    with open(os.path.join(HERE, "evidence", "sentry-spans-cold.psv")) as fh:
        lines = [l.rstrip("\n").split("|") for l in fh if not l.startswith("#")]
    cold = [dict(zip(lines[0], c)) for c in lines[1:]]
    croot = next(float(s["span.duration"]) for s in cold if s["span.description"] == "POST /api/chat_stream")
    waits = {}
    for host in ("orchestrator", "researcher", "judge", "content-builder"):
        gets = [s for s in cold if s["span.description"].startswith("GET ")]
        c = next(float(s["span.duration"]) for s in gets if s["span.op"] == "http.client" and s["span.description"].startswith("GET https://sentry-" + host + "-"))
        sv = next(float(s["span.duration"]) for s in gets if s["span.op"] == "http.server" and s["server_name"] == "sentry-" + host)
        waits[host] = c - sv
    total = sum(waits.values())
    njudge = sum(1 for s in cold if s["span.op"] == "gen_ai.chat" and s["server_name"] == "sentry-judge")
    record("cold-start", "Cold request: 79.5 s, one judge round; first-call waits 11.5 s orchestrator, 12.4 s judge, 15.3 s content builder; 39.36 s in all, the rest 40.18 s",
           {"root_s": 79.5, "rounds": 1, "orchestrator_s": 11.5, "judge_s": 12.4, "content_builder_s": 15.3, "total_s": 39.36, "rest_s": 40.18},
           {"root_s": round(croot / 1000, 1), "rounds": njudge, "orchestrator_s": round(waits["orchestrator"] / 1000, 1),
            "judge_s": round(waits["judge"] / 1000, 1), "content_builder_s": round(waits["content-builder"] / 1000, 1),
            "total_s": round(total / 1000, 2), "rest_s": round((croot - total) / 1000, 2)},
           round(croot / 1000, 1) == 79.5 and njudge == 1 and round(total / 1000, 2) == 39.36 and round((croot - total) / 1000, 2) == 40.18
           and [round(waits[h] / 1000, 1) for h in ("orchestrator", "judge", "content-builder")] == [11.5, 12.4, 15.3] and waits["researcher"] < 100)

    with open(OUT, "w") as fh:
        json.dump({"env": ENV, "records": records}, fh, indent=1, default=list)
    bad = [r["id"] for r in records if r["verdict"] != "VERIFIED"]
    print(f"{len(records)} records, {len(records) - len(bad)} VERIFIED, MISMATCH: {bad or 'none'}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
