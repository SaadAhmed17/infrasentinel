"""Read-only: loss curves of the frozen models from config.json."""
import json
import os
from pathlib import Path

ART = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frozen_models")
NAMES = {"7a46cf07": "VM1", "1015919d": "VM2", "b7a48c13": "VM3"}
for sid in sorted((d for d in os.listdir(ART) if d[:8] in NAMES), key=lambda d: NAMES[d[:8]]):
    c = json.loads(Path(os.path.join(ART, sid, "config.json")).read_text(encoding="utf-8"))
    h = c["loss_history"]
    v = [e["val_loss"] for e in h]
    t = [e["train_loss"] for e in h]
    print(f"{NAMES[sid[:8]]}: epochs run {c['epochs_run']}, best epoch {c['best_epoch']}, best val {c['best_val_loss']:.6f}")
    for ep in (1, 5, 10, 20, 30, 40, 45, 50):
        if ep <= len(h):
            print(f"   epoch {ep:2d}: train {t[ep-1]:.6f}  val {v[ep-1]:.6f}")
    for a, b in ((30, 40), (40, 50)):
        if b <= len(h):
            print(f"   val change epochs {a}->{b}: {100 * (v[b-1] - v[a-1]) / v[a-1]:+.1f} %"
                  f" | train change {100 * (t[b-1] - t[a-1]) / t[a-1]:+.1f} %")
    last10 = v[-10:]
    print(f"   new best val in the last 10 epochs: {sum(1 for i, x in enumerate(v[-10:]) if x < min(v[:len(v) - 10 + i]))}")
