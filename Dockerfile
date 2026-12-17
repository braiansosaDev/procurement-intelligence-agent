FROM python:3.12-slim

# Pinned uv binary (same major/minor as the lock file was produced with).
COPY --from=ghcr.io/astral-sh/uv:0.13.17 /uv /uvx /bin/

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"

# Dependency layer: only changes when the lock or the project metadata change.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project

COPY app ./app
COPY data ./data

# Non-root user owning the only writable path: /app/var (business and checkpoint databases).
RUN useradd --uid 10001 --no-create-home --home-dir /app app \
    && mkdir -p /app/var \
    && chown -R app:app /app/var
USER app

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
