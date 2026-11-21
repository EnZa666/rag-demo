---
doc_id: it-incident-escalation-runbook
title: Incident Escalation Runbook
corpus: internal_it
category: operations
version: "2.4"
effective_date: "2026-01-01"
---

# Incident Escalation Runbook

## Severity Levels

| Severity | Definition | Response Time | Example |
|---|---|---|---|
| **SEV-1** | Complete service outage or data breach affecting customers | 15 minutes | app.meridianapp.com is down; customer data exposed |
| **SEV-2** | Major feature unavailable or significant performance degradation | 30 minutes | Webhooks not firing; login latency > 5s |
| **SEV-3** | Minor feature degraded; workaround available | 2 hours | File upload failing for one browser; dashboard showing stale data |
| **SEV-4** | Cosmetic issue or minor inconvenience | Next business day | Typo in UI; email formatting off |

## Who Responds

**Primary on-call**: the Platform Squad engineer on PagerDuty rotation. The PagerDuty schedule is at `meridianapp.pagerduty.com`.

**Secondary on-call**: the Platform Squad lead.

**Incident Commander**: the on-call engineer acts as IC for SEV-3/4. For SEV-1/2, the Platform Squad lead takes IC.

**Executive notification**: VP Engineering (Marcus Chen) is paged for all SEV-1 incidents. The CEO (Priya Sharma) is notified for SEV-1 incidents involving a data breach or media risk.

## Declaring an Incident

1. Post in **#incidents** on Slack: `@oncall SEV-X: [one-line description]`
2. The PagerDuty alert fires automatically for SEV-1/2 based on Datadog monitors. For SEV-3/4, page manually via PagerDuty or Slack.
3. Create an incident document in Notion: `Engineering → Incidents → [YYYY-MM-DD] [SEV-X] [Name]`
4. Set the incident channel topic in #incidents with the current status

## Escalation Path

```
On-call engineer
  → (no response in 10 min) Platform Squad lead
    → (no response in 15 min) VP Engineering
      → (SEV-1 data breach) CEO + Legal
```

## Communication Templates

**Customer status page update (SEV-1/2)**:
```
Investigating: We are aware of an issue affecting [feature]. 
Our team is investigating. Next update in 30 minutes.
```

**Resolution update**:
```
Resolved: The issue affecting [feature] has been resolved. 
Root cause: [brief description]. Full post-mortem will follow.
```

Status page is updated via the Atlassian Statuspage API or at `meridianapp.statuspage.io`.

## Post-Incident Review

All SEV-1 and SEV-2 incidents require a post-mortem within 5 business days. Use the Notion post-mortem template. Post-mortems are blameless — focus on systems and processes, not individuals. Post-mortems are shared in #incidents and stored in `Engineering → Post-mortems`.
