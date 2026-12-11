FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

ARG INSTALL_DOCKER=0
RUN if [ "$INSTALL_DOCKER" = "1" ]; then apt-get update && apt-get install -y --no-install-recommends docker.io docker-cli && rm -rf /var/lib/apt/lists/*; fi \
    && useradd --create-home --uid 10001 app

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install -r requirements.txt
COPY . /app
RUN python manage.py collectstatic --noinput && mkdir -p /data && chown app:app /data
USER app
EXPOSE 8080
CMD ["gunicorn", "study_platform.config.wsgi:application", "--bind", "0.0.0.0:8080", "--workers", "3", "--access-logfile", "-", "--error-logfile", "-"]
