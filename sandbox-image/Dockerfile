# The default image the Docker executor runs commands in: Python, git, ripgrep, curl, pytest,
# and language servers for Python (pyright) and TypeScript and JavaScript
# (typescript-language-server, with the tsserver installed beside it).
# Build: docker build -t zwans-sandbox:0.1 sandbox-image
#
# gopls and rust-analyzer aren't here: each is only useful with its whole toolchain, which
# would make the image several times bigger. To add one, install it here and rebuild:
# Zwans looks for each server in the container when the session starts.
FROM python:3.12-slim-bookworm
RUN apt-get update \
    && apt-get install -y --no-install-recommends git ripgrep ca-certificates curl procps \
        nodejs npm \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir pytest \
    && npm install -g --omit=dev \
        pyright@1.1.390 typescript@5.7.2 typescript-language-server@4.3.3 \
    && npm cache clean --force
ENV PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
CMD ["sleep", "infinity"]
