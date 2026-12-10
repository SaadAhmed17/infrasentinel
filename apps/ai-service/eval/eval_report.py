"""
Stage 2 evaluation report text (milestone M3c): the stated assumptions, the known
limitations and the Markdown rendering of report.json. No computation happens here;
every number comes from the report dict that eval/evaluate.py builds.
"""

ASSUMPTIONS = [
    ("Main result simulates the live rule engine: one check every 30 s at :00 and :30 of the API clock "
    "(@Cron EVERY_30_SECONDS), with the same rules as live scoring (newest reading at most 60 s old, a "
    "gap-free window of 20 readings inside the newest 60 rows). k = consecutive 30 s checks above the "
    "threshold; a check without a score breaks the run. Sub-second effects (the order of rules inside "
    "one tick, insert latency) are ignored."),
    ("Duplicate suppression is simulated: no new alert is raised while one is open for the server. Live "
    "alerts stay OPEN until someone resolves the incident, which data cannot replay, so a simulated alert "
    "is assumed to close after more than 5 minutes with no alarm (owner-approved 2026-12-10, D26)."),
    ("A false alarm is an alert raised in normal time. The raw number of alarms in normal time is reported "
    "next to it."),
    ("A fault is detected if at least one alarm falls in [start, end + 200 s]; delay is measured from the "
    "fault start (owner decision 2026-12-10)."),
    ("Covered time is scorable time only: time where a score exists. The warm-up after a data gap (before "
    "20 readings exist) does not count. An event with no score in its window is unscorable "
    "(owner decision 2026-12-10)."),
    ("No-data periods (gaps > 30 s between metric rows) and unlabelled fault load are neither normal nor "
    "fault; unlabelled load also gets the 10 min cooldown a labelled fault gets (M3 rules 1-4)."),
    ("Normal time = labelled normal periods + benign windows [start, end + 200 s], superseded benign "
    "events included (decision 1b, D25), minus fault windows and their 10 min cooldown."),
    "In the secondary table, k = consecutive readings, and a missing reading or a gap breaks the run.",
    ("Event validity comes from labels and run logs only, never from whether the load shows in the "
    "metrics (M3 rule 6)."),
    ("Candidate setting (decision 2): highest event recall with at most 1 false alarm per server-day; "
    "ties go to fewer false alarms, then shorter median delay, then smaller k, percentile and margin. "
    "It is only a candidate: the final value needs owner approval."),
]


def limitations(validation_windows: dict) -> list[str]:
    counts = ", ".join(f"{name} {n}" for name, n in sorted(validation_windows.items()))
    return [
        ("Heartbeat gap (accepted): live checks a server only while it is ONLINE (a heartbeat within "
        "120 s). The simulation treats a server as online whenever its data is fresh (60 s), so it "
        "misses only the case of heartbeats arriving while metrics stop."),
        (f"Thresholds come from few validation windows ({counts}); P99 rests on the top ~1 % of them, "
        "so P99 thresholds are noisy."),
        ("Dev results are used to choose the setting, so dev numbers are optimistic. Only the one final "
        "test-split evaluation gives an unbiased estimate."),
        ("Intervals assume independent events (Wilson) and a constant false-alarm rate (exact Poisson). "
        "Events of one session share conditions, so the true uncertainty is somewhat larger."),
        ("VM clocks are not NTP-synced. Each label measures the API-VM clock offset at its start and "
        "end, so labels are in API time, the same clock that stamps Metric rows."),
    ]


def _pct(w) -> str:
    if not w:
        return "–"
    return f"{100 * w['value']:.1f} % [{100 * w['low']:.1f}–{100 * w['high']:.1f}] (n={w['n']})"


def _rate(r) -> str:
    if not r:
        return "–"
    return f"{r['value']:.2f} [{r['low']:.2f}–{r['high']:.2f}]"


def _delay(s) -> str:
    return "–" if s is None else f"{s:.0f} s"


def _criteria(c) -> str:
    if c["all"]:
        return "all met"
    return "missing: " + ", ".join(k.replace("_", " ") for k in ("high_recall", "false_alarms", "median_delay")
                                   if not c[k])


def _grid(cells, names) -> list[str]:
    out = [("| Setting | Thresholds | Recall [95 % CI] | High-intensity recall | Median delay | False alarms "
           "(alerts) | Raw alarms | Normal h | False alarms / server-day [95 % CI] | Lock criteria |"),
           "|---|---|---|---|---|---|---|---|---|---|"]
    for c in cells:
        thr = ", ".join(f"{name[-2:]} {v:.6f}" for name, v in
                        sorted((names.get(s, s[:8]), v) for s, v in c["thresholds"].items()))
        out.append(f"| {c['key']} | {thr} | {_pct(c['recall'])} | {_pct(c['high_recall'])} | "
                   f"{_delay(c['median_delay_s'])} | {c['alerts']} | {c['alarms']} | {c['normal_hours']:.2f} | "
                   f"{_rate(c['false_alarms_per_server_day'])} | {_criteria(c['criteria'])} |")
    return out


