FROM alpine:3.20@sha256:d9e853e87e55526f6b2917df91a2115c36dd7c696a35be12163d44e6e2a4b6bc

RUN apk add --no-cache pgbouncer && \
    addgroup -S pgbouncer && \
    adduser -S -G pgbouncer pgbouncer

COPY docker/pgbouncer/entrypoint.sh /entrypoint.sh
# The entrypoint writes the configuration, so its directory is the user's; port 5432 needs no root.
RUN chmod 755 /entrypoint.sh && \
    mkdir -p /etc/pgbouncer && \
    chown -R pgbouncer:pgbouncer /etc/pgbouncer
USER pgbouncer

EXPOSE 5432
ENTRYPOINT ["/entrypoint.sh"]
