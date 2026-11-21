---
doc_id: cs-status-page-guide
title: Status Page Guide
corpus: customer_support
category: support
version: "2.0"
effective_date: "2026-10-01"
---

# Status Page Guide

## Reading the Status Page

The Meridian status page is at **status.meridianapp.com**. It shows the current operational state of each service component and a 90-day incident history.

Status levels for each component:

| Status | Meaning |
|---|---|
| **Operational** | The component is working normally. |
| **Degraded Performance** | The component is functional but slower or less reliable than normal. |
| **Partial Outage** | Some users are affected; the component is not working for all requests. |
| **Major Outage** | The component is unavailable for most or all users. |
| **Under Maintenance** | Planned maintenance is in progress; service may be interrupted. |

## Subscribing to Alerts

Click **Subscribe to Updates** on the status page to receive notifications by email, SMS, or webhook. You can subscribe to alerts for all components or select only the ones your team depends on (for example, only the API if you have an integration).

Webhook subscriptions send a POST request with a JSON payload to the URL you provide. The payload includes the component name, previous status, new status, and incident ID.

## Incident Updates

During an incident, Meridian posts updates approximately every 30 minutes. Each update includes the current status, what is known about the cause, and the next expected update time. When an incident is resolved, a final postmortem is posted within 5 business days.

If you are experiencing an issue that is not reflected on the status page, contact support — the status page can lag real-world conditions by up to 10 minutes during the initial detection phase.

## Scheduled Maintenance

Planned maintenance is announced on the status page at least 48 hours in advance for routine work and at least 7 days in advance for maintenance that may cause extended downtime. Maintenance windows are scheduled between 02:00 and 06:00 UTC on weekends to minimise customer impact.

## Historical Uptime

Meridian publishes monthly uptime figures for each component on the status page. Enterprise customers receive a detailed uptime report as part of their SLA package. See the **SLA Terms** document for uptime targets and credit procedures.