def _detail(key, res, names) -> list[str]:
    out = [f"### Details: {key}", "", "| Group | Recall [95 % CI] |", "|---|---|"]
    for title, field in (("type", "recall_by_type"), ("intensity", "recall_by_intensity"),
                         ("server", "recall_by_server")):
        for g, w in res[field].items():
            out.append(f"| {title} {g} | {_pct(w)} |")
    b = res["benign"]
    out += ["", f"Benign events that raised an alarm: {b['alarmed']} of {b['events']}.", "",
            "| Server | False alarms (alerts) | Raw alarms | Normal h | Per day [95 % CI] | Alerts raised at |",
            "|---|---|---|---|---|---|"]
    for sid, f in sorted(res["false_alarms"]["servers"].items()):
        out.append(f"| {names.get(sid, sid[:8])} | {f['alerts']} | {f['alarms']} | {f['normal_hours']:.2f} | "
                   f"{_rate(f['per_day'])} | {', '.join(f['raised_at']) or '–'} |")
    out += ["", "| Event | VM | Kind | Type | Intensity | Status | Detected | Delay | Alarms |",
            "|---|---|---|---|---|---|---|---|---|"]
    for e in res["events"]:
        det = "–" if e["detected"] is None else ("yes" if e["detected"] else "no")
        out.append(f"| {e['id']} | {e['server_name']} | {e['kind']} | {e['fault_type'] or '–'} | "
                   f"{e['intensity'] or '–'} | {e['status']} | {det} | {_delay(e['delay_s'])} | {e['alarms']} |")
    return out + [""]


def render_markdown(r: dict) -> str:
    names = r["server_names"]
    inp = r["inputs"]
    out = [f"# Stage 2 LSTM evaluation: {r['split']} split" + (" (final)" if r["final"] else ""), "",
           "Generated by `eval/evaluate.py` from `report.json` in this folder; every number below is in it.", "",
           "## Inputs", "", "| Input | File | sha256 |", "|---|---|---|",
           f"| Metric snapshot | {inp['snapshot']['file']} | `{inp['snapshot']['sha256']}` |",
           f"| Labels | {inp['labels']['file']} | `{inp['labels']['sha256']}` |"]
    if "unlabelled_load" in inp:
        out.append(f"| Unlabelled load | {inp['unlabelled_load']['file']} | `{inp['unlabelled_load']['sha256']}` |")
    out += ["", (f"Snapshot: {inp['snapshot']['rows']} rows, after {inp['snapshot']['start_exclusive']} up to "
            f"{inp['snapshot']['end_inclusive']} (UTC). Labels: {inp['labels']['rows']} rows."), "",
            "| Code | sha256 |", "|---|---|"]
    out += [f"| {f} | `{h}` |" for f, h in sorted(inp["code"].items())]
    out += ["", "## Frozen models", "",
            "| Server | T0 (UTC) | Stored threshold (P95 x 1.0) | Validation windows | Threshold reproduced |",
            "|---|---|---|---|---|"]
    for sid, m in sorted(r["models"].items(), key=lambda kv: kv[1]["server_name"]):
        out.append(f"| {m['server_name']} | {m['t0']} | {m['stored_threshold']:.6f} | {m['validation_windows']} | "
                   f"{'yes' if m['threshold_reproduced'] else 'NO'} |")

    main = r["main"]
    lc = r["constants"]["lock_criteria"]
    out += ["", f"## Main result: {main['view']}", "",
            (f"Lock criteria (decision 2): high-intensity recall ≥ {100 * lc['min_high_recall']:.0f} %, "
            f"≤ {lc['max_false_alarms_per_server_day']:g} false alarm per server-day, median delay ≤ "
            f"{lc['max_median_delay_s']:.0f} s. Setting live today: {main['live_setting']}."), ""]
    if "locked" in r["grid"]:
        out.append(f"Locked setting evaluated: {main['cells'][0]['key']}.")
    else:
        out.append(f"Candidate (decision 2): **{main['candidate']}**" if main["candidate"] else
                   "Candidate (decision 2): none; no setting has at most 1 false alarm per server-day.")
    out += [""] + _grid(main["cells"], names) + [""]
    for key, res in main["details"].items():
        out += _detail(key, res, names)
    out += [f"## Secondary result: {r['secondary']['view']}", ""] + _grid(r["secondary"]["cells"], names)
    out += ["", "## Coverage (M3 rule 7)", "", "| Event | VM | Kind | Type | Intensity | Status | Reason |",
            "|---|---|---|---|---|---|---|"]
    for e in r["coverage"]:
        out.append(f"| {e['id']} | {e['server_name']} | {e['kind']} | {e['fault_type'] or '–'} | "
                   f"{e['intensity'] or '–'} | {e['status']} | {e['reason'] or ''} |")
    out += ["", "## Assumptions", ""] + [f"{i}. {a}" for i, a in enumerate(r["assumptions"], 1)]
    out += ["", "## Known limitations", ""] + [f"- {x}" for x in r["limitations"]]
    return "\n".join(out) + "\n"
