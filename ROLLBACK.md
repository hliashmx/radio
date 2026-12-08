# Rolling back to the pre-review version

Backup made on 8 Dec 2026, before the review fixes (`docs/REVIEW.md`) were merged.

| What | Where |
| --- | --- |
| Commit that was live | `466bbf2370541a403fef10522c62aba00dd0ccc5` |
| Annotated tag | `backup-2026-12-08` ("Live version before review fixes") |
| Branch | `backup/2026-12-08` |
| Snapshot of the deployed site (incl. the schedule JSON files) | GitHub release `backup-2026-12-08` (asset `radio-2026-12-08.zip`), and locally `~/Backups/radio-2026-12-08.zip` |

The deployed `index.html`, `sw.js` and `manifest.webmanifest` were byte-identical to the tag when the snapshot was taken.

## Normal rollback (keeps history, no force push)

```sh
git switch main && git pull
git checkout backup-2026-12-08 -- .
# Files that exist now but not in the backup must be removed by hand. List them:
git diff --name-status backup-2026-12-08
#   lines starting with "A" are files added since the backup -> git rm each of them, e.g.
#   git rm ROLLBACK.md docs/REVIEW.md
# (files shown as "D" were deleted since the backup; the checkout above already brought them back, e.g. logos/big/)
```

**Then bump `VERSION` in `sw.js` to a NEW value** (for example `"radio-v3"`, never the old `"radio-v1"` again).
Installed Home Screen copies only drop their cached page and logos when the service-worker version changes;
without the bump, phones keep serving the newer cached page.

```sh
git add -A
git commit -m "Restore pre-review version"
git push origin main
```

The push to `main` triggers `.github/workflows/pages.yml`, which republishes the site (schedules are collected fresh).

## Last resort: force reset

Rewrites `main` and throws away every commit after the backup. Only if the normal rollback is not possible.

```sh
git switch main && git fetch origin
git reset --hard backup-2026-12-08
git push --force-with-lease origin main
```

The tagged `sw.js` has `VERSION = "radio-v1"`; phones that already installed `radio-v2` would then see a version
change and refresh, but to be safe follow up with a commit that bumps `VERSION` to a new value.

## Restoring the exact deployed files

If the repo and the site ever disagree, the zip in the release holds what was online on 8 Dec 2026:
`gh release download backup-2026-12-08 -p radio-2026-12-08.zip`.
