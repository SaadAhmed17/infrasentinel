"""
Stage 2 evaluation report text (milestone M3c): the stated assumptions, the known
limitations and the Markdown rendering of report.json. No computation happens here;
every number comes from the report dict that eval/evaluate.py builds.
"""

ASSUMPTIONS = [
    ("Main result simulates the live rule engine: one check every 30 s at :00 and :30 of the API clock "
    "(@Cron EVERY_30_SECONDS), with the same rules as live scoring (newest reading at most 60 s old, a "
    "gap-free window of 20 readings inside the newest 60 rows). k = consecutive 30 s checks above the "
    "threshold; a check without a score breaks the run. Each check is evaluated as if it ran exactly at "
    "its tick; the real check's queries can run later (see the known limitation on check timing)."),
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
    ("Baselines (M4) are scored on exactly the LSTM's checks (and, in the secondary view, its readings) "
    "and go through the same scoring code, so all detectors share events, normal time and simulated "
    "alerts. The z-score is the largest |z| over the features of the newest reading of the LSTM's "
    "window; mean and std come from the model's own training rows (rebuilt from "
    "prepared/train_sequences.npy and checked against prepared/meta.json), and its thresholds are "
    "percentiles of the same validation windows' scores x margin, over the same grid. Two std variants "
    "were fixed before any result was seen: a floor that only prevents dividing by zero, and a minimum "
    "std per feature in its own units."),
    ("Alert already open at the fault start (added after the first dev run, report of 2026-12-10 in "
    "results/dev-dev-20261210T070000, by owner decision): a fault is marked when its detector had an alarm "
    "in the 5 minutes before the fault started, so the simulated alert was still open when the fault began. "
    "Such a fault raises no new alert (duplicate suppression), and an alarm during it is not caused by the "
    "fault. Recall is therefore shown both ways: all detections, and only detections of faults without an "
    "alert already open. Reason: a read-only diagnosis of the first dev run found the z-score already "
    "alarming before many of the faults it 'detected', because memory on the VMs sat far below its "
    "training mean. This is reported for every detector; it is not a lock criterion and does not change "
    "how the candidate is chosen."),
    ("Every detector is locked on dev and run once on the test split; nothing is tuned on test. The "
    "LSTM and each z-score variant are locked at their own setting chosen on dev (each variant's own "
    "dev candidate, never the LSTM's setting); the static rules have no setting to tune."),
    ("Static-rule baseline: the owner-approved METRIC_THRESHOLD rules (eval/static_rules.json, checked "
    "against the database when the snapshot is taken), each evaluated as the live engine does (every "
    "reading in the last durationSeconds breaches; a null or no reading skips). The rule set is one "
    "detector per server that alarms when any rule fires (k = 1; durationSeconds already asks for a "
    "lasting breach). Live, each rule raises its own alert, so live alert counts can be higher."),
]


def limitations(validation_windows: dict, rules: list[dict] | None = None) -> list[str]:
    counts = ", ".join(f"{name} {n}" for name, n in sorted(validation_windows.items()))
    no_cross = [r["name"] for r in rules or [] if r.get("cross_check") is False]
    rule_notes = [
        ("Static rules, known live-engine weakness (copied on purpose, to fix after the evaluation): a "
        "rule 'for 60 s' fires when every reading in the last durationSeconds breaches, even when that "
        "window holds a single reading (for example right after a data gap). The live engine asks for no "
        "minimum number of readings; a fix would require one."),
        ("Static rules are the approved list as of the snapshot. The Rule table keeps no edit history, so "
        "earlier edits cannot be seen in the data."
        + (f" Changed during the dev period, so left out of the real-alert cross-check: {', '.join(no_cross)}."
           if no_cross else "")),
    ] if rules else []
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
        ("Check timing: the simulation evaluates each check exactly at :00 or :30, but a live check runs "
        "its database queries one after another and can read the data up to about 25 s after the tick "
        "(seen in the real-alert cross-check: one alert was created 25 s after its tick). Live and "
        "simulated alerts can therefore differ by one check (30 s); alert counts are essentially unaffected."),
        ("Live alerts never resolve by themselves (known issue K13, to fix after the evaluation). One stale "
        "OPEN alert silently blocks every new alert of that rule on that server until someone resolves its "
        "incident: during the dev period, alerts left open since 2026-12-05 and 2026-12-07 blocked 6 of 8 "
        "static-rule firing starts. The simulation instead closes an alert after more than 5 minutes "
        "without an alarm (assumption 2), so it counts the alerts an operator would see if alerts were "
        "resolved; the live system as run showed fewer."),
        *rule_notes,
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


