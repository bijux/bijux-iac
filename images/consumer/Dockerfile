FROM python:3.14-alpine@sha256:9d944bbbe74e157fd2489f44c5217fdf29c5edde90a11f1a99626570ae0ce193

ARG TARGETARCH
COPY runtime.lock.json verify_runtime.py /tmp/bijux-runtime/
COPY apks/${TARGETARCH}/ /tmp/bijux-runtime/apks/${TARGETARCH}/
RUN python -I /tmp/bijux-runtime/verify_runtime.py --directory /tmp/bijux-runtime --architecture "$TARGETARCH" \
    && apk add --no-network --repositories-file /dev/null --upgrade /tmp/bijux-runtime/apks/"$TARGETARCH"/*.apk \
    && python -I /tmp/bijux-runtime/verify_runtime.py --directory /tmp/bijux-runtime --architecture "$TARGETARCH" --installed \
    && python -m pip uninstall --yes pip \
    && rm -rf /usr/local/lib/python3.14/ensurepip /tmp/bijux-runtime

LABEL org.opencontainers.image.title="bijux-iac offline governance consumer" \
      org.opencontainers.image.source="https://github.com/bijux/bijux-iac" \
      org.opencontainers.image.revision="@BIJUX_IAC_REVISION@" \
      org.opencontainers.image.version="0.1.0" \
      org.opencontainers.image.licenses="MIT" \
      io.bijux.interface="1"

COPY LICENSE /usr/share/licenses/bijux-iac/LICENSE

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY scripts/__init__.py /usr/local/lib/python3.14/site-packages/scripts/__init__.py
COPY scripts/github/__init__.py scripts/github/protection.py /usr/local/lib/python3.14/site-packages/scripts/github/
COPY scripts/consumer/ /usr/local/lib/python3.14/site-packages/scripts/consumer/
WORKDIR /work
USER 65532:65532
ENTRYPOINT ["python", "-I", "-m", "scripts.consumer"]
CMD ["version"]
