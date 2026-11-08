# Release scripts

Small scripts for blue/green releases. They're meant to be called by the release workflow, and can also be run by hand. Each one exits with 0 on success and non-zero on failure. Run them with Bash (Git Bash on Windows).

| Script                | Usage                                                     | What it does                                                                   |
| --------------------- | --------------------------------------------------------- | ------------------------------------------------------------------------------ |
| `setup-production.sh` | `setup-production.sh <namespace>`                         | Creates the slots, Services and ingress if they don't exist yet                |
| `active-slot.sh`      | `active-slot.sh <component> <namespace>`                  | Prints the live slot                                                           |
| `deploy-candidate.sh` | `deploy-candidate.sh <component> <image> <version> <namespace>` | Updates the idle slot, waits until it's ready and points preview at it   |
| `switch-slot.sh`      | `switch-slot.sh <component> <namespace>`                  | Moves users to the candidate slot                                              |
| `rollback.sh`         | `rollback.sh <component> <namespace>`                     | Moves users back to the slot they were on before the last switch               |

`component` is `backend` or `frontend`.

## Example release

    scripts/release/deploy-candidate.sh backend howl2go-backend:1.1.0 1.1.0 production
    scripts/release/switch-slot.sh backend production

If the new version misbehaves after the switch:

    scripts/release/rollback.sh backend production

## How they behave

-   `deploy-candidate.sh` checks that the version is a valid label value before changing anything. If a candidate doesn't become ready, it fails and users stay on the live slot. The wait is 180 seconds by default, and `ROLLOUT_TIMEOUT` changes it
-   All of them are safe to re-run. `deploy-candidate.sh` does nothing if that image and version are already live, and `switch-slot.sh` and `rollback.sh` do nothing if the target slot is already live
-   `switch-slot.sh` and `rollback.sh` wait up to 30 seconds for the target slot to have a ready pod, and stop without moving users if it doesn't
-   The scripts record the candidate and previous slots as annotations on the stable Service
-   `deploy-candidate.sh` clears the previous slot, because that slot is about to be overwritten. Until the next switch, `rollback.sh` reports there's nothing to roll back to
-   `rollback.sh` clears the candidate, so `switch-slot.sh` can't move users back to the rejected version. Deploy again to retry
