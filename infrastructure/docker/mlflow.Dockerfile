FROM python:3.12-slim
ENV PIP_NO_CACHE_DIR=1
# Security fixes Debian has released since the base image was built (scripts/scan-images.sh).
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*
RUN pip install "mlflow>=2.17,<3"
RUN useradd --system --uid 10001 mlflow && mkdir -p /mlflow && chown mlflow /mlflow
USER mlflow
EXPOSE 5000
