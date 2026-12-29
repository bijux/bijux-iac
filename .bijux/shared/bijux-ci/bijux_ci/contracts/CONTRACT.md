# Native contract evidence

The physical `layout.json` is the partition declaration. Its count, measured
assignments and digest come from the same captured bytes. Each discovery,
execution and coverage operation uses one snapshot. Replacing the layout between
operations selects the new mapping; changing it during a read refuses the read.
Coverage groups the independently discovered universe once and retains native
case order within each partition. Every required partition and case must pass.

Schema 1 remains the default receipt format, including its complete universe.
The neutral CLI supports explicit `run --compact` and `discover --compact`.
Compact schema 2 retains the universe digest and exact count instead of repeating
its IDs in every partition. Selected, executed and per-case result IDs remain
complete. Verification still requires independently retained full discovery;
compaction cannot hide an omitted case or substitute a producer assertion for
that independent population. `CONTRACT_UNIT_COMPACT=1` selects compact Make
receipts; an empty value or `0` preserves the legacy representation. Historical
GitLab entrypoints continue producing schema 1 by default.

Discovery admits at most 100,000 distinct, nonempty UTF-8 identifiers of at most
4,096 characters each. It stops flattened iteration at the first excess case,
duplicate or transport-budget excess, preserving fixture order. The native
loader's own import and collection work precedes this flattening bound; this is
not a general sandbox or a bound on arbitrary test code.

The escaped compact JSON universe is limited to 1 MiB. A conservative 8 MiB
contract-material budget accounts for discovery, original partition receipts,
repeated discovery and retained family projections. Compact mode removes the
repeated-universe terms without removing complete selected case results. These
are admission limits, not performance or compression guarantees. Other family
evidence remains subject to its own maintained archive and observation limits.
The retained member reader and writer use the maintained artifact member limit;
archive, aggregate expansion and native observation guards remain authoritative.

Receipt publication writes and synchronizes a private, exclusive pending member
before atomically linking one complete final file. It never replaces an existing
receipt. A killed writer can leave recognizable pending evidence for inspection;
that member does not block a later attempt at the same final path. Concurrent
completions produce one winner. Readers reject symbolic links, special or oversized
files, changed bytes, duplicate JSON members and nonfinite numbers.

Browser cases and JUnit data are independently replayed by both collectors.
`owned_controls` retains the separate producer assertions and the required
`_verification: producer-asserted-unverified` classification. That classification
does not turn asserted control outcomes into independently replayed case data.
Native job/check and complete-family requirements remain separate controls.
