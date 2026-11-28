---
doc_id: it-onboarding-checklist
title: Onboarding IT Checklist
corpus: internal_it
category: onboarding
version: "2.3"
effective_date: "2026-01-01"
---

# Onboarding IT Checklist

## Before Day 1 (IT prepares)

IT completes the following for every new hire before their start date:
- [ ] Laptop ordered and shipped (arrives 3–5 business days before start)
- [ ] Google Workspace account created (@meridianapp.com)
- [ ] Slack account created and added to relevant channels
- [ ] GitHub organisation membership provisioned
- [ ] Rippling account created
- [ ] 1Password Teams invite sent
- [ ] Standard software list provisioned (Figma, Zoom, Notion via SSO)
- [ ] Kolide endpoint agent configured for the new account

If any item is not ready by the morning of the start date, IT escalates to the People Ops partner.

## Day 1 — Employee Completes

- [ ] Receive laptop and confirm it powers on
- [ ] Enable FileVault (macOS) or BitLocker (Windows) full-disk encryption
  - macOS: System Settings → Privacy & Security → FileVault → Turn On
  - Windows: IT sends a BitLocker setup script via MDM — run it from the notification
- [ ] Sign in to Google Workspace on the laptop
- [ ] Install and configure **1Password Teams**
  - Accept the invite email
  - Set up the company vault
  - Enrol biometric or hardware key unlock
- [ ] Install and configure **GlobalProtect VPN**
  - Download from IT Self-Service portal
  - Connect to `vpn.meridianapp.com`
  - Verify you can reach internal resources (try `backstage.meridian.internal`)
- [ ] Enable MFA on Google (hardware key preferred, or Google Prompt; see the Password & MFA Policy)
- [ ] Enable MFA on GitHub
- [ ] Install **Kolide** (endpoint compliance agent)
  - Download from IT Self-Service portal; follow setup wizard
  - Kolide checks your device for compliance and reports status to IT
- [ ] Set screen lock to trigger after 5 minutes (System Settings → Lock Screen)
- [ ] Connect Slack to Google SSO
- [ ] Submit the Home Workspace Self-Assessment in Rippling (HR requirement)

## Week 1 — Request Additional Access

Request any role-specific access through the IT Help Desk (Jira Service Management):
- AWS IAM (use the Cloud Access Request template)
- LangSmith (if in the AI Squad)
- PagerDuty (if on a rotational on-call schedule)
- Buildkite (all engineers)
- Datadog / Grafana (platform team and on-call engineers)

Standard tools (Notion, Figma, Zoom) are provisioned automatically; if you do not have access, open a ticket with the **Standard Tool Access** template.

## Verification

IT will check in on Day 3 to confirm all required items are complete. The Kolide dashboard shows compliance status. Incomplete items after Day 5 are escalated to the employee's manager.
