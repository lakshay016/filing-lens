# R3a container publishing plan (disabled)

Status: **not implemented, not enabled.** No publishing workflow file exists and no GitHub
or registry setting was changed. This note records what publishing would involve so the
author can decide later. Nothing here runs by itself.

## What exists

`Dockerfile` builds the read-only MCP server image; `.github/workflows/container.yml` builds
it on pull requests and on pushes to `main`, checks it (non-root, no `.env`, no `data/`, no
dev packages) and smoke-tests it over stdio against synthetic data. The built image is
discarded with the runner. Nothing is pushed.

## Why publishing is held back

- The server serves a **local** database and refuses any other host. A published image is
  useful only to someone who also runs the Filing Lens Postgres with parsed and aligned
  filings on the same machine, so there is no hosted use of it.
- Its content (Items 1A and 7 of public 10-K filings, stored alignments) is derived from the
  author's local database, not from the image: the image contains code only.
- A public image fixes a name, a retention policy and a support expectation. Those are the
  author's decisions (SPEC §9.6 and the R3b plan define where the server is used).

## Plan, if the author wants it

1. **Registry.** GitHub Container Registry (`ghcr.io/lakshay016/filing-lens-mcp`), free for
   public images; no paid service. The repository's `GITHUB_TOKEN` is enough, so no secret
   or personal access token is needed.
2. **Workflow.** A separate `publish-container.yml` that triggers only on `workflow_dispatch`
   (manual, with a version input) and never on push or pull request. Job permissions:
   `contents: read`, `packages: write`, plus `id-token: write` and `attestations: write` if
   build provenance is wanted. Steps: check out the tag, log in to `ghcr.io` with
   `GITHUB_TOKEN`, build with the same `Dockerfile`, rerun `scripts/check_image.sh` and the
   smoke test (as in `container.yml`) on the image about to be pushed, then push
   `:<version>` and the immutable digest. No `:latest` tag, so a client pins a version.
3. **Settings the author would change.**
   - Repository, Settings, Actions, General: workflow permissions can stay read-only by
     default; the publish job asks for `packages: write` in its own `permissions` block.
   - Package settings for the first published image: set visibility (public or private)
     and link the package to the repository, since a new GHCR package is private by
     default.
   - Optionally protect a `release` environment with a required reviewer, so a dispatch
     waits for approval.
4. **Release hygiene.** Tag the repository with the version first and build from that tag,
   record the base-image digests (they are pinned in the `Dockerfile`) and the image digest
   in the release notes. Refresh the pinned `python:3.12-slim` and `uv` digests deliberately
   and rebuild, since pinned digests do not receive security updates on their own.

## Open points for the author

- Whether to publish at all, and under which account.
- The image is about 680 MB uncompressed, mostly numpy and scipy (needed by the aligner's
  TF-IDF code that the server imports). Removing the dependencies' test directories or
  making the server import less would shrink it; neither was done here.
- Multi-architecture builds (`linux/amd64` and `linux/arm64`) would need QEMU or native
  runners and are not part of the current CI build, which is amd64 only.
