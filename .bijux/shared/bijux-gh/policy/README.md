# Current-head human review

`reviews.py` owns the candidate review decision policy. `render_approval.py`
embeds it in `../ci/review-decision.yml` so the base-context producer executes
only trusted inline policy code. It never checks out candidate source, restores
candidate caches or grants signing, repository-write or publication permissions.
The historical `../workflows/pr-approval-policy.yml` remains the default managed
source until this candidate has actual signed-root and event-attachment
qualification and an accepted adoption change. Merely adding this source does
not change any consumer or the disabled foundation Actions setting.

Complete bounded REST reviews must agree with an independent GraphQL review-ID
census. Both are paginated completely, have unique numeric/node identities and
stable totals. Review order is `(submitted_at, numeric review ID)`. The last
owner `APPROVED`, `CHANGES_REQUESTED` or `DISMISSED` review is decisive; a later
`COMMENTED` review neither approves nor revokes. Approval must name the exact
fresh PR head. Draft/closed PRs, stale approvals, missing pages, nonhuman authors,
ambiguous IDs and changed observations fail. Dependency proposals remain
notification-only and cannot produce qualifying human approval.

Owner self-signoff is explicitly separate from independent approval. It requires
all of the following:

- Current human author and signoff actors are `bijux`, immutable numeric user ID
  `222414480`, native account type `User`.
- The `owner-self-signoff` label is present, and the latest corresponding
  labeled/unlabeled event is an owner-authored label application. Another actor
  cannot apply the label on the owner's behalf.
- An unedited, non-application owner issue comment contains exactly
  `owner-self-signoff: FULL_CURRENT_HEAD_SHA`. Only surrounding whitespace is
  ignored. `created_at` must equal `updated_at`; edited comments cannot preserve
  owner attribution while another editor substitutes the head.
- The latest exact current-head signoff/revocation comment by `(created_at,
  numeric comment ID)` is a signoff. The exact revocation syntax is
  `revoke-owner-self-signoff: FULL_CURRENT_HEAD_SHA`. A fresh head needs a new
  unedited comment. Later ordinary comments do not silently revoke signoff.
- Complete REST comments and label events agree with independent GraphQL
  comment-ID and labeled/unlabeled timeline-ID populations. The timeline census
  requests only label/unlabel nodes and consumes every selected cursor page.
  GitHub's `totalCount` still describes the global timeline, including unrelated
  inline-only reviews that may have no timeline node; it bounds that census but
  is never used as its selected label count. Exact node IDs must agree with the
  separately complete REST label-event history. All reviews retain their own
  complete REST/GraphQL ID census. Missing pages, duplicate or unrelated nodes,
  hidden labels and revocations remain refusals.

Write the head-bound comment first, then apply the label. If the label is already
present, remove and reapply it after the comment. The existing
`pull_request_target` labeled/unlabeled/synchronize events trigger fresh
assessment; review submission/dismissal triggers reassessment too. No new
issue-comment event is admitted. The event PR head must still equal the fresh
head, and all material PR, review and signoff populations are read again before
emitting a sanitized decision. The collector must independently validate the
actual target/review run/check attachment and signed root; an empty REST
`run.pull_requests` is not permission to invent PR source objects or borrow a
validation role.

One observation family has at most 40 requests, ten 100-member pages per
collection, 16 MiB total response bytes, 1 MiB per response and 60 seconds. Fixed
GitHub origins and redirect refusal protect tokens. Exhaustion or unavailable
fields remains non-accepting. Synthetic tests qualify policy behavior only;
actual sandbox and foundation event qualification remain separate obligations.
