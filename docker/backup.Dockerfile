FROM postgres:16-alpine@sha256:3c5c8892d184f738f4fe282d14ddaa613a38f00f4189d2d94725ebe6f2909ddb

# Run the backup loop as the image's postgres user so the inherited entrypoint
# never needs its root-only gosu handoff.
RUN apk add --no-cache python3 && \
    mkdir -p /backups && \
    chown postgres:postgres /backups && \
    rm -f /usr/local/bin/gosu
WORKDIR /app
COPY scripts/backup_postgres.py /app/backup_postgres.py
COPY scripts/backup_loop.sh /app/backup_loop.sh
COPY scripts/restore_drill.py /app/restore_drill.py
RUN chmod 0555 /app/backup_loop.sh
USER postgres
CMD ["/app/backup_loop.sh"]
