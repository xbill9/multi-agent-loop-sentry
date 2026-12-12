"""Compute every figure the article quotes from evidence/sentry-spans.psv.

    python3 article/analyze_spans.py > article/evidence/analysis.txt

The input is every span of the nine traces, fetched from Sentry's span query API.
All sums, differences, ranges and shares are computed here, not by hand.
"""

import collections
import csv
import datetime
import os

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "evidence", "sentry-spans.psv")
COLD_SRC = os.path.join(HERE, "evidence", "sentry-spans-cold.psv")

# Topic and how each run was started, from the run log of 2026-12-11 (UTC start times).
RUNS = {
    "1e97b3b5": ("Composting at home", "local, browser"),
    "76485f84": ("Curling", "local-before, ask.sh: pre-change plugin, ID token fetched for localhost"),
    "34e41978": ("Curling", "local, ask.sh"),
    "b4354600": ("Home espresso for beginners", "cloudrun, browser, first request after the deploy; instances already up"),
    "b5dbee78": ("Curling", "cloudrun, ask.sh"),
    "51d66008": ("Sourdough bread baking", "cloudrun, ask.sh"),
    "31220aa7": ("Beekeeping for beginners", "cloudrun, ask.sh"),
    "b35e3a3c": ("Intro to birdwatching", "cloudrun, ask.sh"),
    "51126d56": ("Knife sharpening basics", "cloudrun, browser"),
}
AGENTS = ("researcher", "judge", "content_builder")


def load(src=SRC):
    with open(src) as f:
        lines = [line for line in f if not line.startswith("#")]
    rows = list(csv.DictReader(lines, delimiter="|"))
    for r in rows:
        r["dur"] = float(r["span.duration"])
        r["start"] = float(r["precise.start_ts"])
        r["service"] = r["server_name"].removeprefix("sentry-").replace("-", "_")
    traces = collections.defaultdict(list)
    for r in rows:
        traces[r["trace"][:8]].append(r)
    for spans in traces.values():
        spans.sort(key=lambda r: r["start"])
    return traces


def num(r, field):
    return float(r[field]) if r[field] not in ("", "-") else 0.0


