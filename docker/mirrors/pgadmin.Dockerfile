ARG UPSTREAM_IMAGE
FROM ${UPSTREAM_IMAGE}
ARG CONTENT_ID
ARG SOURCE_REVISION
LABEL org.opencontainers.image.title="Escritura Integrada — pgAdmin 4" \
      org.opencontainers.image.source="https://github.com/codisplanfiscalai/escritura-integrada" \
      org.opencontainers.image.revision=${SOURCE_REVISION} \
      io.escritura.content-id=${CONTENT_ID}
