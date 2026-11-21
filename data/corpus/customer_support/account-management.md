---
doc_id: cs-account-management
title: Account Management
corpus: customer_support
category: account
version: "2.2"
effective_date: "2026-10-01"
---

# Account Management

## Changing Your Name or Email

Your **display name** can be changed at any time from **Profile → Personal Settings → Display Name**. The change is visible immediately to all workspace members.

Your **login email** requires verification. Go to **Profile → Personal Settings → Email**, enter the new address, and click **Send Verification**. A link is sent to the new address. The change takes effect only after you click that link. During the transition, the old email remains active for login.

## Password and Security

Change your password from **Profile → Personal Settings → Security → Change Password**. You will be asked to confirm your current password first. After changing your password, all other active sessions are signed out automatically.

Enable **two-factor authentication (2FA)** from **Profile → Personal Settings → Security → Two-Factor Authentication**. Meridian supports authenticator apps (Google Authenticator, Authy, 1Password) and hardware security keys (FIDO2/WebAuthn). SMS-based 2FA is not supported.

## Managing Workspace Members

Workspace Owners and Admins can invite, remove, and change roles for members. Go to **Settings → Members**. To remove a member: click the three-dot menu next to their name and select **Remove from Workspace**. Removed members lose access immediately. Their tasks remain assigned to them and must be reassigned manually.

**Transferring ownership**: Each Workspace has exactly one Owner. To transfer ownership, go to **Settings → Members**, find the target user, and click **Transfer Ownership**. The current Owner is downgraded to Admin. This action cannot be undone by the new Owner alone — contact support if you need to reverse it.

## Deleting Your Account

To delete your personal account, go to **Profile → Personal Settings → Account → Delete Account**. This removes your personal data and signs you out of all Workspaces. If you are the sole Owner of any Workspace, you must transfer ownership or delete the Workspace before deleting your account.

Workspace deletion is permanent and cannot be undone. All projects, tasks, files, and member records are removed. A 48-hour grace period applies — the deletion can be cancelled from the confirmation email sent to the workspace owner.

## Data Export

Export all your Workspace data from **Settings → Data → Export Workspace**. The export is a ZIP file containing JSON for all tasks and projects, plus all uploaded files. Large exports may take up to 30 minutes to generate; you will receive an email with a download link.
