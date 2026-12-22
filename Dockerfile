FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY pyproject.toml README.md ./
COPY app ./app
RUN pip install --no-cache-dir . && useradd --create-home --uid 10001 booking
COPY alembic.ini ./
COPY alembic ./alembic
COPY scripts ./scripts

FROM base AS test
RUN pip install --no-cache-dir '.[dev]'
COPY tests ./tests
CMD ["pytest", "--cov", "--cov-report=term-missing"]

FROM base AS runtime
USER booking
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
