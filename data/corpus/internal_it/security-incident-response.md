---
doc_id: it-security-incident-response
title: Security Incident Response
corpus: internal_it
category: security
version: "2.4"
effective_date: "2026-01-01"
---

# Security Incident Response

## What Is a Security Incident

A security incident is any event that may have compromised the confidentiality, integrity, or availability of Meridian systems or data. Examples:
- Suspected phishing attack or credential compromise
- Unusual account activity (login from an unexpected country, unexpected OAuth grants)
- Malware or ransomware on a device
- Accidental exposure of customer data (wrong recipient, public S3 bucket)
- Vulnerability exploited in a production system
- Insider threat (data exfiltration by an employee)

## Reporting a Security Incident

**Immediately** contact security@meridianapp.com or message @security-team in Slack. Do not delay to investigate yourself — time is critical. Include:
- What you observed and when
- Which systems or data may be affected
- What you have already done (e.g., changed your password)

For a **potential data breach** involving customer PII, also notify your manager and the VP Engineering immediately — do not wait for security to respond first.

## Incident Response Process

**1. Detect and report** (you): report the incident as described above.

**2. Triage** (Security team, within 30 minutes): Security assesses the scope and severity. If the incident involves customer data, Legal is notified at this stage.

**3. Contain** (Security + Platform Squad): actions may include revoking sessions, rotating credentials, isolating affected systems, or disabling accounts. The on-call engineer assists.

**4. Investigate**: Security reviews logs (Datadog, AWS CloudTrail, Google Workspace Admin) to determine the full scope of the incident.

**5. Notify**: if the incident involves a data breach affecting EU customers, GDPR requires notification to the supervisory authority within 72 hours of becoming aware. Legal handles this. For US customers, state breach notification laws apply. Legal is the authority on notification obligations.

**6. Remediate**: Security and the Platform Squad implement fixes. For credential compromise, all affected sessions are revoked and credentials rotated.

**7. Post-incident review**: a blameless post-mortem is written within 5 business days. Controls are updated to prevent recurrence.

## Credential Compromise Response

If you believe your account has been compromised:
1. Change your Google Workspace password immediately
2. Revoke all Google OAuth sessions (myaccount.google.com → Security → Your devices)
3. Rotate any API keys or tokens you may have exposed
4. Notify security@meridianapp.com

## Phishing

Forward phishing emails to security@meridianapp.com and then delete them. Do not click links or download attachments. Report suspicious Slack messages to @security-team. If you clicked a link before realising it was phishing, report it immediately — do not wait.
