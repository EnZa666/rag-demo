---
doc_id: cs-security-overview
title: Security Overview
corpus: customer_support
category: security
version: "2.1"
effective_date: "2026-10-01"
---

# Security Overview

## Data Encryption

All data in transit is encrypted using TLS 1.2 or higher. Data at rest is encrypted using AES-256. This applies to all customer data stored in Meridian's databases, file storage, and backup systems.

Encryption keys are managed by Meridian using AWS Key Management Service (KMS). Enterprise customers can optionally provide their own keys (Customer-Managed Keys) under the **Bring Your Own Key** add-on.

## Authentication

Meridian supports:
- **Email and password** — passwords are hashed with bcrypt (cost factor 12)
- **Google OAuth 2.0** and **Microsoft OAuth 2.0** — no password stored by Meridian
- **SAML 2.0 SSO** — available on Professional and Enterprise plans; supports Okta, Azure AD, Google Workspace, and any compliant IdP
- **Two-factor authentication (2FA)** — TOTP authenticator apps and FIDO2/WebAuthn hardware keys

## Access Controls

Workspace roles (Owner, Admin, Member, Guest) control what actions each user can perform. Project-level visibility settings restrict which workspace members can see a project. No data from one Workspace is accessible to members of another Workspace, even within the same billing organisation.

## Compliance

| Certification / Standard | Status |
|---|---|
| SOC 2 Type II | Certified (annual audit) |
| ISO 27001 | Certified |
| GDPR | Compliant; Data Processing Agreement available on request |
| CCPA | Compliant |
| HIPAA | Not covered — Meridian is not a HIPAA Business Associate |

The most recent SOC 2 report is available to Enterprise customers under NDA. Request it through your account manager.

## Penetration Testing

Meridian conducts annual penetration tests with a third-party security firm. Summary results are available to Enterprise customers under NDA.

Customers may not conduct their own penetration tests against Meridian's shared infrastructure without written authorisation. If your security policy requires a pen test, contact security@meridianapp.com to arrange a coordinated test.

## Vulnerability Disclosure

Report security vulnerabilities to security@meridianapp.com. Meridian acknowledges reports within 48 hours and targets remediation within 30 days for critical issues. Responsible disclosure reporters are credited in release notes (unless they prefer anonymity).

## Data Residency

By default, all customer data is stored in the United States (AWS us-east-1). Enterprise customers can select EU data residency (AWS eu-west-1) or request a custom region. Data residency options are set at workspace creation time and cannot be changed retroactively without a full data migration.
