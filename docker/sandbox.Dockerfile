# Image for SANDBOX_BACKEND=docker with the allowlisted tools available.
#   docker build -f docker/sandbox.Dockerfile -t forge-sandbox docker
#   then set DOCKER_IMAGE=forge-sandbox
FROM python:3.11-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends git nodejs npm \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir pytest
