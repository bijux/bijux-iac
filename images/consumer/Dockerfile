FROM python:3.14-alpine@sha256:9d944bbbe74e157fd2489f44c5217fdf29c5edde90a11f1a99626570ae0ce193

# The offline runtime needs no package installer. Keep OS repairs version-bound.
RUN apk add --no-cache --upgrade \
      apk-tools=3.0.15-r0 libapk=3.0.15-r0 \
      busybox=1.38.0-r13 busybox-binsh=1.38.0-r13 ssl_client=1.38.0-r13 \
      sqlite-libs=3.54.1-r1 \
    && python -m pip uninstall --yes pip

LABEL org.opencontainers.image.title="bijux-iac offline governance consumer" \
      org.opencontainers.image.source="https://github.com/bijux/bijux-iac" \
      org.opencontainers.image.version="0.1.0" \
      org.opencontainers.image.licenses="MIT"

COPY LICENSE /usr/share/licenses/bijux-iac/LICENSE

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY scripts/__init__.py /usr/local/lib/python3.14/site-packages/scripts/__init__.py
COPY scripts/github/__init__.py scripts/github/protection.py /usr/local/lib/python3.14/site-packages/scripts/github/
COPY scripts/consumer/ /usr/local/lib/python3.14/site-packages/scripts/consumer/
WORKDIR /work
USER 65532:65532
ENTRYPOINT ["python", "-I", "-m", "scripts.consumer"]
CMD ["version"]
