# GitLab standards execution

The repository root disables GitLab pipelines. This package retains the
GitLab adapter needed by existing standards consumers and historical publication
records; GitHub is the current foundation validation and publication route.
Reproduce an earlier provider execution from its exact source revision and
receipt rather than re-enabling its pipeline on current `main`.

`pipeline.py` composes the standards-only job graph. `execute.py` admits the
native GitLab project, pipeline, job, checkout and ref identity before running a
declared job. It records commands and their real exit codes under `artifacts/`.
Shared provider identity and the Python bootstrap live in `shared/bijux-ci`.
Contract tests retain six source-owned partitions and use a hash-locked Python
environment; the OpenAPI tools use their separate lock.

The adapter does not execute browser, renderer or documentation jobs. Those
implementations are owned by [bijux-ui](https://github.com/bijux/bijux-ui).
The existing pinned runtime image remains a transitional dependency and still
contains browser tooling. Removing that image is separate from transferring UI
ownership.

The publication and policy modules retain their own admission and evidence
contracts. Their presence does not activate a GitLab pipeline or authorize a
publication. Historical runtime and publication details remain available in
their original Git revisions.
