# D-218 only. Offline overlay on the approved local amd64 AISC workstation.
ARG BASE
FROM ${BASE}
COPY mihomo-linux-amd64-v1.19.36.gz /tmp/core.gz
COPY container/entrypoint.sh container/aisc-workspace-forward /usr/local/bin/
RUN set -eu; \
    printf '%s  %s\n' 05b3d60ccfd828ce62f5b70e1e24f15b8e4cda312e4795d82775ed3ce0c0ffcf /tmp/core.gz | sha256sum -c -; \
    gzip -dc /tmp/core.gz > /usr/local/bin/mihomo; \
    printf '%s  %s\n' 63e07c9ba9de49c6f5433bfeb4690a4b79e7542f1c8f50f14d708b3399fbeff9 /usr/local/bin/mihomo | sha256sum -c -; \
    rm /tmp/core.gz; \
    sed -i 's/\r$//' /usr/local/bin/aisc-workspace-forward /usr/local/bin/entrypoint.sh; \
    chmod 755 /usr/local/bin/aisc-workspace-forward /usr/local/bin/entrypoint.sh /usr/local/bin/mihomo; \
    /usr/local/bin/mihomo -v
