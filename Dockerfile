FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app

RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --no-create-home app \
    && mkdir /data \
    && chown app:app /data

COPY crdtboard/ ./crdtboard/
USER app
EXPOSE 8080
ENTRYPOINT ["python", "-m", "crdtboard.server"]
