FROM python:3.13-slim

WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src ./src

RUN --mount=from=ghcr.io/astral-sh/uv:0.13.15,source=/uv,target=/bin/uv \
    uv sync --frozen --no-dev --no-editable --no-cache --compile-bytecode

USER 65534
ENV PATH=/app/.venv/bin:$PATH
ENV PYTHONUNBUFFERED=1
EXPOSE 10065
ENTRYPOINT ["nutscope", "--address", "0.0.0.0"]
