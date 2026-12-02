FROM python:3.11-slim

# 宿主依赖（§11 / 附录 A：容器内置中文字体防渲染失真）
RUN apt-get update && apt-get install -y --no-install-recommends \
        libreoffice-writer \
        libreoffice-impress \
        poppler-utils \
        ffmpeg \
        fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

ENV SQLITE_PATH=/data/memory.db \
    UPLOAD_DIR=/data/uploads \
    ARTIFACT_DIR=/data/artifacts \
    REDIS_URL=redis://redis:6379/0 \
    LIBREOFFICE_BIN=libreoffice \
    POPPLER_BIN=pdftoppm \
    FFMPEG_BIN=ffmpeg

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
