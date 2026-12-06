from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image
from pyproj import Transformer
import rasterio
from rasterio.features import rasterize
from shapely.geometry import shape
from shapely.ops import transform as shapely_transform
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset

from app.core.config import get_settings
from ml.dataset import apply_spatial_and_color_augmentations, load_hotosm_vhr_samples
from ml.model_loader import IMAGENET_MEAN, IMAGENET_STD, get_model_manager

logger = logging.getLogger(__name__)


class DINOv3ResidualRefiner(nn.Module):
    """
    Fine-tuning residual calibration head layered directly onto `hotosm/dinov3s-buildings`
    [3-channel logits] + [3-channel normalized RGB].
    Initialized so epoch-0 output equals the pretrained DINOv3-S extent logit (`x[:, 5:6]`).
    """

    def __init__(self, hidden_ch: int = 32) -> None:
        super().__init__()
        self.net = nn.Sequential(
            nn.Conv2d(6, hidden_ch, kernel_size=3, padding=1, bias=False),
            nn.BatchNorm2d(hidden_ch),
            nn.GELU(),
            nn.Conv2d(hidden_ch, hidden_ch, kernel_size=3, padding=1, bias=False),
            nn.BatchNorm2d(hidden_ch),
            nn.GELU(),
            nn.Conv2d(hidden_ch, 1, kernel_size=1),
        )
        # Zero-init final residual projection so initial behavior == pretrained hotosm/dinov3s-buildings
        nn.init.zeros_(self.net[-1].weight)
        nn.init.zeros_(self.net[-1].bias)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        # x[:, 0:3] = normalized RGB, x[:, 3:6] = DINOv3-S logits [ch0=building, ch1=boundary, ch2=background]
        base_building_logit = x[:, 3:4, :, :]
        return base_building_logit + self.net(x)


class DINOv3PrecomputedLogitDataset(Dataset):
    """Dataset yielding 6-channel [RGB_norm, dinov3s_logits] tensors paired with binary masks."""

    def __init__(self, samples: list[dict[str, Any]], tile_size: int = 256, train: bool = True) -> None:
        self.samples = samples
        self.tile_size = tile_size
        self.train = train
        self.mgr = get_model_manager()
        self.mgr.load_onnx_session()

    def __len__(self) -> int:
        return len(self.samples)

    def __getitem__(self, idx: int) -> tuple[torch.Tensor, torch.Tensor]:
        item = self.samples[idx]
        img = item["image"]
        msk = item["mask"]
        if not isinstance(img, Image.Image):
            img = Image.open(img)
        if not isinstance(msk, Image.Image):
            msk = Image.open(msk)

        img = img.convert("RGB").resize((self.tile_size, self.tile_size), Image.Resampling.BILINEAR)
        msk = msk.convert("L").resize((self.tile_size, self.tile_size), Image.Resampling.NEAREST)
        img, msk = apply_spatial_and_color_augmentations(img, msk, train=self.train)

        rgb_u8 = np.asarray(img, dtype=np.uint8)
        dino_logits = self.mgr.predict_tile_logits(rgb_u8)  # (3, 256, 256)
        rgb_norm = np.transpose((rgb_u8.astype(np.float32) / 255.0 - IMAGENET_MEAN) / IMAGENET_STD, (2, 0, 1))
        feat6 = np.concatenate([rgb_norm, dino_logits], axis=0).astype(np.float32)

        msk_arr = (np.asarray(msk, dtype=np.float32) > 127.0).astype(np.float32)
        return torch.from_numpy(feat6), torch.from_numpy(msk_arr).unsqueeze(0)


def select_device(prefer_mps: bool = True, prefer_cuda: bool = True) -> torch.device:
    if prefer_cuda and torch.cuda.is_available():
        return torch.device("cuda")
    if prefer_mps and getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


def dice_bce_loss(logits: torch.Tensor, targets: torch.Tensor) -> torch.Tensor:
    bce = F.binary_cross_entropy_with_logits(logits, targets)
    probs = torch.sigmoid(logits)
    smooth = 1e-5
    inter = (probs * targets).sum(dim=(2, 3))
    union = probs.sum(dim=(2, 3)) + targets.sum(dim=(2, 3))
    dice = 1.0 - ((2.0 * inter + smooth) / (union + smooth)).mean()
    return 0.5 * bce + 0.5 * dice


def compute_segmentation_metrics(
    logits: torch.Tensor, targets: torch.Tensor, threshold: float = 0.4371
) -> dict[str, float]:
    probs = torch.sigmoid(logits)
    preds = (probs >= threshold).float()
    tp = (preds * targets).sum().item()
    fp = (preds * (1.0 - targets)).sum().item()
    fn = ((1.0 - preds) * targets).sum().item()
    iou = tp / max(tp + fp + fn, 1e-6)
    dice = (2.0 * tp) / max(2.0 * tp + fp + fn, 1e-6)
    precision = tp / max(tp + fp, 1e-6)
    recall = tp / max(tp + fn, 1e-6)
    pos_conf = probs[preds > 0.5].mean().item() if (preds > 0.5).any() else 0.0
    return {
        "iou": iou,
        "dice": dice,
        "precision": precision,
        "recall": recall,
        "mean_confidence": pos_conf,
    }


