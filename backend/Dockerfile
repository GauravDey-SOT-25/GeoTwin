FROM python:3.12-slim-bookworm AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    gdal-bin \
    libgdal-dev \
    libgeos-dev \
    libproj-dev \
    && rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

WORKDIR /build
COPY requirements.txt .
# Install CPU-only PyTorch wheels first so Linux x86_64 builds do not pull multi-GB NVIDIA CUDA libs
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir --index-url "${TORCH_INDEX_URL}" "torch>=2.5.0" "torchvision>=0.20.0" && \
    pip install --no-cache-dir -r requirements.txt "boto3>=1.35.0"

FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    HF_HUB_DISABLE_XET=1 \
    ONNX_EXECUTION_PROVIDER=cpu \
    PREFER_MPS=false \
    PREFER_CUDA=false

RUN apt-get update && apt-get install -y --no-install-recommends \
    gdal-bin \
    libgdal-dev \
    libgeos-dev \
    libproj-dev \
    libgl1 \
    libglib2.0-0 \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /opt/venv /opt/venv

WORKDIR /app
COPY . .

RUN useradd --create-home --uid 10001 --shell /bin/bash geotwin && \
    mkdir -p /app/data /app/models && \
    chown -R geotwin:geotwin /app

USER geotwin

EXPOSE 8000

HEALTHCHECK --interval=20s --timeout=5s --start-period=25s --retries=4 \
  CMD curl --noproxy '*' -fsS http://127.0.0.1:8000/api/health/ready || exit 1

CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 2"]
