import numpy as np
import torch
from PIL import Image

from ml.dataset import VHRBuildingDataset
from ml.evaluate import compute_binary_metrics
from ml.finetune import DINOv3ResidualRefiner, select_device


def test_pytorch_mps_or_cpu_forward_and_dataset():
    device = select_device(prefer_mps=True)
    img = Image.fromarray(np.random.randint(0, 255, (256, 256, 3), dtype=np.uint8))
    msk = Image.fromarray(np.where(np.indices((256, 256))[0] > 128, 255, 0).astype(np.uint8))
    ds = VHRBuildingDataset([{"image": img, "mask": msk}], tile_size=256, train=True)
    x, y = ds[0]
    assert x.shape == (3, 256, 256)
    assert y.shape == (1, 256, 256)

    # Zero-initialized DINOv3ResidualRefiner matches channel 3 (base DINOv3 building logit) at epoch 0
    refiner = DINOv3ResidualRefiner(hidden_ch=16).to(device)
    feat6 = torch.randn(1, 6, 256, 256, device=device)
    out = refiner(feat6)
    assert out.shape == (1, 1, 256, 256)
    assert torch.allclose(out, feat6[:, 3:4, :, :], atol=1e-5)

    m = compute_binary_metrics(np.array([[0.8, 0.2], [0.1, 0.9]]), np.array([[1.0, 0.0], [0.0, 1.0]]))
    assert m["iou"] == 1.0 and m["dice"] == 1.0