def main():
    traces = load()
    versions = sorted({r["release"] for spans in traces.values() for r in spans})
    print("# Computed by article/analyze_spans.py from evidence/sentry-spans.psv.")
    print("# env: sentry-sdk 3.1.0; google-adk 2.16.1; google-genai 3.9.0")
    print(f"releases in the dump: {versions}; spans: {sum(len(s) for s in traces.values())}")
    print()

    print("PER TRACE: trace environment start_utc topic | model_calls judge_rounds tokens_in tokens_out cost_usd root_ms root_s")
    summary = {}
    for t, spans in traces.items():
        chats = [r for r in spans if r["span.op"] == "gen_ai.chat"]
        root = next(r for r in spans if r["span.description"] == "POST /api/chat_stream")
        rounds = sum(1 for r in chats if r["service"] == "judge")
        tin = sum(num(r, "gen_ai.usage.input_tokens") for r in chats)
        tout = sum(num(r, "gen_ai.usage.output_tokens") for r in chats)
        cost = sum(num(r, "gen_ai.cost.total_tokens") for r in chats)
        start = datetime.datetime.fromtimestamp(spans[0]["start"], datetime.UTC).strftime("%H:%M:%S")
        summary[t] = dict(env=spans[0]["environment"], chats=chats, rounds=rounds, tin=tin, tout=tout, cost=cost, root=root["dur"])
        print(f"{t} {spans[0]['environment']} {start} {RUNS[t][0]} ({RUNS[t][1]}) | {len(chats)} {rounds} {tin:.0f} {tout:.0f} {cost:.6f} {root["dur"]:.0f} {root["dur"] / 1000:.1f}")
    print()

    cloud = {t: s for t, s in summary.items() if s["env"] == "cloudrun"}
    print("CLOUD RUN totals: model_calls", sum(len(s["chats"]) for s in cloud.values()),
          f"tokens_in {sum(s['tin'] for s in cloud.values()):.0f} tokens_out {sum(s['tout'] for s in cloud.values()):.0f}",
          f"cost_usd {sum(s['cost'] for s in cloud.values()):.6f}")
    costs = [s["cost"] for s in cloud.values()]
    print(f"CLOUD RUN cost per course: min {min(costs):.6f} max {max(costs):.6f}")
    for n in (1, 2):
        roots = [s["root"] / 1000 for t, s in cloud.items() if s["rounds"] == n]
        if roots:
            print(f"CLOUD RUN warm root seconds, {n} judge round(s): min {min(roots):.1f} max {max(roots):.1f} runs {len(roots)}")
    print()

    print("MODEL CALLS: trace service input_tokens output_tokens cost_usd chat_ms")
    for t, s in summary.items():
        for r in s["chats"]:
            print(f"{t} {r['service']} {num(r, 'gen_ai.usage.input_tokens'):.0f} {num(r, 'gen_ai.usage.output_tokens'):.0f} {num(r, 'gen_ai.cost.total_tokens'):.6f} {r['dur']:.0f}")
    first = [s["chats"][0] for s in summary.values()]
    fin = [num(r, "gen_ai.usage.input_tokens") for r in first]
    fout = [num(r, "gen_ai.usage.output_tokens") for r in first]
    print(f"RESEARCHER FIRST CALL (all nine runs): input {min(fin):.0f}-{max(fin):.0f} output {min(fout):.0f}-{max(fout):.0f}")
    later = [num(r, "gen_ai.usage.input_tokens") for s in summary.values() for r in s["chats"] if r["service"] in ("judge", "content_builder")]
    print(f"JUDGE AND CONTENT BUILDER input tokens (all nine runs): min {min(later):.0f}")
    models = sorted({(r["gen_ai.request.model"], r["gen_ai.response.model"]) for s in summary.values() for r in s["chats"]})
    print(f"MODELS (request, response): {models}")
    print()

    print("MODEL TIME SHARE, cloudrun one-round runs: trace chat_ms_sum root_ms share")
    for t, s in cloud.items():
        if s["rounds"] == 1:
            chat_ms = sum(r["dur"] for r in s["chats"])
            print(f"{t} {RUNS[t][0]}: {chat_ms:.0f} {s['root']:.0f} {100 * chat_ms / s['root']:.1f}%")
    print()

    print("SECOND JUDGE ROUND (calls 3 and 4 of a two-round run): trace topic cost_usd share_of_run content_builder_input")
    for t, s in summary.items():
        if s["rounds"] == 2:
            second = sum(num(r, "gen_ai.cost.total_tokens") for r in s["chats"][2:4])
            cb = num(s["chats"][-1], "gen_ai.usage.input_tokens")
            print(f"{t} {s['env']} {RUNS[t][0]}: {second:.6f} {100 * second / s['cost']:.1f}% {cb:.0f}")
    print("CONTENT BUILDER input tokens after one round:",
          [f"{t} {num(s['chats'][-1], 'gen_ai.usage.input_tokens'):.0f}" for t, s in summary.items() if s["rounds"] == 1])
    print()

    print("HOPS, first call to each agent: trace agent orchestrator_span_ms agent_own_span_ms difference_ms agent_card_get_ms")
    for t, spans in traces.items():
        for agent in AGENTS:
            orch = next((r for r in spans if r["service"] == "orchestrator" and r["span.description"] == f"invoke_agent {agent}"), None)
            own = next((r for r in spans if r["service"] == agent and r["span.description"] == f"invoke_agent {agent}"), None)
            card = next((r for r in spans if r["span.op"] == "http.client" and "agent-card.json" in r["span.description"]
                         and r["start"] >= orch["start"] - 0.001), None) if orch else None
            if orch and own:
                print(f"{t} {summary[t]['env']} {agent} {orch['dur']:.0f} {own['dur']:.0f} {orch['dur'] - own['dur']:.0f} {card['dur'] if card else float('nan'):.0f}")
    print()

    print("LIST-APPS: trace environment client_ms server_ms")
    for t, spans in traces.items():
        client = next((r for r in spans if r["span.op"] == "http.client" and r["span.description"].endswith("/list-apps")), None)
        server = next((r for r in spans if r["span.op"] == "http.server" and r["span.description"] == "GET /list-apps"), None)
        if client and server:
            print(f"{t} {summary[t]['env']} {client['dur']:.2f} {server['dur']:.2f}")
    print()

    print("CONVERSATION IDS: trace service conversation_id spans")
    for t, spans in traces.items():
        ids = collections.Counter((r["service"], r["gen_ai.conversation.id"]) for r in spans if r["gen_ai.conversation.id"] not in ("", "-"))
        distinct = {c for _, c in ids}
        for (svc, cid), n in sorted(ids.items()):
            print(f"{t} {summary[t]['env']} {svc} {cid} {n}")
        print(f"{t} distinct conversation ids: {len(distinct)}; equals trace id: {distinct == {spans[0]['trace']}}")
    print()

    print("TOOL SPANS: trace environment tool_span_count first_arguments")
    for t, spans in traces.items():
        tools = [r for r in spans if r["span.op"] == "gen_ai.execute_tool"]
        print(f"{t} {summary[t]['env']} {len(tools)} {tools[0]['gen_ai.tool.call.arguments'][:160] if tools else '-'}")
    print()

    print("RANGES quoted in the article")
    hops = collections.defaultdict(list)
    cards = collections.defaultdict(list)
    for t, spans in traces.items():
        env = summary[t]["env"]
        for agent in AGENTS:
            orch = next((r for r in spans if r["service"] == "orchestrator" and r["span.description"] == f"invoke_agent {agent}"), None)
            own = next((r for r in spans if r["service"] == agent and r["span.description"] == f"invoke_agent {agent}"), None)
            if orch and own:
                hops[env].append(orch["dur"] - own["dur"])
        cards[env] += [r["dur"] for r in spans if r["span.op"] == "http.client" and "agent-card.json" in r["span.description"]]
    for env in hops:
        print(f"hop overhead ms, {env}: min {min(hops[env]):.0f} max {max(hops[env]):.0f} n {len(hops[env])}")
        if cards[env]:
            print(f"agent-card GET ms, {env}: min {min(cards[env]):.0f} max {max(cards[env]):.0f} n {len(cards[env])}")
    two = [s for s in summary.values() if s["rounds"] == 2]
    shares = [100 * sum(num(r, "gen_ai.cost.total_tokens") for r in s["chats"][2:4]) / s["cost"] for s in two]
    seconds = [sum(num(r, "gen_ai.cost.total_tokens") for r in s["chats"][2:4]) for s in two]
    print(f"second round share of run cost: min {min(shares):.1f}% max {max(shares):.1f}% runs {len(two)}")
    print(f"second round cost usd: min {min(seconds):.6f} max {max(seconds):.6f}")
    cb1 = [num(s["chats"][-1], "gen_ai.usage.input_tokens") for s in summary.values() if s["rounds"] == 1]
    cb2 = [num(s["chats"][-1], "gen_ai.usage.input_tokens") for s in two]
    print(f"content builder input tokens: one round {min(cb1):.0f}-{max(cb1):.0f}; two rounds {min(cb2):.0f}-{max(cb2):.0f}")
    print(f"two judge rounds in {len(two)} of {len(summary)} runs")
    print()

    print("METADATA SERVER calls, cloudrun: trace ms")
    for t, spans in traces.items():
        meta = [f"{r['dur']:.2f}" for r in spans if "metadata.google.internal" in r["span.description"]]
        if meta:
            print(t, " ".join(meta))

    print()
    cold_report()


