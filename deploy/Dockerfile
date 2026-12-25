FROM node:22-bookworm-slim AS frontend-build
WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.15-bookworm AS builder
RUN pip install --no-cache-dir maturin==1.17.0 uv==0.11.19
COPY --from=rust:bookworm /usr/local/cargo /usr/local/cargo
COPY --from=rust:bookworm /usr/local/rustup /usr/local/rustup
ENV RUSTUP_HOME=/usr/local/rustup CARGO_HOME=/usr/local/cargo PATH=/usr/local/cargo/bin:$PATH
WORKDIR /app
COPY engine engine
RUN maturin build --locked --release --manifest-path engine/Cargo.toml -i python -o /wheels
COPY pyproject.toml uv.lock deploy/operations-requirements.txt ./
RUN uv sync --frozen --no-install-project --no-dev && uv pip install /wheels/*.whl -r operations-requirements.txt
FROM python:3.15-slim-bookworm AS runtime
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY backend backend
COPY agents agents
COPY policies policies
COPY deploy/init.sql deploy/init.sql
ENV PATH=/app/.venv/bin:$PATH PYTHONPATH=/app
RUN mkdir /app/checkpoints && chown 10001 /app/checkpoints
USER 10001
FROM runtime AS worker
ENV DEAL_CHECKPOINT_DIR=/app/checkpoints
CMD ["python","-m","backend.worker"]

FROM runtime AS api
COPY --from=frontend-build /frontend/dist frontend/dist
CMD ["uvicorn","backend.api:app","--host","0.0.0.0","--port","8000"]
