FROM python:3.13-slim AS build
RUN pip install --no-cache-dir uv==0.11.32
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-dev --no-install-project
COPY src src
RUN uv sync --locked --no-dev --no-editable
# The model is part of the image, so the service needs no internet access.
RUN .venv/bin/assistant download-model /model

FROM python:3.13-slim
RUN useradd --uid 10001 --no-create-home app
COPY --from=build /app/.venv /app/.venv
COPY --from=build /model /model
ENV PATH=/app/.venv/bin:$PATH MODEL_DIR=/model PYTHONUNBUFFERED=1
USER 10001
EXPOSE 8000
ENTRYPOINT ["assistant"]
CMD ["serve"]
