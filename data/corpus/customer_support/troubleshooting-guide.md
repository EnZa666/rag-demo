---
doc_id: cs-troubleshooting-guide
title: Troubleshooting Guide
corpus: customer_support
category: support
version: "2.1"
effective_date: "2026-10-01"
---

# Troubleshooting Guide

## I cannot log in

**Check your email address**: Meridian accounts are tied to the exact email used at sign-up. If you signed up with a Google account, use **Continue with Google** instead of the email/password form.

**Reset your password**: Click **Forgot password?** on the login page. The reset link expires in 30 minutes. Check your spam folder if the email does not arrive within 5 minutes.

**SSO users**: If your company uses SSO, you must log in through your identity provider. Direct email/password login is disabled for SSO-enabled accounts. Contact your IT administrator if SSO is not working.

## Notifications are not arriving

1. Check your notification preferences: **Settings → Notifications**. Each notification type (task assigned, comment mention, due date reminder) can be toggled individually.
2. Check your email provider's spam or promotions folder.
3. If using the desktop app, check that browser notifications are allowed: in Chrome, go to **Settings → Privacy and Security → Site Settings → Notifications** and ensure meridianapp.com is set to Allow.
4. Meridian sends notifications from no-reply@meridianapp.com. Add this address to your contacts or allowlist.

## A file will not upload

Maximum file size is 250 MB per attachment. Supported formats include images (JPEG, PNG, GIF, WebP), documents (PDF, DOCX, XLSX, PPTX), archives (ZIP), and plain text. Executable files (.exe, .sh, .bat) are blocked for security.

If your file is within the size limit, try a different browser. Uploads use a chunked protocol that can fail on networks with aggressive proxies.

## The page is loading slowly

Clear your browser cache and try again. If the issue persists on multiple devices, check status.meridianapp.com for active incidents. If no incident is posted and the problem continues, run the speed test at help.meridianapp.com/speedtest and include the result when contacting support.

## A task or project is missing

Tasks deleted by any workspace member go to the **Trash** (accessible from the sidebar). Projects can be archived but not permanently deleted by non-owners. If neither Trash nor Archive contains the missing item, contact support with the project name and approximate deletion date — data is retained in backups for 90 days after deletion.

## Two-factor authentication is locked out

If you have lost access to your authenticator app, use one of your saved backup codes (shown when you first enabled 2FA). If you have no backup codes, contact support@meridianapp.com from the email address on your account with a government-issued ID to verify your identity.
