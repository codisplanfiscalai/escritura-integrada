# syntax=docker/dockerfile:1.7
ARG UPSTREAM_IMAGE
FROM ${UPSTREAM_IMAGE}
ARG CONTENT_ID
ARG SOURCE_REVISION
ADD --chmod=0644 --checksum=sha256:28f68f57157451803ee554c14e2bbfa36108503fceaf6a2b0353ab1dad2138f7 https://codeload.github.com/opens3/console/tar.gz/78fe28aac68393f3762899b544bccd4b5b2f616e /usr/share/opens3-source/source.tar.gz
LABEL org.opencontainers.image.title="Escritura Integrada — OpenS3 Console" \
      org.opencontainers.image.source="https://github.com/codisplanfiscalai/escritura-integrada" \
      org.opencontainers.image.revision=${SOURCE_REVISION} \
      io.escritura.content-id=${CONTENT_ID}
