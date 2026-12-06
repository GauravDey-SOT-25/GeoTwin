import random
from typing import Any
import numpy as np
from PIL import Image, ImageEnhance
import torch
from torch.utils.data import Dataset

from app.core.config import get_settings

IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


def apply_spatial_and_color_augmentations(
    image: Image.Image, mask: Image.Image, train: bool = True
) -> tuple[Image.Image, Image.Image]:
    """Apply geometric and photometric augmentations for VHR aerial building segmentation."""
    if not train:
        return image, mask

    if random.random() < 0.5:
        image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        mask = mask.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if random.random() < 0.5:
        image = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        mask = mask.transpose(Image.Transpose.FLIP_TOP_BOTTOM)

    k_rot = random.randint(0, 3)
    if k_rot > 0:
        angle = k_rot * 90
        image = image.rotate(angle)
        mask = mask.rotate(angle)

    if random.random() < 0.6:
        image = ImageEnhance.Brightness(image).enhance(random.uniform(0.85, 1.15))
        image = ImageEnhance.Contrast(image).enhance(random.uniform(0.85, 1.15))
        image = ImageEnhance.Color(image).enhance(random.uniform(0.85, 1.15))

    return image, mask


class VHRBuildingDataset(Dataset):
    """
    PyTorch Dataset combining `hotosm/vhr-building-segmentation` (CC-BY-4.0 / ODbL)
    and optional region-specific local chips/masks generated from platform AOIs.
    """

    def __init__(
        self,
        samples: list[dict[str, Any]],
        tile_size: int = 256,
        train: bool = True,
    ) -> None:
        self.samples = samples
        self.tile_size = tile_size
        self.train = train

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

        img_arr = np.asarray(img, dtype=np.float32) / 255.0
        img_arr = (img_arr - IMAGENET_MEAN) / IMAGENET_STD
        img_tensor = torch.from_numpy(np.transpose(img_arr, (2, 0, 1))).float()

        msk_arr = (np.asarray(msk, dtype=np.float32) > 127.0).astype(np.float32)
        msk_tensor = torch.from_numpy(msk_arr).unsqueeze(0).float()
        return img_tensor, msk_tensor


def load_hotosm_vhr_samples(
    split: str = "train",
    max_samples: int = 64,
    balanced: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    Stream a balanced subset of `hotosm/vhr-building-segmentation` from Hugging Face
    (positive building tiles + negative background tiles) without exhausting local disk space.
    """
    from datasets import load_dataset

    settings = get_settings()
    ds = load_dataset(
        settings.HF_TRAINING_DATASET_ID,
        split=split,
        streaming=True,
        token=settings.HF_TOKEN or None,
    )

    pos_target = int(round(max_samples * 0.75)) if balanced else max_samples
    neg_target = max_samples - pos_target if balanced else max_samples

    pos_samples: list[dict[str, Any]] = []
    neg_samples: list[dict[str, Any]] = []
    countries: set[str] = set()

    for i, row in enumerate(ds):
        if i >= max_samples * 25:  # Cap stream scan to keep local execution fast
            break
        if row.get("image") is None or row.get("mask") is None:
            continue
        num_b = int(row.get("num_buildings") or 0)
        entry = {
            "image": row["image"],
            "mask": row["mask"],
            "tile_id": row.get("tile_id", f"{split}_{i}"),
            "country": row.get("country", "unknown"),
            "num_buildings": num_b,
            "attribution": "hotosm/vhr-building-segmentation (CC-BY-4.0 / ODbL)",
        }
        if num_b > 0 and len(pos_samples) < pos_target:
            pos_samples.append(entry)
            if row.get("country"):
                countries.add(str(row["country"]))
        elif num_b == 0 and len(neg_samples) < neg_target:
            neg_samples.append(entry)
            if row.get("country"):
                countries.add(str(row["country"]))

        if len(pos_samples) >= pos_target and len(neg_samples) >= neg_target:
            break

    samples = pos_samples + neg_samples
    metadata = {
        "dataset_id": settings.HF_TRAINING_DATASET_ID,
        "split": split,
        "loaded_count": len(samples),
        "positive_building_tiles": len(pos_samples),
        "background_only_tiles": len(neg_samples),
        "countries_represented": sorted(countries),
        "license": "CC-BY-4.0 (imagery & metadata) / ODbL (OpenStreetMap building labels)",
    }
    return samples, metadata
