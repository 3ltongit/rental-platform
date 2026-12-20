#!/bin/sh
# Kopje e databazës dhe e fotove: deploy/backups/ te serveri i klientit.
#
#   sh /backup.sh          një kopje tani (p.sh. para një përditësimi):
#                          docker compose exec backup sh /backup.sh
#   sh /backup.sh --loop   shërbimi "backup" në docker-compose: tani dhe pastaj çdo 24 orë
#   sh /backup.sh --check  healthcheck-u: a ka një çift të plotë (db + foto) më të ri se
#                          26 orë?
#
# Një kopje përbëhet nga DY skedarë me të njëjtën datë: db-<data>.dump dhe
# media-<data>.tar.gz. Ajo quhet e plotë (dhe shënohet te .last-complete) vetëm kur të dy
# janë krijuar dhe kontrolluar; një gjysmë-kopje fshihet.
#
# Kopjet mbahen BACKUP_KEEP_DAYS ditë (parazgjedhje 14). Ato janë në të njëjtin server:
# kopjoji edhe diku tjetër (shih README, "Backup-et"), përndryshe s'mbrojnë nga humbja
# e serverit.
set -u
# Kopjet kanë të dhëna personale: vetëm pronari (root) i lexon, jo çdo përdorues i serverit.
umask 077

OUT="${BACKUP_DIR:-/backups}"
MARKER="$OUT/.last-complete"
KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"
MAX_AGE_MIN=1560 # 26 orë

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') backup: $*"; }

check() {
    # Shënuesi duhet të jetë i freskët dhe të tregojë një çift skedarësh jo-bosh.
    [ -n "$(find "$MARKER" -mmin "-$MAX_AGE_MIN" 2>/dev/null)" ] || return 1
    stamp=$(cat "$MARKER") || return 1
    [ -s "$OUT/db-$stamp.dump" ] && [ -s "$OUT/media-$stamp.tar.gz" ]
}

backup_once() {
    export PGPASSWORD="${POSTGRES_PASSWORD:?mungon POSTGRES_PASSWORD}"
    stamp=$(date +%Y%m%d-%H%M%S)
    db_tmp="$OUT/db-$stamp.dump.tmp"
    media_tmp="$OUT/media-$stamp.tar.gz.tmp"
    fail() {
        log "GABIM: $*"
        rm -f "$db_tmp" "$media_tmp"
        return 1
    }

    # Renditja ka rëndësi: databaza PARA fotove. Aplikacioni e shkruan skedarin para
    # rreshtit në databazë dhe e fshin skedarin pas fshirjes së rreshtit, ndaj një foto e
    # ngarkuar mes dy hapave del si skedar i tepërt (i padëmshëm), jo si foto që mungon.
    # Mbetet vetëm një dritare e vogël: një foto e fshirë pikërisht mes dy hapave.
    pg_dump -h db -U "${POSTGRES_USER:-rental}" -d "${POSTGRES_DB:-rental}" \
        --format=custom --file="$db_tmp" || { fail "pg_dump dështoi"; return 1; }
    tar -czf "$media_tmp" -C /media . || { fail "arkivimi i fotove dështoi"; return 1; }

    # Kontroll i shpejtë që të dy skedarët lexohen (një provë rikthimi e plotë: README).
    pg_restore --list "$db_tmp" >/dev/null || { fail "dump-i s'lexohet"; return 1; }
    tar -tzf "$media_tmp" >/dev/null || { fail "arkivi i fotove s'lexohet"; return 1; }

    mv "$db_tmp" "$OUT/db-$stamp.dump"
    mv "$media_tmp" "$OUT/media-$stamp.tar.gz"
    # Shënuesi shkruhet i fundit, atomikisht: healthcheck-u sheh vetëm çifte të plota.
    echo "$stamp" >"$MARKER.tmp" && mv "$MARKER.tmp" "$MARKER"

    find "$OUT" -maxdepth 1 \( -name 'db-*.dump' -o -name 'media-*.tar.gz' \) \
        -mtime "+$KEEP_DAYS" -delete
    log "u krijua db-$stamp.dump ($(du -h "$OUT/db-$stamp.dump" | cut -f1))" \
        "dhe media-$stamp.tar.gz ($(du -h "$OUT/media-$stamp.tar.gz" | cut -f1))"
}

case "${1:-}" in
--check)
    check
    exit $?
    ;;
--loop) ;;
*)
    backup_once
    exit $?
    ;;
esac

while true; do
    if backup_once; then
        sleep 86400
    else
        sleep 3600 # provo përsëri pas një ore
    fi
done
