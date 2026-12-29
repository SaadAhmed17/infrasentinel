"""
Trains one LSTM-Autoencoder per server from artifacts/<serverId>/prepared/.

Changes in this version (Stage 1 reliability fixes):
1. The best checkpoint is now a real copy. Before, model.state_dict() returned
   references to the live weights, so "best" silently became "last epoch".
2. Fixed random seed, so the same data gives the same model and threshold.
3. Feature count comes from the prepared data (9 for Linux, fewer if a server
   lacks a metric), not a hard-coded 9.
4. One failing server no longer stops the others (artifacts/training_report.json).
5. config.json records what produced the model: features, data range, row
   counts, threshold method, seed, best epoch, and per-feature validation error.
6. Files are written atomically, config.json last, so the running AI service
   never loads a new model with an old scaler (it reloads when config.json changes).

Unchanged: model architecture (model.py), 20-step windows, hidden size 32, MSE
loss, early stopping, and the threshold strategy (P95 of validation error, no margin;
see lstm_config.py).
"""

import copy
import json
import os
import random
import shutil
import traceback
from datetime import datetime, timezone

import numpy as np
import torch
from torch import nn
from torch.utils.data import DataLoader, TensorDataset

import lstm_config as C
from model import LSTMAutoencoder


def set_seed(seed: int = C.SEED):
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)


def snapshot_state(model: nn.Module) -> dict:
    """An independent copy of the weights (fix for the aliasing bug)."""
    return copy.deepcopy(model.state_dict())


def compute_threshold(per_window_error: np.ndarray) -> float:
    return float(np.percentile(per_window_error, C.THRESHOLD_PERCENTILE) * C.THRESHOLD_MARGIN)


