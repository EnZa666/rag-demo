---
doc_id: it-data-classification-guide
title: Data Classification Guide
corpus: internal_it
category: security
version: "2.3"
effective_date: "2026-01-01"
---

# Data Classification Guide

## Why We Classify Data

Data classification tells you how to handle, store, and share information. Mishandling sensitive data creates legal liability, damages customer trust, and can result in regulatory fines. When in doubt about how to handle a piece of data, use the classification below to determine the right controls.

## Classification Tiers

### Restricted

The highest sensitivity. Unauthorised disclosure would cause serious harm to Meridian or its customers.

**Examples**: customer PII (names, emails, billing addresses), payment card data, authentication credentials, security vulnerability reports, M&A information, board materials, source code for unreleased features.

**Handling rules**:
- Stored only in approved systems (Supabase, Google Drive with access controls, 1Password)
- Transmitted only over encrypted channels (TLS 1.2+)
- Never in Slack (even DMs), email body text, or public GitHub issues
- Shared only with people who need it for their work (need-to-know)
- Logs must not capture restricted fields (mask PII in application logs)

### Confidential

Sensitive but not at the level of Restricted. Unauthorised disclosure would disadvantage Meridian or its partners.

**Examples**: business strategy documents, financial forecasts, employee compensation data, vendor contracts, non-public product roadmap.

**Handling rules**:
- Stored in Google Drive (access-controlled) or Notion (team-restricted pages)
- Shareable internally but not externally without approval
- Do not paste into AI tools

### Internal

Information intended for all Meridian employees but not the public.

**Examples**: internal policies, org chart, meeting notes, sprint plans, internal metrics.

**Handling rules**:
- Can be shared freely with any Meridian employee
- Not shared externally without specific business reason

### Public

Information already publicly disclosed or intended for public release.

**Examples**: product documentation, blog posts, press releases, public GitHub repositories.

**Handling rules**:
- No restrictions on sharing

## Handling Customer Data

Customer data (data stored in Meridian by or about our customers) is **Restricted** by default regardless of its content. Access to customer data in production is limited to on-call engineers (via audit-logged break-glass access) and the Customer Support team (scoped to their own customers). Never copy customer data to development or staging environments.

## Data Residency

Restricted data for EU customers must remain in the EU region (Supabase `eu-west-1`). The application routes by customer region automatically. Do not migrate EU customer data to US buckets without explicit Security and Legal approval.
