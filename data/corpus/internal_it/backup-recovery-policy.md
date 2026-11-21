---
doc_id: it-backup-recovery-policy
title: Backup and Recovery Policy
corpus: internal_it
category: operations
version: "2.2"
effective_date: "2026-01-01"
---

# Backup and Recovery Policy

## Scope

This policy covers backup and recovery for Meridian's production systems. It does not cover employee laptops (which are not authorised to be the sole copy of company data — store work in approved cloud services).

## Production Database (Supabase / PostgreSQL)

| Property | Value |
|---|---|
| Backup frequency | Continuous WAL archiving + daily full snapshot |
| Retention | 30 days (daily snapshots); 7 days (point-in-time recovery) |
| Storage | Supabase-managed backups in AWS S3 (same region as the primary database) |
| Cross-region copy | Daily snapshot replicated to secondary region (us-west-2 for US; eu-central-1 for EU) |
| Recovery time objective (RTO) | 2 hours for full database restore |
| Recovery point objective (RPO) | 5 minutes (continuous WAL) |

Point-in-time recovery is performed by IT / Platform Squad via the Supabase dashboard or the `supabase db restore` CLI. Only on-call engineers with break-glass access can initiate a restore.

## Object Storage (AWS S3)

Customer-uploaded files are stored in S3 with **versioning enabled**. Deleted objects are retained for 90 days (soft delete). Versioned objects are retained for 30 days. Cross-region replication is enabled for Restricted buckets.

## Application Configuration and Secrets

Application configuration is stored in AWS Secrets Manager (production secrets) and in the GitHub repository (non-secret configuration). Secrets are backed up by AWS Secrets Manager with 7-day recovery window for deleted secrets.

## Backup Testing

Backup restores are tested quarterly. The Platform Squad lead runs a restore drill to a staging environment and validates data integrity. Results are documented in the Notion runbook.

## Disaster Recovery

The DR runbook is in Notion at `Engineering → Runbooks → Disaster Recovery`. The DR plan is reviewed annually and after every SEV-1 incident that required data recovery. Recovery to a new region is tested annually.

## Laptop Data

Employees must not store business-critical data solely on their laptops. Use Google Drive, Notion, or GitHub for all work files. IT is not responsible for recovering data lost from an employee laptop. FileVault/BitLocker encryption is required; it protects data from physical theft but does not replace backup.
