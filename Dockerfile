FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ATLAS_HOST=0.0.0.0 \
    ATLAS_PORT=8000

WORKDIR /app

COPY pyproject.toml README.md THIRD_PARTY_NOTICES.md ./
COPY atlas ./atlas

RUN pip install --no-cache-dir . && \
    useradd --create-home --shell /usr/sbin/nologin atlas && \
    chown -R atlas:atlas /app

USER atlas

EXPOSE 8000

CMD ["atlas"]