def build_region_specific_samples_from_aois(aoi_records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Convert user-labelled / verified building polygons + GeoTIFF mosaics stored in MySQL
    into 256x256 region-specific (image, mask) training pairs.
    """
    samples: list[dict[str, Any]] = []
    for rec in aoi_records:
        geotiff_path = Path(rec["mosaic_geotiff_path"])
        polygons = rec.get("building_polygons", [])
        if not geotiff_path.exists() or not polygons:
            continue
        with rasterio.open(geotiff_path) as src:
            img_bands = src.read([1, 2, 3])
            rgb = np.transpose(img_bands, (1, 2, 0))
            to_src = Transformer.from_crs("EPSG:4326", src.crs, always_xy=True)
            geoms_crs = [shapely_transform(to_src.transform, shape(p)) for p in polygons]
            mask_arr = rasterize(
                [(g, 255) for g in geoms_crs],
                out_shape=(src.height, src.width),
                transform=src.transform,
                fill=0,
                dtype="uint8",
            )
            h, w, _ = rgb.shape
            for y in range(0, max(1, h - 255), 192):
                for x in range(0, max(1, w - 255), 192):
                    chip_rgb = rgb[y : y + 256, x : x + 256]
                    chip_msk = mask_arr[y : y + 256, x : x + 256]
                    if chip_rgb.shape[:2] != (256, 256) or np.sum(chip_msk > 0) < 32:
                        continue
                    samples.append(
                        {
                            "image": Image.fromarray(chip_rgb),
                            "mask": Image.fromarray(chip_msk),
                            "tile_id": f"region_{rec['aoi_id']}_{y}_{x}",
                            "country": "region_specific",
                            "attribution": "Platform Region-Specific Labelled AOI (ODbL / User Verified)",
                        }
                    )
    return samples


def _evaluate_loader(
    model: nn.Module, loader: DataLoader, device: torch.device, threshold: float
) -> tuple[float, dict[str, float]]:
    model.eval()
    val_loss = 0.0
    total_n = 0
    tp = fp = fn = 0.0
    confs: list[float] = []
    with torch.no_grad():
        for feats, masks in loader:
            feats = feats.to(device)
            masks = masks.to(device)
            logits = model(feats)
            val_loss += float(dice_bce_loss(logits, masks).item()) * feats.size(0)
            total_n += feats.size(0)
            probs = torch.sigmoid(logits).cpu()
            preds = (probs >= threshold).float()
            t_cpu = masks.cpu()
            tp += float((preds * t_cpu).sum().item())
            fp += float((preds * (1.0 - t_cpu)).sum().item())
            fn += float(((1.0 - preds) * t_cpu).sum().item())
            if (preds > 0.5).any():
                confs.append(float(probs[preds > 0.5].mean().item()))

    metrics = {
        "iou": round(tp / max(tp + fp + fn, 1e-6), 4),
        "dice": round((2.0 * tp) / max(2.0 * tp + fp + fn, 1e-6), 4),
        "precision": round(tp / max(tp + fp, 1e-6), 4),
        "recall": round(tp / max(tp + fn, 1e-6), 4),
        "mean_confidence": round(float(np.mean(confs)), 4) if confs else 0.0,
    }
    return round(val_loss / max(1, total_n), 4), metrics


def run_finetuning_job(
    max_train_samples: int = 32,
    max_val_samples: int = 16,
    epochs: int = 3,
    batch_size: int = 4,
    learning_rate: float = 5e-4,
    region_samples: list[dict[str, Any]] | None = None,
    export_onnx: bool = True,
    progress_cb: Callable[[int, str], None] | None = None,
) -> dict[str, Any]:
    """
    Fine-tune `hotosm/dinov3s-buildings` predictions via a zero-init residual calibration head
    on Apple Silicon MPS using strict non-overlapping `train` and `validation` splits of
    `hotosm/vhr-building-segmentation` + region-specific AOI chips.
    """
    settings = get_settings()
    device = select_device(prefer_mps=settings.PREFER_MPS, prefer_cuda=settings.PREFER_CUDA)
    mgr = get_model_manager()
    mgr.load_onnx_session()

    if progress_cb:
        progress_cb(10, "Streaming train & held-out validation splits from hotosm/vhr-building-segmentation")

    train_samples, train_meta = load_hotosm_vhr_samples("train", max_samples=max_train_samples)
    val_samples, val_meta = load_hotosm_vhr_samples("validation", max_samples=max_val_samples)

    region_count = 0
    if region_samples:
        train_samples.extend(region_samples)
        region_count = len(region_samples)

    if len(train_samples) < 2 or len(val_samples) < 1:
        raise RuntimeError("Insufficient training/validation samples fetched from dataset.")

    train_ds = DINOv3PrecomputedLogitDataset(train_samples, tile_size=256, train=True)
    val_ds = DINOv3PrecomputedLogitDataset(val_samples, tile_size=256, train=False)

    train_loader = DataLoader(train_ds, batch_size=batch_size, shuffle=True, num_workers=0)
    val_loader = DataLoader(val_ds, batch_size=batch_size, shuffle=False, num_workers=0)

    model = DINOv3ResidualRefiner(hidden_ch=32).to(device)
    # Epoch 0 baseline == untouched pretrained hotosm/dinov3s-buildings
    baseline_val_loss, baseline_metrics = _evaluate_loader(
        model, val_loader, device, settings.CV_PROBABILITY_THRESHOLD
    )

    optimizer = torch.optim.AdamW(model.parameters(), lr=learning_rate, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max(1, epochs))

    history: list[dict[str, Any]] = []
    best_val_iou = baseline_metrics["iou"]
    best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}

    for epoch in range(1, epochs + 1):
        if progress_cb:
            pct = 20 + int((epoch - 1) / max(1, epochs) * 65)
            progress_cb(pct, f"Training epoch {epoch}/{epochs} on {device}")
        model.train()
        train_loss = 0.0
        for feats, masks in train_loader:
            feats = feats.to(device)
            masks = masks.to(device)
            optimizer.zero_grad()
            logits = model(feats)
            loss = dice_bce_loss(logits, masks)
            loss.backward()
            optimizer.step()
            train_loss += float(loss.item()) * feats.size(0)
        scheduler.step()
        train_loss /= max(1, len(train_ds))

        val_loss, val_metrics = _evaluate_loader(model, val_loader, device, settings.CV_PROBABILITY_THRESHOLD)
        if val_metrics["iou"] >= best_val_iou:
            best_val_iou = val_metrics["iou"]
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}

        history.append(
            {
                "epoch": epoch,
                "train_loss": round(train_loss, 4),
                "val_loss": val_loss,
                **val_metrics,
            }
        )

    model.load_state_dict(best_state)
    _, final_val_metrics = _evaluate_loader(model, val_loader, device, settings.CV_PROBABILITY_THRESHOLD)

    ckpt_dir = settings.MODEL_CACHE_DIR / "checkpoints"
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    ckpt_out = ckpt_dir / f"dinov3s_finetuned_{ts}.pt"
    torch.save(
        {
            "state_dict": best_state,
            "base_model": settings.HF_BUILDING_MODEL_ID,
            "dataset": settings.HF_TRAINING_DATASET_ID,
            "license": "CC-BY-4.0 / ODbL",
            "baseline_val_metrics": baseline_metrics,
            "finetuned_val_metrics": final_val_metrics,
            "history": history,
            "trained_at": datetime.now(timezone.utc).isoformat(),
        },
        ckpt_out,
    )

    onnx_out_path = None
    if export_onnx:
        model_cpu = model.to("cpu").eval()
        onnx_path = mgr.get_finetuned_onnx_path()
        dummy_in = torch.randn(1, 6, 256, 256)
        torch.onnx.export(
            model_cpu,
            dummy_in,
            str(onnx_path),
            input_names=["rgb_and_dinov3_logits"],
            output_names=["refined_logits"],
            opset_version=17,
            dynamic_axes={"rgb_and_dinov3_logits": {0: "batch"}, "refined_logits": {0: "batch"}},
        )
        onnx_out_path = str(onnx_path)
        mgr.reload_refiner()

    if progress_cb:
        progress_cb(95, "Saving fine-tuned checkpoint and manifest")

    from app.services.storage import AssetStorageService

    storage = AssetStorageService()
    ckpt_reg = storage.register_local_asset(
        ckpt_out,
        object_key=f"{settings.S3_PREFIX.rstrip('/')}/checkpoints/{ckpt_out.name}",
    )
    onnx_reg = (
        storage.register_local_asset(
            onnx_out_path,
            object_key=f"{settings.S3_PREFIX.rstrip('/')}/models/dinov3s_refiner.onnx",
        )
        if onnx_out_path
        else {}
    )

    out_dir = settings.DATA_DIR / "training"
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "status": "completed",
        "device": str(device),
        "base_model": settings.HF_BUILDING_MODEL_ID,
        "dataset": train_meta,
        "validation_dataset": val_meta,
        "region_specific_samples": region_count,
        "epochs": epochs,
        "baseline_pretrained_metrics": {**baseline_metrics, "val_loss": baseline_val_loss},
        "finetuned_metrics": final_val_metrics,
        "history": history,
        "saved_checkpoint": ckpt_reg.get("uri") or str(ckpt_out),
        "exported_onnx": onnx_reg.get("uri") or onnx_out_path,
        "storage_backend": ckpt_reg.get("storage_backend", settings.ASSET_STORAGE_BACKEND),
        "attribution": (
            "Base Model: hotosm/dinov3s-buildings (CC-BY-4.0). "
            "Dataset: hotosm/vhr-building-segmentation (CC-BY-4.0 / ODbL). "
            "OpenStreetMap labels © OpenStreetMap contributors."
        ),
    }
    manifest_file = out_dir / "latest_finetune_manifest.json"
    manifest_file.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    storage.register_local_asset(
        manifest_file,
        object_key=f"{settings.S3_PREFIX.rstrip('/')}/training/latest_finetune_manifest.json",
    )
    return manifest
