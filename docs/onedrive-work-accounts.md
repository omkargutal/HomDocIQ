# HomDocIQ: reading files from a company OneDrive

HomDocIQ reads mortgage and legal documents straight from OneDrive and writes an Excel report.
This page explains how to let it read a **company (work or school) OneDrive**.

There are two parts:

| Part | Who does it | How often |
|---|---|---|
| [1. Register the app](#1-register-the-app-scikiq-admin) | SCIKIQ's Microsoft Entra admin | Once |
| [2. Approve the app](#2-approve-the-app-each-organization-that-uses-it) | The IT admin of each organization whose OneDrive is read (SCIKIQ, and each client) | Once per organization |
| [3. Sign in](#3-sign-in-each-person) | Each person who runs HomDocIQ | Once per computer |

## What HomDocIQ can access

- **Read only.** It asks Microsoft for one permission, `Files.Read`: read the files of the person who signs in.
  It cannot change, delete or share anything.
- **Only that person's files**, and only while they are signed in on that computer.
- **No passwords are stored.** Sign-in happens on Microsoft's own page. HomDocIQ keeps the sign-in token
  in `data/onedrive_token.json` on that computer, readable only by that user.
- Files are fetched one at a time and kept in memory while they are read. They are not saved to disk.

---

## 1. Register the app (SCIKIQ admin)

1. Go to <https://entra.microsoft.com> and sign in as an admin of the SCIKIQ directory.
2. Open **Identity** > **Applications** > **App registrations** > **New registration**.
3. Fill in:
   - **Name:** `HomDocIQ`
   - **Supported account types:** **Accounts in any organizational directory (Any Microsoft Entra ID tenant - Multitenant)**.
     This lets clients use the same app, after their own admin approves it.
   - **Redirect URI:** leave empty.
4. Click **Register**.
5. Open **Authentication**. Under **Advanced settings**, set **Allow public client flows** to **Yes**. Click **Save**.
6. Open **API permissions** > **Add a permission** > **Microsoft Graph** > **Delegated permissions**.
   Tick **Files.Read** and click **Add permissions**. Leave the `User.Read` permission that is already there.
7. Still on **API permissions**, click **Grant admin consent for SCIKIQ** and confirm.
8. Open **Overview** and copy the **Application (client) ID**. Send it to the HomDocIQ team.
   It is not a secret, but there is no need to post it publicly.

There is no client secret or certificate to create: HomDocIQ signs people in with Microsoft's
device code sign-in.

---

## 2. Approve the app (each organization that uses it)

Because HomDocIQ comes from another organization, most companies only let an admin approve it.
Until then, people see a message that an admin must approve the app.

**Easiest way:** the admin signs in to HomDocIQ once (step 3, below) with their own admin account. On
Microsoft's permission page, they tick **Consent on behalf of your organization** and click **Accept**.
After that, everyone in the organization can sign in.

**Or, in the Entra admin center:** once someone has tried to sign in, HomDocIQ appears under
**Identity** > **Applications** > **Enterprise applications**. Open it > **Permissions** >
**Grant admin consent**.

Things that can block sign-in:
- Some organizations turn off **device code sign-in** with a Conditional Access policy. If so, the admin
  needs to allow it for HomDocIQ, or for the people who use it.
- An app from an unverified publisher shows a warning on the permission page. This is expected for now.

---

## 3. Sign in (each person)

In the HomDocIQ folder, set these two lines in `.env`:

```ini
ONEDRIVE_CLIENT_ID=<the Application (client) ID from part 1>
ONEDRIVE_AUTHORITY=https://login.microsoftonline.com/organizations
```

Then turn on the project's Python (see the README) and run:

```sh
python -m backend.archive.onedrive login
```

It shows a web address and a code. Open the address, enter the code, and sign in with your **work**
account (for example name@company.com). Then check who is signed in:

```sh
python -m backend.archive.onedrive status
```

It should say `work OneDrive`. Signing in again replaces the earlier account.

### Choosing the folder

In the dashboard's **OneDrive** step, give the path from the top of your OneDrive, starting with `onedrive:/`.
The OneDrive web page shows that path at the top:

| OneDrive web page shows | Path in HomDocIQ |
|---|---|
| My files > A - MORTGAGE MAPS | `onedrive:/A - MORTGAGE MAPS` |
| My files > Cases > 2026.zip | `onedrive:/Cases/2026.zip` |

The path must be in **your own** OneDrive. A folder someone else shared with you is not read yet: ask them
to give you a copy, or run HomDocIQ signed in as them.

### Links in the report

The report's Location column opens the OneDrive folder on the web. If the OneDrive app syncs that folder
to this computer, the links open the files themselves. HomDocIQ looks for the synced folder in the usual
place. If yours is somewhere else, set it in `.env`:

```ini
ONEDRIVE_SYNC_FOLDER=/Users/name/Library/CloudStorage/OneDrive-CompanyName
```

---

## If something goes wrong

| Message | What to do |
|---|---|
| Your organization's IT admin must approve HomDocIQ first | Part 2 |
| That account type is not allowed | You signed in with a personal account. Sign in again with your work account |
| ONEDRIVE_CLIENT_ID is not an app this organization can use | Check the ID in `.env`. In part 1, check that **Multitenant** was chosen |
| Not signed in to OneDrive | Run the `login` command again. This is needed after changing `ONEDRIVE_AUTHORITY` |
| Not found in OneDrive | Check the path against the OneDrive web page. Letters and spaces must match |
