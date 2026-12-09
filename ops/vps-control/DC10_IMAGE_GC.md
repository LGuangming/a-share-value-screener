# DC10-A: Docker image retention preflight

This first phase is deliberately read-only. It does not install a timer, change
the production task authorization, pull, stop, delete, or prune anything.
All images are retained; unclassified managed images are NOT deletion candidates.

## Run locally on the VPS

From a reviewed checkout of this branch:

```bash
python3 -B ops/vps-control/test_docker_image_gc.py
sudo python3 -I -B ops/vps-control/docker-image-gc.py --dry-run
```

The command acquires the existing production pipeline lock non-blockingly,
verifies the immutable configured Web/Worker references and current healthy Web,
and enumerates all containers (including stopped containers) and local images.
It emits a sanitized JSON inventory, never Compose environment values.
A failed inspection blocks the preflight. It makes no claim that this lock
covers every research or collection lane.

## DC10-B/C acceptance before enabling deletion

- Review the installed, hash-authorized production updater and deployment
  script, and its rollback records. Establish an authoritative successful
  deployment-pair journal (revision, exact Web/Worker references, image IDs,
  successful health-check time). Seed only verified history; do not infer
  pairings from image creation timestamps.
- Retain the current pair, the two preceding verified successful pairs, images
  referenced by any container and by current Compose configuration, all queued
  or running task references, replay-required images, and unclassified images.
- Validate task state and lock coverage for every lane that may pull or use
  images, including generic research and rollback; if uncertain, retain.
  PR28 test image references in historical source snapshots must not be
  blanket-ignored. Protect the FIN24 lab image, database volumes, bootstrap
  images and non-project images.
- Minimum retention: 72 hours for official images, seven days for test images.
  These are policy parameters, not proof of safe deletion. Unknown provenance,
  unknown age, incomplete records, mismatched health, or busy workers block.
- Test negative paths, exact digest aliases, shared image IDs, stopped
  containers, incomplete journals, queued references, concurrent tasks,
  and rollback. Verify on the real VPS in dry-run mode before approval.
- Integrate after verified deployment in the existing
  production_authorized_tasks.py flow, respecting the existing local root
  authorization and hash review. Avoid nested locking with the existing
  deployment script. Do not alter Bridge permissions.
- Only explicit, reviewed apply authorization may enable non-forced deletion
  of eligible image references. Recheck dependencies under the verified lock
  immediately before each deletion; never delete volumes or containers, never
  use global prune. Journal results; GC failure must not invalidate a
  successful deployment. Keep 30 days of GC reports.
