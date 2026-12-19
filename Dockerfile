FROM python:3.11-slim

# OpenCV + ONNX Runtime system libraries
RUN apt-get update && apt-get install -y --no-install-recommends \
    libglib2.0-0 libgl1 libgomp1 \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=7860 \
    BERAM_DATA_DIR=/app/data

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && python -c "import cv2, onnxruntime; assert hasattr(cv2, 'CascadeClassifier'); assert cv2.data.haarcascades; print('OpenCV', cv2.__version__, 'ONNX Runtime', onnxruntime.__version__)"

COPY backend ./backend

RUN python -c "from pathlib import Path; p=Path('backend/models/best.onnx'); assert p.is_file(), 'ONNX model missing'; print('ONNX model bytes', p.stat().st_size)"

RUN mkdir -p /app/data/static/reports

# Persist reports.json and report images across deploys/restarts.
# Railway: mount a volume at /app/data.
VOLUME ["/app/data"]

EXPOSE 7860

# Railway/Render inject PORT; the default keeps Hugging Face Spaces / local Docker working.
CMD ["sh", "-c", "exec uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
