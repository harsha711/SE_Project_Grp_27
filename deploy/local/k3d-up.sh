#!/usr/bin/env bash
# Creates a local k3d cluster, builds both images, loads them and deploys staging.
# Then: curl -H 'Host: staging.howl2go.test' http://localhost:8080/
set -euo pipefail
cluster="${CLUSTER:-howl2go}"
repo="$(cd "$(dirname "$0")/../.." && pwd)"

k3d cluster list "$cluster" >/dev/null 2>&1 ||
  k3d cluster create "$cluster" --port "${PORT:-8080}:80@loadbalancer" --wait

# A new tag, such as the commit SHA, makes running pods roll to the new build
export IMAGE_TAG="${IMAGE_TAG:-dev}"
docker build -t "howl2go-backend:$IMAGE_TAG" "$repo/app/Howl2Go_backend"
docker build -t "howl2go-frontend:$IMAGE_TAG" "$repo/app/Howl2Go_frontend"
k3d image import -c "$cluster" "howl2go-backend:$IMAGE_TAG" "howl2go-frontend:$IMAGE_TAG"

kubectl config use-context "k3d-$cluster"
"$repo/deploy/staging/deploy.sh"
