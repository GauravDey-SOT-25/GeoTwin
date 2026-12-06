import logging
import os
from pathlib import Path
from typing import Any, Literal

os.environ.setdefault("HF_HUB_DISABLE_XET", "1")

import numpy as np
from huggingface_hub import hf_hub_download

from app.core.config import get_settings

logger = logging.getLogger(__name__)

IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


class DINOv3BuildingModelManager:
    """
    Manages `hotosm/dinov3s-buildings` (CC-BY-4.0) for Apple Silicon optimized inference
    via ONNX Runtime (CoreML/CPU), plus optional fine-tuned residual refinement head
    (`dinov3s_refiner.onnx`) with strict pretrained vs fine-tuned separation.
    """

    def __init__(self) -> None:
        self.settings = get_settings()
        self.onnx_session = None
        self.refiner_session = None
        self.onnx_path: Path | None = None
        self.refiner_onnx_path: Path | None = None
        self.input_name: str | None = None
        self.input_shape: list[Any] = []
        self.input_type: str = "tensor(float)"
        self.output_name: str | None = None
        self.execution_provider: str = "uninitialized"
        self.expects_nchw: bool = True
        self.expects_normalized: bool = True
        self.output_is_logits: bool = False

    def ensure_onnx_model(self) -> Path:
        local_path = hf_hub_download(
            repo_id=self.settings.HF_BUILDING_MODEL_ID,
            filename="model.onnx",
            cache_dir=str(self.settings.MODEL_CACHE_DIR),
            token=self.settings.HF_TOKEN or None,
        )
        self.onnx_path = Path(local_path)
        return self.onnx_path

    def ensure_checkpoint(self) -> Path:
        local_path = hf_hub_download(
            repo_id=self.settings.HF_BUILDING_MODEL_ID,
            filename="model.ckpt",
            cache_dir=str(self.settings.MODEL_CACHE_DIR),
            token=self.settings.HF_TOKEN or None,
        )
        return Path(local_path)

    def get_finetuned_onnx_path(self) -> Path:
        return self.settings.MODEL_CACHE_DIR / "dinov3s_refiner.onnx"

    def list_checkpoints(self) -> list[dict[str, Any]]:
        ckpt_dir = self.settings.MODEL_CACHE_DIR / "checkpoints"
        if not ckpt_dir.exists():
            return []
        items = []
        for p in sorted(ckpt_dir.glob("*.pt"), key=lambda x: x.stat().st_mtime, reverse=True):
            items.append(
                {
                    "filename": p.name,
                    "path": str(p),
                    "size_mb": round(p.stat().st_size / (1024 * 1024), 2),
                }
            )
        return items

    def load_onnx_session(self):
        if self.onnx_session is not None:
            return self.onnx_session

        import onnxruntime as ort

        model_path = self.ensure_onnx_model()
        available = ort.get_available_providers()
        providers: list[str] = []
        if "CoreMLExecutionProvider" in available:
            providers.append("CoreMLExecutionProvider")
        providers.append("CPUExecutionProvider")

        sess_opts = ort.SessionOptions()
        sess_opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        sess_opts.intra_op_num_threads = 4

        try:
            self.onnx_session = ort.InferenceSession(str(model_path), sess_options=sess_opts, providers=providers)
        except Exception as exc:
            logger.warning("CoreML provider init fallback to CPU: %s", exc)
            self.onnx_session = ort.InferenceSession(
                str(model_path), sess_options=sess_opts, providers=["CPUExecutionProvider"]
            )

        active_providers = self.onnx_session.get_providers()
        self.execution_provider = active_providers[0] if active_providers else "CPUExecutionProvider"

        inp = self.onnx_session.get_inputs()[0]
        out = self.onnx_session.get_outputs()[0]
        self.input_name = inp.name
        self.input_shape = list(inp.shape)
        self.input_type = inp.type
        self.output_name = out.name
        self.expects_nchw = not (len(self.input_shape) == 4 and self.input_shape[-1] == 3 and self.input_shape[1] != 3)

        h = self.input_shape[2] if (self.expects_nchw and isinstance(self.input_shape[2], int)) else 256
        w = self.input_shape[3] if (self.expects_nchw and isinstance(self.input_shape[3], int)) else 256
        dummy = np.zeros((1, 3, h, w), dtype=np.float32) if self.expects_nchw else np.zeros((1, h, w, 3), dtype=np.float32)
        if "uint8" in self.input_type:
            dummy = dummy.astype(np.uint8)
            self.expects_normalized = False
        out_val = self.onnx_session.run([self.output_name], {self.input_name: dummy})[0]
        self.output_is_logits = float(np.min(out_val)) < -0.01 or float(np.max(out_val)) > 1.01

        logger.info(
            "Loaded pretrained %s (%s) input=%s shape=%s logits=%s",
            self.settings.HF_BUILDING_MODEL_ID,
            self.execution_provider,
            self.input_name,
            self.input_shape,
            self.output_is_logits,
        )
        return self.onnx_session

    def load_refiner_session(self):
        ref_path = self.get_finetuned_onnx_path()
        if not ref_path.exists():
            raise FileNotFoundError(
                "No fine-tuned checkpoint/ONNX found. Run fine-tuning first or select 'pretrained' inference."
            )
        if self.refiner_session is not None and self.refiner_onnx_path == ref_path:
            return self.refiner_session
        import onnxruntime as ort

        self.refiner_session = ort.InferenceSession(str(ref_path), providers=["CPUExecutionProvider"])
        self.refiner_onnx_path = ref_path
        return self.refiner_session

    def reload_refiner(self) -> None:
        self.refiner_session = None
        if self.get_finetuned_onnx_path().exists():
            self.load_refiner_session()

    def _prepare_nchw_norm(self, rgb_uint8: np.ndarray) -> np.ndarray:
        arr = rgb_uint8.astype(np.float32) / 255.0
        if self.expects_normalized:
            arr = (arr - IMAGENET_MEAN) / IMAGENET_STD
        return np.transpose(arr, (2, 0, 1)).astype(np.float32)

    def predict_tile_logits(self, rgb_uint8: np.ndarray) -> np.ndarray:
        """Return raw [3, H, W] logits from pretrained `hotosm/dinov3s-buildings`."""
        sess = self.load_onnx_session()
        if "uint8" in self.input_type:
            arr = rgb_uint8.astype(np.uint8)
            if self.expects_nchw:
                arr = np.transpose(arr, (2, 0, 1))
        else:
            arr = self._prepare_nchw_norm(rgb_uint8)
            if not self.expects_nchw:
                arr = np.transpose(arr, (1, 2, 0))
        batch = np.expand_dims(arr, axis=0)
        out = sess.run([self.output_name], {self.input_name: batch})[0]
        return np.squeeze(out, axis=0).astype(np.float32)

    def predict_tile(
        self,
        rgb_uint8: np.ndarray,
        model_variant: Literal["pretrained", "finetuned"] = "pretrained",
    ) -> np.ndarray:
        """
        Run `hotosm/dinov3s-buildings` on a 256x256x3 uint8 RGB tile.
        Returns a 256x256 float32 probability map in [0, 1].
        """
        raw_logits = self.predict_tile_logits(rgb_uint8)

        if model_variant == "finetuned":
            ref_sess = self.load_refiner_session()
            rgb_nchw = self._prepare_nchw_norm(rgb_uint8)
            if raw_logits.ndim == 2:
                raw_logits = np.stack([raw_logits, raw_logits, raw_logits], axis=0)
            ref_in = np.expand_dims(np.concatenate([rgb_nchw, raw_logits], axis=0), axis=0).astype(np.float32)
            in_name = ref_sess.get_inputs()[0].name
            out_name = ref_sess.get_outputs()[0].name
            refined_logits = np.squeeze(ref_sess.run([out_name], {in_name: ref_in})[0])
            prob = 1.0 / (1.0 + np.exp(-np.clip(refined_logits, -30.0, 30.0)))
            return np.clip(prob, 0.0, 1.0).astype(np.float32)

        out = raw_logits
        if out.ndim == 3:
            # hotosm/dinov3s-buildings outputs [3, H, W] logits: ch0=building, ch1=boundary, ch2=background
            if out.shape[0] == 3:
                out = out[0]
            elif out.shape[-1] == 3:
                out = out[:, :, 0]
            elif out.shape[0] == 2:
                exp = np.exp(out - np.max(out, axis=0, keepdims=True))
                return np.clip(exp[1] / np.sum(exp, axis=0), 0.0, 1.0).astype(np.float32)
            elif out.shape[0] == 1:
                out = out[0]
            elif out.shape[-1] == 1:
                out = out[:, :, 0]

        if self.output_is_logits:
            prob = 1.0 / (1.0 + np.exp(-np.clip(out, -30.0, 30.0)))
        else:
            prob = out
        return np.clip(prob, 0.0, 1.0).astype(np.float32)

    def get_status(self) -> dict[str, Any]:
        import torch

        mps_available = bool(getattr(torch.backends, "mps", None) and torch.backends.mps.is_available())
        finetuned_path = self.get_finetuned_onnx_path()
        return {
            "model_id": self.settings.HF_BUILDING_MODEL_ID,
            "training_dataset_id": self.settings.HF_TRAINING_DATASET_ID,
            "license": "CC-BY-4.0 (model & imagery) / ODbL (OSM labels)",
            "onnx_loaded": self.onnx_session is not None,
            "execution_provider": self.execution_provider,
            "pytorch_mps_available": mps_available,
            "finetuned_onnx_available": finetuned_path.exists(),
            "checkpoints": self.list_checkpoints(),
            "default_threshold": self.settings.CV_PROBABILITY_THRESHOLD,
        }


_model_manager: DINOv3BuildingModelManager | None = None


def get_model_manager() -> DINOv3BuildingModelManager:
    global _model_manager
    if _model_manager is None:
        _model_manager = DINOv3BuildingModelManager()
    return _model_manager
