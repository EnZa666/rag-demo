---
doc_id: it-cloud-resource-provisioning
title: Cloud Resource Provisioning
corpus: internal_it
category: infrastructure
version: "2.3"
effective_date: "2026-01-01"
---

# Cloud Resource Provisioning

## Overview

Meridian runs production infrastructure on AWS (us-east-1 primary, eu-west-1 for EU customers) and uses Supabase for managed PostgreSQL and pgvector. Cloud resources are provisioned through Terraform (IaC) and must not be created manually in the AWS console except during a declared incident.

## Who Can Provision Resources

| Resource Type | Who Can Provision | Method |
|---|---|---|
| Production AWS resources | Platform Squad | Terraform PR (approved by Platform lead) |
| Staging/dev AWS resources | Any engineer | Terraform PR (self-merge allowed) |
| Supabase projects | Platform Squad | Supabase CLI + Terraform |
| New AWS IAM roles | IT / Security | Terraform PR (requires Security review) |
| DNS records | Platform Squad | Terraform PR |

## Terraform Workflow

1. All Terraform for Meridian infra lives in the `meridian-infra` GitHub repository
2. Changes go through a PR — open a PR, CI runs `terraform plan`, Platform lead reviews the plan output
3. Merge triggers `terraform apply` via Buildkite
4. Production changes require at least one reviewer from the Platform Squad

For emergency changes during a SEV-1 incident, the on-call engineer may apply changes directly with `terraform apply` and must file a retroactive PR within 24 hours.

## Cost Controls

AWS budgets are set per team. The budget for each team is listed in the `meridian-infra` repo README. If your Terraform change will increase monthly costs by more than $500, tag the PR `cost-review` and add the CFO (Sophie Williams) as a reviewer.

Resource tagging is mandatory. All AWS resources must have:
- `team`: the squad that owns them
- `environment`: `production`, `staging`, or `dev`
- `service`: the application or component name
- `cost-centre`: the GL code (from Finance)

Resources without tags are flagged by the weekly cost audit and may be terminated after a 7-day notice.

## Requesting Cloud Access

Engineers need AWS IAM access to work with cloud resources. Submit an IT ticket using the **Cloud Access Request** template. Specify:
- AWS account (production, staging, dev)
- Services you need access to (S3, RDS, Lambda, etc.)
- Read-only or read-write
- Duration (permanent or time-limited)

Access is provisioned via the least-privilege IAM role that covers the stated need. Production access is audited quarterly; unused access is revoked.

## Supabase Project Management

Supabase projects are created by IT. To request a new project (e.g., for a new tenant isolation requirement or a new corpus), open an IT ticket with the project name, region, and owner. The connection strings are stored in AWS Secrets Manager and injected via environment variables — never hardcoded.
