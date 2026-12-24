# DSA Conference Cloud

A multi-organisation Django conference service based on the supplied Terms of Reference and [implementation plan](IMPLEMENTATION_PLAN.md). Upgrades are manual; live payment and outbound email services are not enabled.

## Self-service workspaces and public demo

Run `python manage.py migrate` and `python manage.py runserver 127.0.0.1:8000`. No seed commands are required for the [full application demo](http://127.0.0.1:8000/demo/). Enter the on-screen single-use code within five minutes in the same browser. This public guest gate does not authenticate a customer. Each guest gets a private, migrated copy of `demo.sqlite3`, with refreshed event dates and Pro limits. Use the dashboard role selector to switch between ten sample users. Changes persist across refreshes and roles until the 30-minute deadline. End demo removes the copy without signing out a customer. Use fictional data only; external services remain disabled.

Demo databases and uploads live under `MEDIA_ROOT/guest-demos` on the application host. Use a single host with private writable storage shared by its workers. Expired sessions cannot access their copy. Cleanup runs on expiry checks and new demo sign-ins; schedule `python manage.py cleanup_guest_demos` every few minutes to reclaim abandoned copies during idle periods. Keep the bundled snapshot fictional and read-only; do not replace it with customer data.

- Organisers start at `/start/`, create an account, then create an organisation and its first conference. Existing users can create another organisation from Conferences. Use the workspace switcher to move between accessible organisations.
- Free includes 2 conferences per organisation. Pro includes 20, priced by quotation. Drafts, clones and completed events count. Existing organisations default to Free; over-limit organisations retain their records and can edit but not create or clone.
- An unrestricted organisation administrator selects **Conferences → Request Pro quote**. The request records the account email and timestamp. Platform staff check **Django admin → Organisations** for non-empty quote dates, contact the customer and handle payment offline. After agreement, edit the correct organisation, select **Pro** and save to clear the pending request. No automatic renewal or charge occurs.

The interface is an original TailAdmin-inspired dashboard with Material-style cards, input fields, status chips, responsive navigation and light/dark themes. It does **not** bundle TailAdmin, React Material UI, remote fonts, CDN assets or third-party frontend packages.

## Requirements and dependency approval

- Python 3.12.
- Django 5.2.19 and the dependencies in [requirements.txt](requirements.txt).
- Render deployment adds Gunicorn, WhiteNoise, psycopg and dj-database-url. Obtain any required organizational approval before installing.

The application uses SQLite locally, Django templates, plain CSS/JavaScript and Python's standard library. It makes no outbound AI or payment calls.

Install dependencies with `python -m pip install -r requirements.txt` before running a fresh checkout. Gunicorn is installed on Linux (Render), not Windows.

## Run locally on Windows

From this directory:

```powershell
python manage.py migrate
python manage.py seed_demo
python manage.py upgrade_demo
python manage.py runserver 127.0.0.1:8000
```

Open <http://127.0.0.1:8000/>. Your working database, local development signing key and private uploads persist locally and are excluded from Git. A separate fictional `demo.sqlite3` snapshot is included for quick setup.

`seed_demo` prints a generated password for all `demo.*` accounts on first creation. To choose the initial password instead, set `DSA_DEMO_PASSWORD` to a unique value of at least 12 characters before seeding, and remove that environment variable afterward. Do not put credentials in source files or command history.

If the demo already exists, the command leaves data and passwords unchanged. To set a new password for an existing account:

```powershell
python manage.py changepassword demo.admin
```

`upgrade_demo` is an additive, repeatable development-only command. Run it after migrations to add extended fixtures without resetting accounts, passwords, submissions or reviews. It also creates a separate **Workflow Sandbox Conference** for demonstrating configurable forms and three-round reviews; the original conference's review settings are locked once assignments exist.

### Use the included SQLite demo snapshot

The committed `demo.sqlite3` is freshly generated from the seed commands, **not copied from a working installation**. It contains the extended fictional dataset, but no usable account passwords, login sessions, Benson account, private uploads or signing key. All email addresses use reserved `.invalid` domains.

On a fresh checkout, use the snapshot instead of running `seed_demo`:

```powershell
if (Test-Path .\db.sqlite3) {
    throw "A working database already exists. Keep it; do not overwrite it with the demo snapshot."
} else {
    Copy-Item .\demo.sqlite3 .\db.sqlite3
}
python manage.py migrate
python manage.py upgrade_demo
python manage.py changepassword demo.admin
python manage.py runserver 127.0.0.1:8000
```

Set passwords interactively for any other `demo.*` accounts needed for role demonstrations. Running `seed_demo` against the snapshot intentionally does not enable logins or reset passwords. `upgrade_demo` recreates the fictional sample presentation in local private storage. Use the working copy, not the tracked snapshot, at runtime; changes to local accounts and data must not be committed. Snapshot event dates reflect when it was generated; seed a new local database when fresh relative dates are needed.

Demo accounts:

| Username | Role / demonstration |
| --- | --- |
| `demo.admin` | Organisation administration and integrated dashboard |
| `demo.manager` | Conference operations, attendees and exhibition |
| `demo.chair` | Assignments, review consolidation and committee decisions |
| `demo.reviewer` | Assigned, anonymized review copies and independent scoring |
| `demo.author` | Own abstracts, revisions, registration and invoices |
| `demo.attendee` | Registration, invoice, badge and public programme |
| `demo.exhibitor` | Exhibition availability, reservations and own invoices |
| `demo.finance` | Financial ledger and finance CSV export |
| `demo.programme` | Session scheduling and programme publication |
| `demo.staff` | Attendee lookup, paid-attendee check-in and badge verification |

Seeded sample accounts cannot log in. The dataset includes 500 registrations, 150 abstracts, 20 reviewers, 25 booths and five sponsors, all fictional. Capacity is 600 so additional registrations can be demonstrated. Seeded historical check-ins and payments are illustrative rather than actual event activity.

Demo administrators are deliberately **not** Django platform superusers. For trusted platform administration, create a separate account using `python manage.py createsuperuser`. Never expose Django's development server to a public network.

## Implemented workflows

- Organisation membership checks on every conference workspace request, including expiry.
- Conference creation from an existing workspace, configuration, conference listing and public event pages.
- Public account creation and low-privilege organisation joining for open conferences.
- Personal conference registration, consent capture, capacity enforcement and invoice creation.
- Manual check-in, printable badges and signed token verification, with paid-invoice and replay checks.
- Abstract drafts, submission, pre-review editing, immutable submitted snapshots, revisions, search and status filters.
- One to five configurable review rounds, weighted rubric snapshots, reviewer assignment, deadlines, conflict declarations, draft/final scores and comments.
- Reviewer copies use the assigned immutable version and withhold structured identity fields.
- Committee decisions after completed reviews in every configured round, author notifications and decision history.
- Idempotent accepted-abstract conversion to sessions with source traceability and speaker details.
- Room and primary-speaker overlap checks, scheduling within event dates and public programme publication.
- Interactive conceptual booth layout, 30-minute reservations, expiry handling and invoice-linked allocation.
- Sandbox-only payment confirmation, duplicate-payment protection and printable invoice views.
- Sponsorship records, package labels, commitments, deliverables and fulfilment status.
- Personal notifications, business audit records, scoped dashboards and CSV reports with spreadsheet-formula protection.
- Rule-based operational summaries explicitly labeled **not generative AI**.
- First-workspace onboarding, configuration cloning, branding, member administration and optional event-restricted/expiring grants.
- Conditional submission fields, additional-review/deferral decisions, withdrawal and submission fees.
- Private PDF/PNG/text uploads with signature/size checks, authorized downloads, hashes and a production quarantine boundary.
- Speaker profiles, additional speakers, capacity-aware personal agendas, calendar downloads and immutable programme publications.
- Local QR badge images, credential revocation, on-site batch check-in and session attendance. Native camera scanning requires browser `BarcodeDetector` support; USB/paste/manual entry remains available.
- A tab-scoped check-in queue retains opaque credentials during transient failures; explicit synchronization confirms each item. It is not a full offline application or an offline attendee roster.
- Exhibitor profiles/representatives, consent-checked lead capture, sponsorship package booking and partner self-service.
- Configurable booth positions, promo discounts, tax snapshots, sandbox instalments/refunds and immutable transaction entries.
- Persistent email/SMS preview outbox with manual simulated processing, visible failures and retry. No messages leave the application.
- Deterministic extractive summaries, lexical similarity flags, expertise/workload reviewer suggestions and a permission-scoped query assistant.
- Native XLSX, DOCX and basic PDF reports; programme/proceedings/calendar exports, audit views and a scoped JSON ZIP export without badge credentials or passwords.

The prototype starts with two Django apps: `accounts` owns identity/tenancy, while `events` contains the first integrated vertical slices. Explicit access checks and transactional service functions separate HTTP handling from business transitions. Splitting domains into the plan's additional apps should follow stable interfaces and real delivery needs rather than creating fourteen empty apps in advance.

## Walk through the prototype

1. Sign in as `demo.admin` and explore the live dashboard, abstract filters, attendee list and exhibition layout.
2. Sign out using the profile menu. As an author, create an abstract and submit it. Drafts are not reviewable.
3. As an administrator or committee chair, assign a reviewer for round 1.
4. As that reviewer, add a score and comments and finalize. A conflict excludes the evaluation from decision prerequisites.
5. Assign and complete round 2. A second-round assignment requires a completed first-round review of the current submission version.
6. As committee chair or organisation administrator, record a decision and rationale. The author receives an in-platform notification.
7. As administrator, convert an accepted submission to a programme session. Schedule it and publish the programme. Repeating conversion does not duplicate the session.
8. For registration, use a newly joined account or an unregistered demo account. Open its invoice and select **Simulate successful payment**.
9. As event staff, find the participant and check them in, or verify the signed token from their printable badge.
10. Reserve an available booth, review its invoice and complete the sandbox payment before expiry.
11. Export the reports available to the signed-in role.

### Extended demo journeys

1. As an organisation administrator, use **People & access** to create a member and limit their access to selected events. Restricted administrators cannot administer organisation memberships.
2. Switch to **Workflow Sandbox Conference**, open **Workflow & branding**, and inspect the conditional grant-reference field, weighted rubric and three review rounds. Review configuration locks after the first assignment.
3. Use **Private documents** to upload a PDF/PNG/UTF-8 text file, and **My speaker profile** to edit your biography and publishing consent. Author-entered text and documents are not automatically anonymized.
4. As an exhibitor, create a company profile, confirm a booth through its sandbox invoice, and capture a consenting attendee's badge credential. Revoked consent removes their contact details from lead listings/exports.
5. In **Finance**, demonstrate partial payments, discounts and refunds with rationale. `DEMO20` is a registration discount in the original event. These are fictional entries, not money transfers.
6. Publish the programme, change a draft session, and observe that attendee/public views retain the published snapshot until republishing. Add a published session to a personal agenda and download its calendar.
7. Compose a message in **Communications**, process the local outbox and inspect/download its preview. Missing email addresses produce visible failures that can be retried after correction.
8. Use **On-site check-in desk** with a USB scanner or pasted QR payload. The integrated browser may not support native camera detection; always verify the intended physical scanners before an event.
9. Inspect **Integration readiness** for all explicitly disabled/live-service boundaries. The local assistant and analysis pages do not call an AI model.

All dates and form input times currently use Africa/Nairobi. Existing sample events are dated relative to the day the dataset was created.

## Validation

```powershell
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test events
```

The suite covers the original workflows plus conditional fields/weighted three-round reviews, event-restricted access, upload authorization/quarantine, partial payments/refunds, package capacity, lead consent, simulated delivery failures, immutable publication, QR credential rotation, malformed batch input, real document structure and rendered expansion pages. The demo-data test verifies dataset sizes, additive upgrades and repeatability.

The UI was also checked in a local browser at desktop and mobile widths. Load, penetration and complete WCAG audits are not yet production acceptance evidence.

## Configuration

| Variable | Local default | Notes |
| --- | --- | --- |
| `DJANGO_DEBUG` | `true` | Set to `false` outside local development |
| `DJANGO_SECRET_KEY` | Generated in ignored `.local-secret-key` | Required environment secret with debug disabled |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1,[::1]` | Comma-separated explicit hostnames |
| `DATABASE_URL` | Unset (local SQLite) | PostgreSQL URL; required on Render |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Empty | Comma-separated HTTPS origins for custom domains |
| `SANDBOX_PAYMENTS` | `true` in debug mode only | Always disabled when debug is false |
| `DSA_DEMO_PASSWORD` | Randomly generated | Used only on initial demo creation; development only |

With debug disabled, HTTPS redirects, secure cookies and HSTS are enabled. These flags do not make this prototype production-ready. Review deployment settings on approved infrastructure before using any real data.

## Deploy a demonstration on Render

The [Render Blueprint](render.yaml) creates a free Python web service and a free PostgreSQL database. It generates the signing secret and connects the database automatically. Do not upload your local database, `.local-secret-key`, `.env` or private files.

1. Push this repository to GitHub. In the [Render dashboard](https://dashboard.render.com/), select **New > Blueprint**, connect the repository and select the branch containing `render.yaml`.
2. Review the resources and confirm both use the **Free** plan. Enter `DJANGO_SUPERUSER_USERNAME`, `DJANGO_SUPERUSER_EMAIL` and a strong, unique `DJANGO_SUPERUSER_PASSWORD` when prompted. These are Render environment secrets, not repository files.
3. Deploy the Blueprint. The build installs dependencies and collects static assets. Each startup applies migrations, runs the idempotent `bootstrap_admin` command and starts Gunicorn. Migrations run at startup because free services do not support pre-deploy commands or interactive shells.
4. Open the service's HTTPS URL, sign in at `/login/` with your bootstrap account, then use **Create an organisation workspace** to create your organisation and first conference. `/admin/` is available for trusted platform administration.
5. After the first successful startup, remove **all three** `DJANGO_SUPERUSER_*` variables from the web service's Environment page and redeploy. The account remains in PostgreSQL. Restarts do not reset its password or promote existing ordinary accounts. Partial bootstrap configuration fails explicitly.

Render's hostname is added automatically to allowed hosts and trusted CSRF origins. HTTPS proxy headers are trusted only when `RENDER=true`. For a custom domain, also set `DJANGO_ALLOWED_HOSTS` to its hostname and `DJANGO_CSRF_TRUSTED_ORIGINS` to its full HTTPS origin.

To connect an existing Render PostgreSQL database instead, create a **Web Service** manually using the build/start commands in `render.yaml`, Python 3.12.10 and the same environment variables. Set `DATABASE_URL` to that database's **internal database URL**, keep both resources in the same region, and generate `DJANGO_SECRET_KEY` in Render. Render supplies `RENDER` and `RENDER_EXTERNAL_HOSTNAME`; do not set these locally. Restrict database external access in Render's database settings.

### Free-tier and demonstration limits

- Free web services sleep after 15 minutes without traffic; waking takes about a minute. Free PostgreSQL databases expire after **30 days** and have no managed backups. Upgrade or export data before expiry. See [Render's current free-tier limits](https://render.com/docs/free).
- Local files disappear on service restarts/redeployments. The database is external and persists within its plan's lifetime, but uploaded files do not. This configuration is **not suitable for persistent uploads**; approved external/private storage is still required.
- A new PostgreSQL database starts empty; local SQLite/demo data is not transferred. Do not run development-only seed commands by enabling public debug mode.
- Debug remains disabled. Simulated payments stay disabled and downloads of unscanned uploads remain blocked. Email/SMS and AI integrations remain simulations or disabled boundaries.
- This is a demonstration deployment, not production acceptance. Use fictional data only and address the gates below before real use.

## Outstanding production gates

This is an expanded demonstration, **not the full production SaaS platform**. See [the full plan](IMPLEMENTATION_PLAN.md) for subsequent milestones.

- Custom role definitions, automated subscription billing and invitation-only tenant policies remain outstanding. Event restrictions narrow built-in organisation roles; they do not assign different roles within each event.
- Joining an open public conference intentionally creates a low-privilege organisation membership. Private/invitation-only tenants need a different onboarding policy before launch.
- Upload checks are not malware scanning, redaction or content disarm. Downloads of unscanned files are denied with debug disabled. Structured-field anonymization does not remove identities from free text or documents.
- Scheduling checks rooms and explicitly assigned primary/additional speakers, not every mentioned co-author/moderator.
- QR encoding is fixed version 3-L for opaque badge payloads. Validate physical scanner interoperability and browser camera support before operational use.
- Payments are local simulations. Live gateways, signed webhooks, fiscal tax compliance and settlement reconciliation need approved integrations. The demo tax percentage is not jurisdiction-specific accounting advice.
- Sponsor contracts/e-signatures, automated benefit fulfilment, complex exhibition halls and production representative identity checks remain outstanding. Booth positions are a conceptual local layout, not a CAD editor.
- Email/SMS outbox processing is manually triggered and simulated, not a scheduled live delivery service. Automated reminders, bounce handling and operational workers remain outstanding.
- No AI provider is enabled. Extractive summaries/similarity flags are not plagiarism detection or generative AI; reviewer suggestions require human approval. The assistant recognizes bounded topics rather than arbitrary natural-language queries.
- Native PDF output supports Western European text only and explicitly rejects unsupported scripts; Unicode content can use DOCX/XLSX. Document exporters are intentionally minimal, not full Office layout engines.
- PostgreSQL concurrency/load acceptance, persistent encrypted file storage, malware scanning, privileged-user MFA, login abuse protection and operational monitoring remain outstanding. Render deployment dependencies and infrastructure must follow organizational approval requirements.
- Full offline operation, localization content, retention/deletion jobs, encrypted backups/restoration, external API integrations and disaster recovery remain pending. The JSON ZIP export is not a complete restorable database backup.
- SQLite is not accepted for 200 concurrent production users. Capacity and allocation paths have transactional tests, but concurrency/load acceptance must run against the approved production database.

Do not use the development prototype for real financial, personal or confidential research data before these production gates are addressed.