def cold_report():
    """The first request after 30 idle minutes, kept apart from the nine runs above."""
    (t, spans), = load(COLD_SRC).items()
    root = next(r for r in spans if r["span.description"] == "POST /api/chat_stream")
    judge_calls = sum(1 for r in spans if r["span.op"] == "gen_ai.chat" and r["service"] == "judge")
    print(f"# Computed from evidence/sentry-spans-cold.psv")
    print(f"COLD START trace {t}: spans {len(spans)}, judge rounds {judge_calls}, root {root['dur']:.2f} ms = {root['dur'] / 1000:.2f} s")
    first = [("orchestrator", "/list-apps"), ("researcher", "agent-card.json"),
             ("judge", "agent-card.json"), ("content_builder", "agent-card.json")]
    total = 0.0
    for svc, path in first:
        host = svc.replace("_", "-")
        # The first request to each service is its one GET (descriptions are cut at 90 characters).
        client = next(r for r in spans if r["span.op"] == "http.client" and r["span.description"].startswith(f"GET https://sentry-{host}-"))
        server = next(r for r in spans if r["span.op"] == "http.server" and r["service"] == svc and r["span.description"].startswith("GET ") and path in r["span.description"])
        wait = client["dur"] - server["dur"]
        total += wait
        print(f"first call to {svc}: client {client['dur']:.1f} ms, server {server['dur']:.1f} ms, wait {wait:.1f} ms = {wait / 1000:.1f} s")
    print(f"total wait on first calls: {total:.1f} ms = {total / 1000:.2f} s; share of the run {100 * total / root['dur']:.1f}%; "
          f"rest of the run {(root['dur'] - total) / 1000:.2f} s")


if __name__ == "__main__":
    main()
