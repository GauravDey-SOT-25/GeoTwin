from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import pytest
import torch

from app.core.config import Settings, get_settings
from app.main import app
from app.services.storage import AssetStorageService
from ml.finetune import select_device
from ml.model_loader import DINOv3BuildingModelManager


def test_cross_platform_onnx_provider_selection():
    mgr = DINOv3BuildingModelManager()

    # Cloud Linux CPU baseline never attempts CoreML or CUDA when mode=cpu
    assert mgr.select_providers(["CoreMLExecutionProvider", "CPUExecutionProvider"], override="cpu") == [
        "CPUExecutionProvider"
    ]
    # Generic cloud Linux without accelerators falls back cleanly to CPU
    assert mgr.select_providers(["CPUExecutionProvider"], override="auto") == ["CPUExecutionProvider"]
    # GPU cloud worker prefers CUDA over CoreML/CPU
    assert mgr.select_providers(
        ["CUDAExecutionProvider", "CoreMLExecutionProvider", "CPUExecutionProvider"], override="auto"
    ) == ["CUDAExecutionProvider", "CPUExecutionProvider"]
    # Local Apple Silicon prefers CoreML -> CPU
    assert mgr.select_providers(["CoreMLExecutionProvider", "CPUExecutionProvider"], override="auto") == [
        "CoreMLExecutionProvider",
        "CPUExecutionProvider",
    ]


def test_cross_platform_pytorch_device_selection(monkeypatch):
    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    assert select_device(prefer_mps=True, prefer_cuda=True).type == "cuda"

    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    if getattr(torch.backends, "mps", None):
        monkeypatch.setattr(torch.backends.mps, "is_available", lambda: False)
    assert select_device(prefer_mps=True, prefer_cuda=True).type == "cpu"


def test_s3_backend_validation_and_durable_presigned_download(monkeypatch, tmp_path):
    with pytest.raises(ValueError, match="S3_BUCKET"):
        Settings(
            APP_ENV="staging",
            APP_SECRET_KEY="s" * 48,
            CORS_ORIGINS="https://app.example.com",
            ASSET_STORAGE_BACKEND="s3",
            S3_BUCKET="",
        ).validate_runtime_security()

    # Mock boto3 S3 client on AssetStorageService
    mock_client = MagicMock()
    mock_client.generate_presigned_url.return_value = "https://r2.example.com/geotwin/mosaics/demo.png?X-Amz-Signature=abc"

    sample_file = tmp_path / "demo.png"
    sample_file.write_bytes(b"\x89PNG\r\n\x1a\n")

    monkeypatch.setenv("ASSET_STORAGE_BACKEND", "s3")
    monkeypatch.setenv("S3_BUCKET", "geotwin-staging-bucket")
    get_settings.cache_clear()
    try:
        svc = AssetStorageService()
        with patch.object(svc, "_s3_client", return_value=mock_client):
            reg = svc.register_local_asset(sample_file, object_key="geotwin/mosaics/demo.png")
            assert reg["storage_backend"] == "s3"
            assert reg["uri"] == "s3://geotwin-staging-bucket/geotwin/mosaics/demo.png"
            mock_client.upload_file.assert_called_once()

            local_p, presigned = svc.resolve_download_target(reg["uri"])
            assert local_p is None
            assert presigned == "https://r2.example.com/geotwin/mosaics/demo.png?X-Amz-Signature=abc"

        # Verify /api/files/artifact issues 307 Redirect to presigned S3 URL for authenticated user
        with TestClient(app) as client:
            settings = get_settings()
            login = client.post(
                "/api/auth/login",
                json={"email": "analyst@geotwin.local", "password": settings.DEV_DEMO_PASSWORD},
            )
            assert login.status_code == 200
            token = login.json()["access_token"]
            with patch.object(AssetStorageService, "_s3_client", return_value=mock_client):
                res = client.get(
                    "/api/files/artifact?path=s3://geotwin-staging-bucket/geotwin/mosaics/demo.png",
                    headers={"Authorization": f"Bearer {token}"},
                    follow_redirects=False,
                )
                assert res.status_code == 307
                assert res.headers["location"].startswith("https://r2.example.com/")
    finally:
        for k in ("ASSET_STORAGE_BACKEND", "S3_BUCKET"):
            monkeypatch.delenv(k, raising=False)
        get_settings.cache_clear()
