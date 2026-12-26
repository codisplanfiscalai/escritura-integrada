# syntax=docker/dockerfile:1.7.1
ARG NODE_IMAGE
ARG RUNTIME_IMAGE
ARG POSTGRES_TOOLS_IMAGE

FROM ${POSTGRES_TOOLS_IMAGE} AS postgres-tools
RUN set -eu; mkdir -p /out/bin /out/lib; \
    for tool in pg_dump pg_restore; do \
      binary="/usr/lib/postgresql/${PG_MAJOR}/bin/${tool}"; \
      test -x "$binary"; cp -L "$binary" /out/bin/; \
      ldd "$binary" | awk '$2 == "=>" && $3 ~ /^\// && $1 !~ /^(libc|libm|libpthread|libdl|librt|libresolv|libutil)\.so/ {print $3}' \
        | xargs -r cp -Lt /out/lib/; \
    done

FROM ${NODE_IMAGE} AS interface
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm \
    --mount=type=secret,id=proxy_ca \
    if [ -s /run/secrets/proxy_ca ]; then \
      NODE_EXTRA_CA_CERTS=/run/secrets/proxy_ca npm ci; \
    else npm ci; fi
COPY frontend/index.html frontend/vite.config.js ./
COPY frontend/public/ ./public/
COPY frontend/src/ ./src/
COPY frontend/scripts/ ./scripts/
RUN npm run build

FROM ${RUNTIME_IMAGE} AS reception-runtime
# Metadata copied into a new named volume by Docker. No key is built into images.
USER 0:0
RUN mkdir -p /run/escritura/reception-vault /run/assistant \
    && chown 10001:10001 /run/escritura/reception-vault /run/assistant \
    && chmod 0700 /run/escritura/reception-vault /run/assistant
COPY docker/postgres.lock /usr/share/escritura/postgres.lock
RUN --mount=type=cache,target=/root/.cache/pip \
    --mount=type=secret,id=proxy_ca \
    if [ -s /run/secrets/proxy_ca ]; then export PIP_CERT=/run/secrets/proxy_ca; fi; \
    python -m pip install --only-binary=:all: --require-hashes --no-deps -r /usr/share/escritura/postgres.lock \
    && python -m pip check
USER 10001:10001

FROM reception-runtime AS app
ADD --checksum=sha256:01f866e9c5f9b87c2b09116fa5d7c06695b106242d829a8bb32990c00312e891 --chmod=0755 https://github.com/minio/mc/releases/download/RELEASE.2025-08-13T08-35-41Z/mc.linux-amd64.RELEASE.2025-08-13T08-35-41Z /opt/escritura/minio/mc
RUN /opt/escritura/minio/mc --version
COPY --from=postgres-tools /out/ /opt/escritura/postgres/
RUN LD_LIBRARY_PATH=/opt/escritura/postgres/lib /opt/escritura/postgres/bin/pg_dump --version \
    && LD_LIBRARY_PATH=/opt/escritura/postgres/lib /opt/escritura/postgres/bin/pg_restore --version
ARG APP_VERSION
ARG SOURCE_REVISION
ARG CONTENT_ID
ARG SOURCE_URL=https://github.com/codisplanfiscalai/escritura-integrada
LABEL org.opencontainers.image.title="Escritura Integrada" \
      org.opencontainers.image.description="Aplicativo fiscal, contábil e financeiro; PostgreSQL operacional e SQLite desktop" \
      org.opencontainers.image.source=${SOURCE_URL} \
      org.opencontainers.image.revision=${SOURCE_REVISION} \
      org.opencontainers.image.version=${APP_VERSION} \
      io.escritura.content-id=${CONTENT_ID}
WORKDIR /app
COPY --chown=root:root app/ ./app/
COPY --chown=root:root scripts/run_container.py ./scripts/run_container.py
COPY --chown=root:root VERSION ./VERSION
COPY --chown=root:root deploy/assistant-image.lock.json ./deploy/assistant-image.lock.json
COPY --from=interface --chown=root:root /frontend/dist/ ./frontend/dist/
RUN python -c "import json; from app._assistant_vendor.argws_assistant.integrity import verify; sdk=verify(); lock=json.load(open('deploy/assistant-image.lock.json')); assert (sdk['version'],sdk['revision']) == (lock['sdk'],lock['revision'])"
USER 0:0
RUN chmod -R a+rX /app
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import json,urllib.request; r=json.load(urllib.request.urlopen('http://127.0.0.1:8000/api/health',timeout=3)); assert r.get('status') == 'ok'"]
CMD ["python", "scripts/run_container.py"]
