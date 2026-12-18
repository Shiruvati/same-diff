# Live AWS Evidence Checklist

Checklist for exercising one upstream sample commit end to end (`GitHub PR -> CI -> isolated AWS sample deployment -> verified Lambda invocation -> teardown`) using the [upstream AWS deployment guide](https://github.com/prooflinedev/ai-review-benchmarks/tree/main/aws) and storing the receipts in Same Diff (`/report` -> **Live Evidence**).

No cloud infrastructure is provisioned automatically by this repository.

## Methodological note

The upstream starter Lambda opens a fresh in-memory SQLite database on each invocation. A successful Lambda invocation verifies upstream packaging, CI checks, and runtime handler execution, but it does not reproduce the shared-file concurrency race in Case `07`. Same Diff enforces distinct receipt labels (`local_smoke_check`, `ci_workflow`, `live_aws_invocation`) so local checks and cloud invocations are never conflated.

## Checklist

1. **Account isolation & cost check**
   - Use a personal/sandbox AWS account with billing alerts enabled and least-privilege IAM permissions.
2. **GitHub PR & CI**
   - Push app-only `pilot/base` and the pinned target branch (e.g. `pilot/07` at `68ef658388c5cc9ec890d030918fb6a0b36ea369`) to a private test repository.
   - Open a PR, verify CI passes, and record `commit_sha`, `pr_url`, and `workflow_url` under `environment_label = "ci_workflow"`.
3. **Isolated AWS deploy & invocation**
   - Deploy the sample stack from the pinned commit per the upstream guide.
   - Invoke the Lambda once with a synthetic payload and capture the AWS `RequestId`.
   - Record the receipt in Same Diff under `environment_label = "live_aws_invocation"`.
4. **Teardown**
   - Delete the deployed stack and verify associated Lambda functions, CloudWatch log groups, and IAM roles are removed.
   - Log teardown confirmation in the receipt notes.
