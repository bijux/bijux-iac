FROM mcr.microsoft.com/playwright@sha256:6446946a1d9fd62d9ae501312a2d76a43ee688542b21622056a372959b65d63d
RUN apt-get update \
    && apt-get install --yes --no-install-recommends \
        python3 python3-venv python3-yaml git make curl ca-certificates \
        perl shellcheck xz-utils jq \
    && rm -rf /var/lib/apt/lists/*
RUN curl --fail --silent --show-error --location \
        https://nodejs.org/dist/v24.21.0/node-v24.21.0-linux-x64.tar.xz -o /tmp/node.tar.xz \
    && echo 'fd8e59d5a511510f6a298afb548f18c7d2b1be404d8b4a27d94fbe49f56cb2d6  /tmp/node.tar.xz' | sha256sum --check \
    && mkdir -p /opt/bijux/node \
    && tar -xJf /tmp/node.tar.xz -C /opt/bijux/node --strip-components=1 --no-same-owner \
    && test "$(/opt/bijux/node/bin/node --version)" = v24.21.0 \
    && rm /tmp/node.tar.xz
