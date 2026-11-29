FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 \
    FASTEMBED_CACHE_PATH=/app/.cache/fastembed \
    UV_LINK_MODE=copy
RUN pip install --no-cache-dir uv && useradd -m -u 1000 user
WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
COPY forge ./forge
COPY server ./server
RUN uv sync --frozen --no-dev

# bake the embedding model into the image so a cold start doesn't download it
RUN uv run --no-sync python -c "from forge.rag.index import FastEmbedder; FastEmbedder._get()"

COPY demos ./demos
COPY baseline ./baseline
COPY runs ./runs
COPY --from=web /web/dist ./web/dist
RUN chown -R user /app
USER user

EXPOSE 7860
CMD ["uv", "run", "--no-sync", "uvicorn", "server.app:app", "--host", "0.0.0.0", "--port", "7860"]
