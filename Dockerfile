FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml ./
COPY app ./app
COPY sim ./sim
COPY ingest ./ingest
COPY screening ./screening
COPY router ./router
COPY common ./common
COPY agents ./agents
COPY verification_learning ./verification_learning
RUN pip install --no-cache-dir '.[dev]'
COPY alembic.ini ./
COPY db ./db
COPY scripts ./scripts
COPY tests ./tests
RUN useradd --create-home appuser && mkdir /state && chown appuser:appuser /state
USER appuser
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
