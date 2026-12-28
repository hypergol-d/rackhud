FROM docker.io/library/debian:trixie-slim
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends initramfs-tools linux-image-arm64 \
    && rm -rf /var/lib/apt/lists/*