def _atomic_write_bytes(path: str, data: bytes):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def train_one_server(server_id: str, artifacts_dir: str | None = None, epochs: int = C.EPOCHS) -> dict:
    artifacts_dir = artifacts_dir or C.ARTIFACTS_DIR
    server_dir = os.path.join(artifacts_dir, server_id)
    prep_dir = os.path.join(server_dir, "prepared")

    with open(os.path.join(prep_dir, "meta.json")) as f:
        meta = json.load(f)
    train_seq = np.load(os.path.join(prep_dir, "train_sequences.npy"))
    val_seq = np.load(os.path.join(prep_dir, "val_sequences.npy"))
    num_features = len(meta["features"])

    print(f"\n{'=' * 60}\nTraining {server_id}: {num_features} features, "
          f"{len(train_seq)} train / {len(val_seq)} val windows\n{'=' * 60}")

    set_seed()
    train_tensor = torch.tensor(train_seq, dtype=torch.float32)
    val_tensor = torch.tensor(val_seq, dtype=torch.float32)
    generator = torch.Generator().manual_seed(C.SEED)
    train_loader = DataLoader(TensorDataset(train_tensor), batch_size=C.BATCH_SIZE,
                              shuffle=True, generator=generator)
    val_loader = DataLoader(TensorDataset(val_tensor),
                            batch_size=C.BATCH_SIZE, shuffle=False)

    model = LSTMAutoencoder(num_features=num_features,
                            window_size=C.WINDOW_SIZE, hidden_size=C.HIDDEN_SIZE)
    optimizer = torch.optim.Adam(model.parameters(), lr=C.LEARNING_RATE)
    loss_fn = nn.MSELoss()

    best_val_loss, best_epoch, best_state = float("inf"), 0, None
    epochs_without_improvement = 0
    history = []

    for epoch in range(1, epochs + 1):
        model.train()
        train_losses = []
        for (batch,) in train_loader:
            optimizer.zero_grad()
            loss = loss_fn(model(batch), batch)
            loss.backward()
            optimizer.step()
            train_losses.append(loss.item())

        model.eval()
        with torch.no_grad():
            val_losses = [loss_fn(model(b), b).item() for (b,) in val_loader]

        avg_train, avg_val = float(
            np.mean(train_losses)), float(np.mean(val_losses))
        history.append(
            {"epoch": epoch, "train_loss": avg_train, "val_loss": avg_val})
        print(
            f"Epoch {epoch:3d}/{epochs}  train_loss: {avg_train:.6f}  val_loss: {avg_val:.6f}")

        if avg_val < best_val_loss:
            best_val_loss, best_epoch = avg_val, epoch
            best_state = snapshot_state(model)
            epochs_without_improvement = 0
        else:
            epochs_without_improvement += 1
            if epochs_without_improvement >= C.PATIENCE:
                print(
                    f"Early stopping: no improvement for {C.PATIENCE} epochs")
                break

    model.load_state_dict(best_state)  # genuinely the best epoch now
    model.eval()
    with torch.no_grad():
        sq_err = ((model(val_tensor) - val_tensor) ** 2).numpy()
    per_window_error = sq_err.mean(axis=(1, 2))
    threshold = compute_threshold(per_window_error)
    # Per-feature validation error, saved now for explainable alerts later (Stage 4).
    per_feature_pct = np.percentile(sq_err.mean(
        axis=1), C.THRESHOLD_PERCENTILE, axis=0)

    print(f"Best epoch {best_epoch}, val_loss {best_val_loss:.6f}")
    print(f"Anomaly threshold = P{C.THRESHOLD_PERCENTILE} of validation error x "
          f"{C.THRESHOLD_MARGIN} = {threshold:.6f}")

    config = {
        "window_size": C.WINDOW_SIZE,
        "num_features": num_features,
        "hidden_size": C.HIDDEN_SIZE,
        "features": meta["features"],
        "skewed_features": meta["skewed_features"],
        "max_gap_seconds": C.MAX_GAP_SECONDS,
        "anomaly_threshold": threshold,
        "threshold_method": f"P{C.THRESHOLD_PERCENTILE} of validation window error x {C.THRESHOLD_MARGIN}",
        "validation_error_p50": float(np.percentile(per_window_error, 50)),
        f"validation_error_p{C.THRESHOLD_PERCENTILE}": float(np.percentile(per_window_error, C.THRESHOLD_PERCENTILE)),
        f"per_feature_val_error_p{C.THRESHOLD_PERCENTILE}": dict(zip(meta["features"], map(float, per_feature_pct))),
        "best_epoch": best_epoch,
        "epochs_run": len(history),
        "best_val_loss": best_val_loss,
        "seed": C.SEED,
        "data": {k: meta[k] for k in ("data_start", "data_end", "rows_total", "rows_usable",
                                      "train_windows", "val_windows", "segments_used")}
        | {"rows_excluded": meta.get("rows_excluded", 0)},  # 0 for data prepared before exclusions
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "loss_history": history,
    }

    # Write weights and scaler first, config.json last (the AI service reloads on config change).
    model_tmp = os.path.join(server_dir, "model.pt.tmp")
    torch.save(model.state_dict(), model_tmp)
    os.replace(model_tmp, os.path.join(server_dir, "model.pt"))
    shutil.copyfile(os.path.join(prep_dir, "scaler.pkl"),
                    os.path.join(server_dir, "scaler.pkl.tmp"))
    os.replace(os.path.join(server_dir, "scaler.pkl.tmp"),
               os.path.join(server_dir, "scaler.pkl"))
    _atomic_write_bytes(os.path.join(server_dir, "config.json"),
                        json.dumps(config, indent=2).encode())

    print(f"Saved model, scaler and config to {server_dir}")
    return config


def run_all(artifacts_dir: str | None = None, epochs: int = C.EPOCHS) -> dict:
    artifacts_dir = artifacts_dir or C.ARTIFACTS_DIR
    report = {}
    server_ids = sorted(
        d for d in os.listdir(artifacts_dir)
        if os.path.isfile(os.path.join(artifacts_dir, d, "prepared", "meta.json"))
    )
    for sid in server_ids:
        try:
            cfg = train_one_server(sid, artifacts_dir, epochs=epochs)
            report[sid] = {"status": "trained", "threshold": cfg["anomaly_threshold"],
                           "best_epoch": cfg["best_epoch"], "features": cfg["num_features"]}
        except Exception as e:  # noqa: BLE001 - one bad server must not stop the rest
            report[sid] = {"status": "failed",
                           "reason": f"{type(e).__name__}: {e}"}
            print(f"[failed] {sid}: {e}")
            traceback.print_exc()

    with open(os.path.join(artifacts_dir, "training_report.json"), "w") as f:
        json.dump({"generated_at": datetime.now(
            timezone.utc).isoformat(), "servers": report}, f, indent=2)
    return report


def main(argv=None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="Train one LSTM autoencoder per prepared server")
    ap.add_argument("--artifacts-dir", default=C.ARTIFACTS_DIR,
                    help="folder with <server>/prepared/ (e.g. artifacts_candidate for a candidate model)")
    ap.add_argument("--epochs", type=int, default=C.EPOCHS,
                    help=f"maximum epochs (default {C.EPOCHS}); early stopping still applies")
    args = ap.parse_args(argv)
    run_all(args.artifacts_dir, epochs=args.epochs)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
