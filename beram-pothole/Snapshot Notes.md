---
title: Snapshot Notes
type: snapshot-record
tags:
  - beram
  - snapshot
  - obsidian
---

# Snapshot Notes

## What was placed in this vault

- A full project-file snapshot is in `Project Files/BeRAM Pothole Detector/`.
- The copy includes tracked and untracked project files, ignored files, installed dependencies, generated caches, model/training artifacts, and the local `beram/.env.local` file.
- `.git/` and this Obsidian vault (`beram-pothole/`) were excluded to prevent copying repository history or recursively copying the destination into itself.
- Existing vault settings were preserved; project documentation was refreshed against the current source.
- The copy is a separate point-in-time snapshot. It does not update automatically when the original project changes.

## Copy verification

The initial Robocopy pass reported 53,243 files copied, 1.444 GB, and zero failed files. Three refresh passes then captured source edits made during the first copy. The latest refresh returned Robocopy exit code 3 (files copied and extras detected; no copy failures). Final verification matched source and copy paths/sizes for 52,753 files outside the active `.next` cache; representative SHA-256 checks matched the backend entry file, frontend API/scanner files, compatibility shim, ignore rules, and Dockerfile. Generated Next.js cache files can change while the development server is running, so this is a large local snapshot rather than a transactionally frozen clone.

## Handling and maintenance

- The copied `.env.local` may contain local credentials or private endpoints. Do not publish, commit, or share this vault; review the file and rotate any credentials if it was exposed.
- Installed dependencies and `.next` caches make the vault large and noisy in search/graph views. They are included because full-copy scope was explicitly requested; they are not needed to understand or rebuild the project.
- For a future clean refresh, copy the project again while development/build processes are stopped. Keep this documentation folder outside the source snapshot and preserve the `.git` and destination exclusions.
- The snapshot does not contain `.git` history or Obsidian-only state. Treat its source copy as historical and use the repository worktree for current files.

See [[Home]] for navigation and [[Project File Index]] for the copied tree map.
