---
doc_id: it-offboarding-checklist
title: Offboarding IT Checklist
corpus: internal_it
category: offboarding
version: "2.3"
effective_date: "2026-01-01"
---

# Offboarding IT Checklist

## Overview

When an employee leaves Meridian, IT coordinates with People Ops to revoke access and recover hardware. This checklist applies to both voluntary and involuntary separations.

## People Ops Triggers IT

People Ops notifies IT at least **5 business days before the employee's last day** for planned separations, or immediately for involuntary separations. IT's ticket is created automatically via a Rippling workflow when People Ops updates the employee's departure date.

## Access Revocation (Last Day)

On the employee's last day, IT revokes access in this order:

**Immediate revocation (within 1 hour of last day)**:
- [ ] Google Workspace account suspended (login blocked; email auto-replies to manager)
- [ ] Slack account deactivated
- [ ] GitHub organisation membership removed
- [ ] 1Password Teams membership revoked
- [ ] PagerDuty account deactivated (remove from all rotations first)

**Within 24 hours**:
- [ ] AWS IAM user deactivated (console access revoked; programmatic keys deactivated)
- [ ] Supabase direct access revoked
- [ ] Datadog / Grafana access revoked
- [ ] Buildkite membership removed
- [ ] Any external vendor accounts where the employee held admin access (audit via IT portal)
- [ ] OAuth tokens issued to the employee's Google account revoked

**Data and email**:
- [ ] Email forwarding set to manager for 30 days (then deleted)
- [ ] Google Drive files transferred to manager (Shared Drive files stay in place)
- [ ] Slack message history retained per data retention policy (3 years); DMs are not transferred

## Hardware Recovery

- [ ] IT sends prepaid shipping label to employee's last-known address within 1 business day of departure
- [ ] Employee returns laptop within 5 business days
- [ ] IT wipes the device on receipt (remote wipe via MDM if physical return is delayed)
- [ ] Hardware not returned within 30 days is invoiced to the employee at replacement cost

## Remote Wipe

If a device is not returned within 10 business days or the separation is involuntary and hardware is not surrendered:
- IT triggers remote wipe via MDM (Kandji for macOS, Intune for Windows)
- Remote wipe is logged in the IT audit trail
- Recovery from remote wipe is not possible

## Verification

IT marks the offboarding complete in Rippling once all items are checked. People Ops confirms final pay is processed only after IT signs off on equipment return.
