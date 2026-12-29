# Shared CI contracts

`bijux_ci.contracts` owns independent case discovery, measured allocation, execution outcomes and coverage. Its CLI runs with `PYTHONPATH=shared/bijux-ci python3 -B -m bijux_ci.contracts.cli` in an authored source checkout (use `.bijux/shared/bijux-ci` in consumers). The discovery command imports candidate tests and must run as a read-only candidate job with no signing identity or privileged credentials. It does not execute cases.

The aggregate validator requires a separately discovered population at the exact immutable candidate source, including the source-owned layout digest. Matching partition receipts cannot replace that owner. Discovery must be repeated independently by the reporting workload and compared with the retained discovery owner; a collector must obtain native owner/artifact identity separately. JSON data does not authenticate its own source or executor.

`shared/bijux-gitlab/contracts.py` retains the historical CLI/import entry point and archive union interface. Its historical verifier does not establish independent discovery; new producers must supply the neutral validator's required discovery argument. GitLab runtime image admission, native ownership, publisher contracts and archive compatibility remain in their historical provider package. Current execution does not import its pipeline or pull its registry image.

These are source contracts. They do not activate GitHub Actions, establish signed root execution proof or qualify a production provider.

`bijux_ci.execution.graph` derives all 84 existing physical owners from browser,
catalogue and renderer registries. It preserves six unit partitions and the
300-second renderer-control / 180-second other frontend / 1,800-second unit hard limits. The provider adapter adds
its own image and policy commands. `execution.commands` owns common commands;
`execution.environment` constructs candidate environments from an explicit public
allowlist, excluding signing transport, credentials and executable overrides.
`runtime.toolchain` owns the unchanged exact tool versions and immutable browser
base; the GitLab image and builder receipt remain historical provider-owned replay inputs.
