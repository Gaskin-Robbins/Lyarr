FROM python:3.12-slim AS deps
COPY --from=ghcr.io/astral-sh/uv:0.9.21 /uv /usr/local/bin/uv
WORKDIR /deps
COPY pyproject.toml uv.lock ./
RUN uv export --locked --no-dev --no-emit-project -o /tmp/requirements.txt

FROM python:3.12-slim
ARG GPU=0
ENV PYTHONUNBUFFERED=1 LYARR_LIBRARY=/books LYARR_OUTPUT=/audiobooks LYARR_DATA=/data
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libespeak-ng1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --from=deps /tmp/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
RUN if [ "$GPU" = 1 ]; then \
        version="$(python -c 'from importlib.metadata import version; print(version("onnxruntime"))')" \
        && pip uninstall -y onnxruntime \
        && pip install --no-cache-dir "onnxruntime-gpu[cuda,cudnn]==$version"; \
    fi
COPY pyproject.toml README.md LICENSE THIRD_PARTY_NOTICES.md ./
COPY src/ ./src/
RUN pip install --no-cache-dir --no-deps . && rm -rf /app/build \
    && useradd --create-home --uid 1000 lyarr \
    && install -d -o lyarr -g lyarr /data /books /audiobooks
USER lyarr
EXPOSE 8756
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s \
    CMD ["python", "-c", "import urllib.request as u; u.build_opener(u.ProxyHandler({})).open('http://127.0.0.1:8756/api/health', timeout=5)"]
CMD ["lyarr", "serve", "--host", "0.0.0.0", "--port", "8756"]
