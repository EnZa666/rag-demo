---
doc_id: it-password-mfa-policy
title: Password and MFA Policy
corpus: internal_it
category: security
version: "2.4"
effective_date: "2026-01-01"
---

# Password and MFA Policy

## Password Requirements

All Meridian accounts use Google Workspace as the identity provider. Google Workspace enforces:
- Minimum 12 characters
- Must not be a known breached password (checked against Have I Been Pwned corpus)
- Password rotation is **not** required unless a breach is detected

You must not reuse your company Google password on any other service. Use **1Password** (company licence) to generate and store unique passwords for every service.

## Password Manager (1Password)

All employees are provisioned a 1Password Teams account. 1Password is the only approved password manager for company credentials.

- Download from: 1password.com (use the Teams invite sent to your @meridianapp.com email)
- Use the **company vault** for all work-related credentials
- Use the personal vault (private to you) for personal passwords
- Do not store company credentials in personal 1Password accounts or browser-saved passwords
- Share credentials with teammates via 1Password shared vaults, never via Slack or email

## Multi-Factor Authentication (MFA)

MFA is **mandatory** on all of the following:

| Service | Required MFA Method |
|---|---|
| Google Workspace | Hardware key (YubiKey) or Google Prompt |
| GitHub | Hardware key (YubiKey) or TOTP app |
| AWS Console | Hardware key (YubiKey) or TOTP app |
| Rippling | Google SSO (MFA inherited) |
| Slack | Google SSO (MFA inherited) |
| 1Password | Biometric or hardware key |

**Recommended**: enrol a **YubiKey 5** as your primary MFA method. IT issues YubiKeys on request (submit an IT ticket). YubiKeys are phishing-resistant; TOTP apps are not.

**TOTP apps**: if using a TOTP app, use **1Password** (built-in) or Authy. Do not use Google Authenticator (no backup).

## Shared Accounts

Shared accounts are prohibited. Every person must authenticate with their own named account. If a service requires a shared credential (e.g., a vendor portal), store it in a 1Password shared vault and audit access quarterly. Contact IT for exceptions.

## Compromised Credentials

If you suspect your account has been compromised:
1. Change your Google Workspace password immediately
2. Notify security@meridianapp.com
3. IT will review login history and revoke sessions

Phishing attempts or credential theft attempts should be forwarded to security@meridianapp.com and then deleted.
