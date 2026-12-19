#!/bin/sh
# Kopje e databazës dhe e fotove: deploy/backups/ te serveri i klientit.
#
#   sh /backup.sh          një kopje tani (p.sh. para një përditësimi):
#                          docker compose exec backup sh /backup.sh
#   sh /backup.sh --loop   shërbimi "backup" në docker-compose: tani dhe pastaj çdo 24 orë
#
# Kopjet mbahen BACKUP_KEEP_DAYS ditë (parazgjedhje 14). Ato janë në të njëjtin server:
# kopjoji edhe diku tjetër (shih README, "Backup-et"), përndryshe s'mbrojnë nga humbja
# e serverit.
set -u

OUT=/backups
KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"
export PGPASSWORD="${POSTGRES_PASSWORD:?mungon POSTGRES_PASSWORD}"

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') backup: $*"; }

backup_once() {
    stamp=$(date +%Y%m%d-%H%M%S)
    # .tmp -> emri përfundimtar vetëm kur kopja është e plotë: një kopje e ndërprerë
    # s'ngatërrohet kurrë me një të vlefshme.
    if ! pg_dump -h db -U "${POSTGRES_USER:-rental}" -d "${POSTGRES_DB:-rental}" \
        --format=custom --file="$OUT/db-$stamp.dump.tmp"; then
        log "GABIM: pg_dump dështoi"
        rm -f "$OUT/db-$stamp.dump.tmp"
        return 1
    fi
    mv "$OUT/db-$stamp.dump.tmp" "$OUT/db-$stamp.dump"

    if ! tar -czf "$OUT/media-$stamp.tar.gz.tmp" -C /media .; then
        log "GABIM: arkivimi i fotove dështoi"
        rm -f "$OUT/media-$stamp.tar.gz.tmp"
        return 1
    fi
    mv "$OUT/media-$stamp.tar.gz.tmp" "$OUT/media-$stamp.tar.gz"

    find "$OUT" -maxdepth 1 \( -name 'db-*.dump' -o -name 'media-*.tar.gz' \) \
        -mtime "+$KEEP_DAYS" -delete
    log "u krijua db-$stamp.dump ($(du -h "$OUT/db-$stamp.dump" | cut -f1))" \
        "dhe media-$stamp.tar.gz ($(du -h "$OUT/media-$stamp.tar.gz" | cut -f1))"
}

if [ "${1:-}" != "--loop" ]; then
    backup_once
    exit $?
fi

while true; do
    if backup_once; then
        sleep 86400
    else
        sleep 3600 # provo përsëri pas një ore
    fi
done
