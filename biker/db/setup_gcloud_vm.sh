#!/usr/bin/env bash
# One-time setup for a Postgres+PostGIS+pgRouting Compute Engine VM on GCP --
# a remotely-reachable alternative to the local-only setup in
# setup_local_postgres.sh (e.g. for a teammate, or before real deployment).
#
# Idempotent-ish: skips creating the VM/firewall rule if they already exist.
# The Postgres install/config steps are safe to re-run (apt/sed are already
# idempotent), so this can be re-run after an interruption.
#
# Requires: gcloud CLI authenticated, with the target project already set
#   (gcloud config set project YOUR_PROJECT_ID).
#
# Usage: DB_PASSWORD=... ./setup_gcloud_vm.sh [vm_name] [zone]

set -euo pipefail

VM_NAME="${1:-biker-gis-vm}"
ZONE="${2:-us-central1-a}"  # us-central1/us-west1/us-east1 are Always Free tier eligible for e2-micro
DB_PASSWORD="${DB_PASSWORD:?Set DB_PASSWORD to the postgres users password}"
MY_IP="$(curl -s https://api.ipify.org)"

echo "==> Your current public IP: $MY_IP (used for the firewall rule below)"

if ! gcloud compute instances describe "$VM_NAME" --zone "$ZONE" &>/dev/null; then
  echo "==> Creating e2-micro VM '$VM_NAME'"
  gcloud compute instances create "$VM_NAME" \
    --zone="$ZONE" \
    --machine-type=e2-micro \
    --image-family=ubuntu-2204-lts \
    --image-project=ubuntu-os-cloud \
    --boot-disk-size=30GB \
    --boot-disk-type=pd-standard \
    --tags="$VM_NAME"
else
  echo "==> VM '$VM_NAME' already exists, skipping creation"
fi

if ! gcloud compute firewall-rules describe allow-postgres-my-ip &>/dev/null; then
  echo "==> Creating firewall rule restricted to $MY_IP"
  gcloud compute firewall-rules create allow-postgres-my-ip \
    --network=default \
    --direction=INGRESS \
    --action=ALLOW \
    --rules=tcp:5432 \
    --source-ranges="$MY_IP/32" \
    --target-tags="$VM_NAME"
else
  echo "==> Firewall rule 'allow-postgres-my-ip' already exists."
  echo "    If your IP changed since it was created, update it with:"
  echo "    gcloud compute firewall-rules update allow-postgres-my-ip --source-ranges=$MY_IP/32"
fi

echo "==> Installing Postgres 14 + PostGIS + pgRouting on the VM"
gcloud compute ssh "$VM_NAME" --zone="$ZONE" --command="
  sudo apt-get update -y &&
  sudo apt-get install -y postgresql postgresql-contrib postgresql-14-postgis-3 postgresql-14-pgrouting
"

echo "==> Creating database and enabling extensions"
gcloud compute ssh "$VM_NAME" --zone="$ZONE" --command="
  sudo -u postgres psql -c \"CREATE DATABASE biker;\" 2>/dev/null || true
  sudo -u postgres psql -c \"ALTER USER postgres PASSWORD '$DB_PASSWORD';\"
  sudo -u postgres psql -d biker -c \"CREATE EXTENSION IF NOT EXISTS postgis; CREATE EXTENSION IF NOT EXISTS pgrouting; CREATE EXTENSION IF NOT EXISTS hstore;\"
"

echo "==> Enabling remote connections"
gcloud compute ssh "$VM_NAME" --zone="$ZONE" --command="
  sudo sed -i \"s/#listen_addresses = 'localhost'/listen_addresses = '*'/\" /etc/postgresql/14/main/postgresql.conf
  grep -q 'host all all 0.0.0.0/0' /etc/postgresql/14/main/pg_hba.conf || echo 'host all all 0.0.0.0/0 scram-sha-256' | sudo tee -a /etc/postgresql/14/main/pg_hba.conf
  sudo systemctl restart postgresql
"

EXTERNAL_IP="$(gcloud compute instances describe "$VM_NAME" --zone="$ZONE" --format='value(networkInterfaces[0].accessConfigs[0].natIP)')"

echo ""
echo "==> Done. Set in your .env:"
echo "    POSTGIS_DATABASE_URL=\"postgresql+psycopg://postgres:$DB_PASSWORD@$EXTERNAL_IP/biker\""
echo ""
echo "Then run against this instance:"
echo "    PGHOST=$EXTERNAL_IP PGDATABASE=biker PGUSER=postgres PGPASSWORD=$DB_PASSWORD ./import_osm.sh path/to/extract.osm.pbf"
echo "    psql -h $EXTERNAL_IP -d biker -U postgres -f migrations/001_score_columns.sql"
echo ""
echo "NOTE: e2-micro has only ~1GB RAM. A routing query with no bounding-box restriction"
echo "on the edge query previously OOM-killed Postgres on this exact VM during development --"
echo "see the bounding-box fix in agent/route_scoring_agent.py's run_weighted_route before"
echo "running anything heavier against this instance."
