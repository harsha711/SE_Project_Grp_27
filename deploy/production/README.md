# Production blue/green

Each component runs in two slots, blue and green. Both stay running. Users go to the live slot, and a new version gets tested in the other one first.

## Services

| Service            | Purpose                 | Starts on |
| ------------------ | ----------------------- | --------- |
| `backend`          | Live backend            | blue      |
| `backend-preview`  | Inactive backend        | green     |
| `frontend`         | Live frontend           | blue      |
| `frontend-preview` | Inactive frontend       | green     |

The ingress sends users to `frontend`. Requests for the host `preview.howl2go.test` go to `frontend-preview`, so a candidate frontend can be tested and measured through Traefik. This route is for testing only.

Both frontend slots call the live `backend` Service, so a preview frontend is tested against the live backend, and a candidate backend can't be tried through the UI. For a release that changes both, release and switch the backend first, then the frontend.

The ingress has no route to the backend. The frontend's API routes each call one fixed backend endpoint (login, register, token refresh, profile and search), so other backend endpoints, `/metrics` included, can't be reached through the frontend.

## What needs to exist first

These aren't in this folder:

- A `production` namespace
- A `backend-secrets` Secret with `MONGODB_URI`, `JWT_SECRET`, `JWT_REFRESH_SECRET` and `SESSION_SECRET`, and optionally `GROQ_API_KEY` for search (the Ansible playbook keeps it up to date; releases don't change it)
- The images `howl2go-backend:<tag>` and `howl2go-frontend:<tag>` for the first setup, built for one commit. Releases use a new tag each time (see Versions)

## Deploy

    scripts/release/setup-production.sh production <tag>

This creates anything that's missing, so it's safe to re-run. It takes the production lock first (`scripts/release/README.md`) and fails straight away while a release or a playbook run holds it. New slots start on `<tag>`. A slot that already exists keeps its image and version label, so a release stays the only way its code changes. Its replicas, pull secret, tolerations and node spread are set to the values in these files, except that a slot scaled to 0 stays at 0, so a slot taken down on purpose isn't made ready again for `switch-slot.sh`; if any of the last three differ, the slot's pods are replaced one at a time on the same image. It refuses `dev` and `latest`, because a tag that moves between builds lets any restart change the code without a release. If a Service's previous-slot or candidate-slot annotation names a slot it is about to create, it clears that annotation first, so `rollback.sh` and `switch-slot.sh` can't move users onto `<tag>`.

Don't use `kubectl apply` on this folder on a live cluster. It resets the Services to blue and the slots to the versions in these files, which can move users to the wrong slot. To change any other setting, such as a probe, on a live cluster, apply that one Deployment file only, and make sure its version label and image match what's running.

## Switch traffic by hand

Changing the slot in a Service selector moves traffic straight away, with no restart. The old slot keeps running, so switching back is the rollback.

    kubectl patch service backend -n production -p '{"spec":{"selector":{"slot":"green"}}}'

Check the live slot:

    kubectl get service backend -n production -o jsonpath='{.spec.selector.slot}'

On PowerShell, escape the quotes in the patch: `'{\"spec\":{\"selector\":{\"slot\":\"green\"}}}'`.

## Versions

The `version` label on a pod is copied into `APP_VERSION`, so the backend reports it at `/api/health` and in `app_info` at `/metrics`. It stays out of the Deployment selector, because a selector can't change after creation.

Release images are tagged with their commit's full SHA by `scripts/release/build-images.sh`. A node reuses an image it already has, so deploying a reused tag like `:dev` can run old code under a new version label, and a restarted old slot can pick up the new code, which breaks rollback. `deploy-candidate.sh` refuses `:dev`, `:latest` and untagged images for this reason. New slots start on the tag given to `setup-production.sh`, and keep it until a release replaces it.

The slots pull release images from the private registry with the `ghcr-pull` Secret (see `scripts/release/README.md`).
