#!/bin/sh
set -eu

attempt=0
until mc alias set local http://minio:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null 2>&1 \
    && mc mb --ignore-existing local/bionicpro-reports >/dev/null 2>&1; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 30 ]; then
        echo 'MinIO is not ready' >&2
        exit 1
    fi
    sleep 2
done

mc anonymous set none local/bionicpro-reports
mc admin user add local "$REPORTS_S3_ACCESS_KEY" "$REPORTS_S3_SECRET_KEY" >/dev/null
mc admin policy create local bionicpro-reports /config/report-access.json
mc admin policy attach local bionicpro-reports --user "$REPORTS_S3_ACCESS_KEY"
mc ilm rule import local/bionicpro-reports < /config/report-lifecycle.json
