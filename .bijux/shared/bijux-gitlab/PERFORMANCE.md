# GitLab pipeline performance

This snapshot uses the successful [merge request pipeline](https://gitlab.com/bijux-oss/bijux-std/-/pipelines/3188424101) for !21 and the [protected-main pipeline](https://gitlab.com/bijux-oss/bijux-std/-/pipelines/3188442654) for its merge commit `4de523982e171657ee7103dcc43976fcaa32894b`. The MR head and main merge commit are different, so their timings describe one delivery, not a controlled same-source benchmark. These are individual observations, not percentiles or forecasts.

## Observed lifecycle

| Event | Time, UTC |
| --- | --- |
| MR pipeline created | 2026-12-12 00:32:53.225 |
| MR report finished | 00:41:41.786 |
| MR merged | 00:41:44.676 |
| Protected-main report finished | 00:50:39.111 |
| Mirror publication job finished | 00:51:55.970 |

The interval from MR pipeline creation to completion of the job publishing both mirrors was about **19 minutes 3 seconds**. The job succeeded; separate per-mirror completion timestamps are not present in the examined job trace. The protected-main pipeline's GitLab `duration` field is 601 seconds and includes the downstream publication bridge: do not add the publication-job duration to it again. Its wall-clock created-to-finished interval was about 611 seconds. These numbers correct the earlier description of 10m 01s as excluding publication.

The MR's critical sequence was input planning (38.1s), contract partition 6 (342.5s), navigation qualification (72.1s) and the final report (69.6s), with intervening scheduling and startup time. Partition 6 finished at 00:39:17.066 and navigation started at 00:39:18.653. Navigation admission requires the other source-owned jobs, so bypassing that wait would change the admission contract. Contract jobs themselves do not consume the input-plan artifact.

The five largest MR operation groups by summed job duration were:

| Group | Unweighted runner seconds |
| --- | ---: |
| Browser navigation and fixture jobs | 5,806.0 |
| Six contract partitions | 1,869.1 |
| Renderer controls: interactive reports | 162.6 |
| Renderer controls: passive reader | 156.1 |
| Renderer controls: interactive make docs | 138.4 |

The 83 MR jobs totalled about 159.2 unweighted runner minutes; the 83 main jobs totalled 161.5. The 74.2-second publication job is separate from those job lists. GitLab's job queue durations sum to 16.4 seconds for the MR and 11.2 seconds for main; summing parallel queue or runner durations does not give wall time. These are not billed compute minutes: subscription factors, quota accounting and failed runs require separate billing data.

The superseded MR pipeline [3188423850](https://gitlab.com/bijux-oss/bijux-std/-/pipelines/3188423850) was cancelled; its one started input-plan job reports 37.0 seconds and 28 other jobs were cancelled with no reported execution duration. Skipped and null-duration jobs must not be treated as measured zero-cost runs. The earlier !20 main pipeline included a renderer timeout and successful retry; include retried jobs when accounting for consumption.

A [contract partition trace](https://gitlab.com/bijux-oss/bijux-std/-/jobs/18904508888) shows approximately 21 seconds for executor and environment preparation, 2 seconds for Node extraction, and 301 seconds for the `make contract-unit-tests` command. Section timestamps have one-second resolution and overlap nested sections. This single trace does not establish typical setup costs. Every partition invokes the diagram installer; eliminating Node would require preserving that contract. A separate contract image should be benchmarked against image-pull cost before adoption.

## Reproduce the job totals

Use an authenticated `glab` client and GitLab's job API. `include_retried=true` matters: a successful pipeline can contain failed attempts. The following groups browser jobs and contracts as above, prints the five largest groups, reports status counts and treats missing durations as unknown rather than observed zero:

```sh
glab api 'projects/bijux-oss%2Fbijux-std/pipelines/3188424101/jobs?per_page=100&include_retried=true' | python3 -c '
import collections, json, sys
jobs = json.load(sys.stdin)
groups = collections.defaultdict(float)
missing = 0
for job in jobs:
    duration = job.get("duration")
    if duration is None:
        missing += 1
        continue
    name = job["name"]
    group = ("browser navigation and fixtures" if name.startswith("std / navigation ") and " / " in name
             else "contract partitions" if name.startswith("std / contracts") else name)
    groups[group] += duration
print("status counts:", dict(collections.Counter(job["status"] for job in jobs)))
print("missing durations:", missing)
for name, seconds in sorted(groups.items(), key=lambda item: -item[1])[:5]:
    print(f"{name}: {seconds:.1f}s")
'
```

Check `X-Next-Page` or paginate when a pipeline can exceed 100 jobs. The job API provides start, finish, duration and queue fields; native traces provide runner sections. Publication and bridge jobs are separate API resources. Inspect the project's billing data for billed minutes, and use multiple comparable runs before claiming a durable performance change.
