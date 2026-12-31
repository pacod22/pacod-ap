FROM alpine:3.20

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
