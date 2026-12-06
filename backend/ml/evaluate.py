from datetime import datetime, timezone
import json
from typing import Any, Literal

import numpy as np

from app.core.config import get_settings
from ml.dataset import load_hotosm_vhr_samples
from ml.model_loader import get_model_manager


def compute_binary_metrics(prob_map: np.ndarray, gt_mask: np.ndarray, threshold: float = 0.4371) -> dict[str, float]:
    """Compute IoU, Dice, Precision, Recall, and Mean Confidence on a single probability/mask pair."""
    pred = prob_map >= threshold
    gt = gt_mask > 0.5
    tp = float(np.sum(pred & gt))
    fp = float(np.sum(pred & (~gt)))
    fn = float(np.sum((~pred) & gt))
    iou = tp / max(tp + fp + fn, 1e-6)
    dice = (2.0 * tp) / max(2.0 * tp + fp + fn, 1e-6)
    precision = tp / max(tp + fp, 1e-6)
    recall = tp / max(tp + fn, 1e-6)
    pos_conf = float(np.mean(prob_map[pred])) if np.any(pred) else 0.0
    return {
        "iou": iou,
        "dice": dice,
        "precision": precision,
        "recall": recall,
        "mean_confidence": pos_conf,
    }


def evaluate_on_vhr_validation(
    model_variant: Literal["pretrained", "finetuned"] = "pretrained",
    max_samples: int = 24,
    threshold: float | None = None,
    split: str = "validation",
) -> dict[str, Any]:
    """
    Evaluate pretrained `hotosm/dinov3s-buildings` or fine-tuned variant on a strict
    held-out split (`validation` or `test`) of `hotosm/vhr-building-segmentation`.
    """
    settings = get_settings()
    thresh = threshold or settings.CV_PROBABILITY_THRESHOLD
    mgr = get_model_manager()
    mgr.load_onnx_session()

    samples, meta = load_hotosm_vhr_samples(split=split, max_samples=max_samples)
    if not samples:
        raise RuntimeError(f"No samples retrieved from {settings.HF_TRAINING_DATASET_ID} ({split}).")

    per_sample: list[dict[str, Any]] = []
    agg = {"iou": 0.0, "dice": 0.0, "precision": 0.0, "recall": 0.0, "mean_confidence": 0.0}
    tp_total = fp_total = fn_total = 0.0
    confs: list[float] = []

    for row in samples:
        img = np.asarray(row["image"].convert("RGB").resize((256, 256)), dtype=np.uint8)
        msk = (np.asarray(row["mask"].convert("L").resize((256, 256)), dtype=np.float32) > 127.0).astype(np.float32)
        prob = mgr.predict_tile(img, model_variant=model_variant)
        m = compute_binary_metrics(prob, msk, threshold=thresh)
        for k in agg:
            agg[k] += m[k]

        pred = prob >= thresh
        gt = msk > 0.5
        tp_total += float(np.sum(pred & gt))
        fp_total += float(np.sum(pred & (~gt)))
        fn_total += float(np.sum((~pred) & gt))
        if np.any(pred):
            confs.append(float(np.mean(prob[pred])))

        per_sample.append(
            {
                "tile_id": row.get("tile_id"),
                "country": row.get("country"),
                **{k: round(v, 4) for k, v in m.items()},
            }
        )

    n = len(samples)
    macro = {k: round(v / n, 4) for k, v in agg.items()}
    micro_iou = round(tp_total / max(tp_total + fp_total + fn_total, 1e-6), 4)
    micro_dice = round((2.0 * tp_total) / max(2.0 * tp_total + fp_total + fn_total, 1e-6), 4)
    micro_precision = round(tp_total / max(tp_total + fp_total, 1e-6), 4)
    micro_recall = round(tp_total / max(tp_total + fn_total, 1e-6), 4)

    report = {
        "model_id": settings.HF_BUILDING_MODEL_ID,
        "model_variant": model_variant,
        "execution_backend": mgr.execution_provider,
        "dataset": meta,
        "threshold": thresh,
        "evaluated_samples": n,
        "macro_metrics": macro,
        "micro_metrics": {
            "iou": micro_iou,
            "dice": micro_dice,
            "precision": micro_precision,
            "recall": micro_recall,
            "mean_confidence": round(float(np.mean(confs)), 4) if confs else 0.0,
        },
        "samples": per_sample[:10],
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
    }

    out_dir = settings.DATA_DIR / "training"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"eval_{model_variant}_{split}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
