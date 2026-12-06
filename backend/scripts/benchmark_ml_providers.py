"""
Benchmark ONNX Runtime `CPUExecutionProvider` (cloud Linux container baseline) vs.
`CoreMLExecutionProvider` (Apple Silicon Mac dev) on identical held-out tiles of
`hotosm/vhr-building-segmentation` (`validation` split).
"""
import json
from pathlib import Path
import resource
import sys
import time
from typing import Any

import numpy as np
import onnxruntime as ort

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from ml.dataset import load_hotosm_vhr_samples
from ml.evaluate import compute_binary_metrics
from ml.model_loader import get_model_manager


def run_provider_bench(provider_mode: str, samples: list[dict[str, Any]], threshold: float = 0.4371) -> dict[str, Any]:
    mgr = get_model_manager()
    mgr.reset_sessions()

    t_load0 = time.perf_counter()
    sess = mgr.load_onnx_session(provider_override=provider_mode)
    mgr.onnx_session = sess
    mgr.execution_provider = (sess.get_providers() or ["CPUExecutionProvider"])[0]
    load_ms = (time.perf_counter() - t_load0) * 1000.0

    # Warm-up 1 tile so cold graph/partition compilation is measured separately
    first_img = np.asarray(samples[0]["image"].convert("RGB").resize((256, 256)), dtype=np.uint8)
    t_warm0 = time.perf_counter()
    _ = mgr.predict_tile(first_img, model_variant="pretrained")
    warmup_ms = (time.perf_counter() - t_warm0) * 1000.0

    per_chip_ms: list[float] = []
    tp = fp = fn = 0.0
    for row in samples:
        img = np.asarray(row["image"].convert("RGB").resize((256, 256)), dtype=np.uint8)
        msk = (np.asarray(row["mask"].convert("L").resize((256, 256)), dtype=np.float32) > 127.0).astype(np.float32)
        t0 = time.perf_counter()
        prob = mgr.predict_tile(img, model_variant="pretrained")
        per_chip_ms.append((time.perf_counter() - t0) * 1000.0)
        pred = prob >= threshold
        gt = msk > 0.5
        tp += float(np.sum(pred & gt))
        fp += float(np.sum(pred & (~gt)))
        fn += float(np.sum((~pred) & gt))

    sorted_ms = sorted(per_chip_ms)
    rss_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024), 2)
    return {
        "requested_mode": provider_mode,
        "active_provider": mgr.execution_provider,
        "tiles_evaluated": len(samples),
        "cold_session_load_ms": round(load_ms, 2),
        "first_inference_warmup_ms": round(warmup_ms, 2),
        "mean_ms_per_chip": round(float(np.mean(per_chip_ms)), 2),
        "p50_ms_per_chip": round(sorted_ms[len(sorted_ms) // 2], 2),
        "p95_ms_per_chip": round(sorted_ms[min(len(sorted_ms) - 1, int(len(sorted_ms) * 0.95))], 2),
        "micro_iou": round(tp / max(tp + fp + fn, 1e-6), 4),
        "micro_dice": round((2.0 * tp) / max(2.0 * tp + fp + fn, 1e-6), 4),
        "process_peak_rss_mb": rss_mb,
    }


def main() -> None:
    available = ort.get_available_providers()
    samples, meta = load_hotosm_vhr_samples(split="validation", max_samples=16)

    modes = ["cpu"]
    if "CoreMLExecutionProvider" in available:
        modes.append("coreml")
    if "CUDAExecutionProvider" in available:
        modes.append("cuda")

    results = []
    for mode in modes:
        print(f"Benchmarking ONNX provider={mode} on {len(samples)} validation tiles...", flush=True)
        res = run_provider_bench(mode, samples)
        results.append(res)
        print(
            f"  -> provider={res['active_provider']} | mean={res['mean_ms_per_chip']} ms/chip "
            f"| p95={res['p95_ms_per_chip']} ms | IoU={res['micro_iou']} | Dice={res['micro_dice']}",
            flush=True,
        )

    out_dir = BACKEND_DIR / "benchmarks"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "phase5_provider_benchmark.json"
    out_file.write_text(
        json.dumps({"available_providers": available, "dataset": meta, "results": results}, indent=2),
        encoding="utf-8",
    )
    print(f"Saved provider benchmark to {out_file}")


if __name__ == "__main__":
    main()