def _open(c) -> str:
    o = c["alert_open_at_start"]
    return f"{o['faults']} ({o['detected']} detected)"


def _sep(columns: int) -> str:
    return "|---" * columns + "|"


def _grid(cells, names) -> list[str]:
    out = [("| Setting | Thresholds | Recall [95 % CI] | High-intensity recall | Recall, no alert open at start | "
            "High-intensity, no alert open | Faults with an alert already open | Median delay | False alarms "
            "(alerts) | Raw alarms | Normal h | False alarms / server-day [95 % CI] | Lock criteria |"), _sep(13)]
    for c in cells:
        thr = ", ".join(f"{name[-2:]} {v:.6f}" for name, v in
                        sorted((names.get(s, s[:8]), v) for s, v in c["thresholds"].items()))
        out.append(f"| {c['key']} | {thr} | {_pct(c['recall'])} | {_pct(c['high_recall'])} | "
                   f"{_pct(c['recall_alert_not_open'])} | {_pct(c['high_recall_alert_not_open'])} | {_open(c)} | "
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
    out += ["", "| Event | VM | Kind | Type | Intensity | Status | Detected | Alert open at start | Delay | Alarms |",
            _sep(10)]
    for e in res["events"]:
        det = "–" if e["detected"] is None else ("yes" if e["detected"] else "no")
        opened = "–" if e["alert_open_at_start"] is None else ("yes" if e["alert_open_at_start"] else "no")
        out.append(f"| {e['id']} | {e['server_name']} | {e['kind']} | {e['fault_type'] or '–'} | "
                   f"{e['intensity'] or '–'} | {e['status']} | {det} | {opened} | {_delay(e['delay_s'])} | "
                   f"{e['alarms']} |")
    return out + [""]


def _results_row(label: str, c: dict) -> str:
    return (f"| {label} | {_pct(c['recall'])} | {_pct(c['high_recall'])} | {_pct(c['recall_alert_not_open'])} | "
            f"{_pct(c['high_recall_alert_not_open'])} | {_open(c)} | {_delay(c['median_delay_s'])} | "
            f"{c['alerts']} | {c['alarms']} | {c['normal_hours']:.2f} | {_rate(c['false_alarms_per_server_day'])} | "
            f"{_criteria(c['criteria'])} |")


RESULTS_HEADER = ("Recall [95 % CI] | High-intensity recall | Recall, no alert open at start | High-intensity, no "
                  "alert open | Faults with an alert already open | Median delay | False alarms (alerts) | Raw alarms | "
                  "Normal h | False alarms / server-day [95 % CI] | Lock criteria |")
RESULTS_COLUMNS = 11


def _baselines(b: dict, names: dict, zscore_locked: dict | None = None) -> list[str]:
    out = ["## Baselines: same checks, same scoring code", "",
           ("Every detector is scored on the LSTM's own live checks with the same events, normal time and "
            "simulated alerts (assumptions below). Comparison on the main view:"), "",
           "| Detector | Role | Setting | " + RESULTS_HEADER, _sep(RESULTS_COLUMNS + 3)]
    for c in b["comparison"]:
        out.append(_results_row(f"{c['detector']} | {c['role']} | {c['key']}", c))

    sr = b["static_rules"]
    out += ["", "### Static rules", "", "| Rule | Metric | Operator | Threshold | For | Real-alert cross-check |",
            "|---|---|---|---|---|---|"]
    for rule in sr["rules"]:
        cross = {True: "yes", False: "no"}.get(rule.get("cross_check"), "–")
        out.append(f"| {rule['name']} | {rule['metricField']} | {rule['operator']} | {rule['threshold']:g} | "
                   f"{rule['durationSeconds']} s | {cross} |")
    out += ["", "Each rule alone (main view):", "", "| Rule | " + RESULTS_HEADER, _sep(RESULTS_COLUMNS + 1)]
    out += [_results_row(c["key"], c) for c in sr["main"]["per_rule"]]
    out += ["", "Secondary view (every reading):", "", "| Detector | " + RESULTS_HEADER,
            _sep(RESULTS_COLUMNS + 1), _results_row("Static rules", sr["secondary"]["cell"]), ""]
    out += _detail("static rules (any approved rule)", sr["main"]["details"], names)

    z = b["zscore"]
    feats = list(next(iter(z["servers"].values()))["std"]) if z["servers"] else []
    out += ["### z-score", "", f"Score: {z['score']}.", "",
            ("Training std per feature, in the feature's own units (log1p units for byte rates), and the "
             "minimum std of the second variant:"), "",
            "| Server | " + " | ".join(feats) + " | Minimum std used for |", "|---" * (len(feats) + 2) + "|",
            "| (minimum std) | " + " | ".join(f"{z['min_std'][f]:g}" for f in feats) + " | |"]
    for sid, s in sorted(z["servers"].items(), key=lambda kv: names.get(kv[0], kv[0])):
        out.append(f"| {names.get(sid, sid[:8])} | " + " | ".join(f"{s['std'][f]:.4g}" for f in feats)
                   + f" | {', '.join(s['min_std_used_for']) or 'none'} |")
    for v in z["variants"].values():
        main = v["main"]
        if zscore_locked:
            line = f"Locked setting evaluated (this variant's own, chosen on dev): **{main['cells'][0]['key']}**"
        else:
            line = f"Candidate: **{main['candidate']}**" if main["candidate"] else "Candidate: none."
        out += ["", f"#### {v['name']}", "", line, ""]
        out += _grid(main["cells"], names) + [""]
        for key, res in main["details"].items():
            out += _detail(f"{v['name']}, {key}", res, names)
        out += [f"Secondary view (every reading), {v['name']}:", ""] + _grid(v["secondary"]["cells"], names) + [""]
    return out


def render_markdown(r: dict) -> str:
    names = r["server_names"]
    inp = r["inputs"]
    out = [f"# Stage 2 LSTM evaluation: {r['split']} split" + (" (final)" if r["final"] else "")
           + (f", report revision {r['revision']}" if r.get("revision") else ""), "",
           "Generated by `eval/evaluate.py` from `report.json` in this folder; every number below is in it.", "",
           "## Inputs", "", "| Input | File | sha256 |", "|---|---|---|",
           f"| Metric snapshot | {inp['snapshot']['file']} | `{inp['snapshot']['sha256']}` |",
           f"| Labels | {inp['labels']['file']} | `{inp['labels']['sha256']}` |"]
    if "unlabelled_load" in inp:
        out.append(f"| Unlabelled load | {inp['unlabelled_load']['file']} | `{inp['unlabelled_load']['sha256']}` |")
    if "static_rules" in inp:
        out.append(f"| Approved static rules | {inp['static_rules']['file']} | `{inp['static_rules']['sha256']}` |")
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
    if "baselines" in r:
        out += [""] + _baselines(r["baselines"], names, r["grid"].get("zscore_locked"))
    out += ["", "## Coverage (M3 rule 7)", "", "| Event | VM | Kind | Type | Intensity | Status | Reason |",
            "|---|---|---|---|---|---|---|"]
    for e in r["coverage"]:
        out.append(f"| {e['id']} | {e['server_name']} | {e['kind']} | {e['fault_type'] or '–'} | "
                   f"{e['intensity'] or '–'} | {e['status']} | {e['reason'] or ''} |")
    out += ["", "## Assumptions", ""] + [f"{i}. {a}" for i, a in enumerate(r["assumptions"], 1)]
    out += ["", "## Known limitations", ""] + [f"- {x}" for x in r["limitations"]]
    return "\n".join(out) + "\n"
