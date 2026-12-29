# Offline governance comparison

The consumer interface validates explicit public governance profiles and compares
sanitized observations. It contains no network client, provider, apply, dispatch
or publication operation. Live planning remains a separate trusted repository
operation.

Run the source interface from the repository root:

```sh
python3 -m scripts.consumer version
python3 -m scripts.consumer validate --profile /input/profile.json
python3 -m scripts.consumer compare --profile /input/profile.json \
  --snapshot /input/snapshot.json --revision EXACT_OBSERVED_COMMIT \
  --at 2026-12-27T10:15:00Z
```

All reports use JSON on standard output. Invalid inputs produce JSON on standard
error. The exit codes are 0 for valid profiles or matched observations, 2 for
verified drift, 3 for unavailable, stale or incomplete evidence, and 64 for
invalid input or unsupported commands. Only a matched comparison can satisfy an
offline agreement check; profile validation alone does not inspect governance.
The package includes the explicit profile and snapshot JSON schemas under
`scripts/consumer/resources/`, with a manifest binding every schema and consumer
source file. Missing or changed resources fail before validation or comparison.

## Public profile contract

Schema version 1 has exactly these fields:

```json
{
  "schema_version": 1,
  "name": "github-main",
  "repository": {
    "id": 42,
    "full_name": "example/product",
    "default_branch": "main"
  },
  "max_age_seconds": 3600,
  "settings": {"allow_squash_merge": false},
  "required_status_checks": ["tests / complete"],
  "required_approving_review_count": 0
}
```

Use the actual numeric repository ID and exact owner/name. This profile supports
the `main` default branch. Required contexts must be nonempty and unique. The
freshness bound is between one second and one day. Settings may include public
repository visibility, issues, discussions, projects, wiki, merge methods,
automatic branch deletion, auto merge and web commit signoff. Boolean settings
must be actual booleans. An omitted setting is outside the requested profile.
No repository roster or private inventory is bundled with the tool.

The `github-main` ruleset policy is shared with the source live audit: active
default-branch protection, no bypass, deletion and force-push protection,
merge commits, resolved review threads and strict context bindings to GitHub
Actions App 15368, with the explicitly supplied approving-review count (integer 0 through 6). The profile does not assert that this policy is already live.

## Sanitized snapshot contract

A snapshot has exactly `schema_version`, `repository`, `profile_sha256`,
`observed_revision`, `observed_at`, `complete`, `settings` and `ruleset`.

- `schema_version` is integer 1; `repository` exactly matches the profile.
- `profile_sha256` is the lowercase SHA-256 of the exact profile file bytes.
- `observed_revision` is the full lowercase 40-character commit observed by the
  trusted reader. It must match the separately requested `--revision`.
- `observed_at` and the explicit comparison clock `--at` use UTC timestamps
  with second precision, such as `2026-12-27T10:00:00Z`.
- `complete` is an explicit boolean. False is always unavailable.
- `settings` contains only public, typed settings. Null or a missing expected
  setting means unavailable visibility.
- `ruleset` contains the public `name`, `target`, `enforcement`, `bypass_actors`,
  `conditions` and `rules` observation. Include the complete default-ref
  conditions and all rule parameters, including check integration IDs. Null
  with complete visibility is verified absence and therefore drift. Hidden
  bypass or parameter fields cannot prove agreement.

The input limit is one MiB per file. Duplicate JSON members, non-finite numbers,
unsupported schemas, ambiguous check contexts and mismatched identities are
invalid. Stale, future, wrong-revision or partial observations are unavailable.

Comparison reports bind the repository, profile, requested revision, comparison clock and
both exact input hashes. `tool.content_sha256` hashes the consumer source files;
its `digest_kind` is `consumer-source`. The manifest also binds the exact shared pure protection policy used by the live audit; no live client or inventory is packaged. It is not an OCI manifest digest.
The qualified release record must separately bind that source identity to the
pulled OCI digest. This offline tool cannot authenticate a snapshot producer or
prove that a caller-supplied observation was actually obtained from GitHub.
Retain the independent trusted reader's provenance with the snapshot. Invalid
reports retain the verified tool and validated profile identity, plus hashes of
inputs successfully decoded before refusal. Unknown bindings are not invented;
an invalid profile cannot establish a repository identity.

## Isolated OCI candidate

Build from a committed source revision using an explicit archive context. This
excludes inventory, providers, credentials, state, plans and local evidence:

```sh
revision=$(git rev-parse HEAD)
python3 -m scripts.images.consumer_manifest --revision "$revision" \
  --archive artifacts/consumer-image/context.tar
docker build --network=none --file Dockerfile \
  --tag bijux-iac-consumer:local - < artifacts/consumer-image/context.tar
docker run --rm --network none --read-only --cap-drop ALL \
  --security-opt no-new-privileges --user 65532:65532 \
  --mount type=bind,src="$PWD/artifacts/consumer-image/input",dst=/input,readonly \
  bijux-iac-consumer:local compare --profile /input/profile.json \
  --snapshot /input/snapshot.json --revision EXACT_OBSERVED_COMMIT \
  --at 2026-12-27T10:15:00Z
```

Create `artifacts/consumer-image/` and its input directory before building.
The archive command verifies and caches locked Alpine package bytes before the
network-disabled build, and refuses unmanifested package content and source differences
from the selected committed revision. It refuses an existing output file.
The container starts in `/work`, requires no writable checkout or output mount,
and writes its report to standard output. Pass no credentials, host socket or
network. The image includes only the offline Python package on its pinned
Python base and runs with numeric UID/GID 65532. Local candidate execution is
prepublication qualification. Registry publication, supported platform claims,
anonymous digest pulls and prior-version recovery require separate accepted
release evidence.
