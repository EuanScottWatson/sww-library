FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN addgroup --gid 1000 library \
    && adduser --uid 1000 --gid 1000 --disabled-password --gecos "" library \
    && mkdir -p /app/data /app/staticfiles \
    && chown -R library:library /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=library:library . ./
RUN chmod +x /app/docker-entrypoint.sh

USER library
EXPOSE 8000

ENTRYPOINT ["/app/docker-entrypoint.sh"]
