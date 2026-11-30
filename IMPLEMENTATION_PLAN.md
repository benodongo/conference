# DSA Conference Platform: Production Implementation Plan

## 1. Basis and delivery decision

Source: `Conference_Abstract_Submission_,Management_System.docx`, supplied by the user.

This plan covers the full production platform, with the working prototype in section 13 of the source document as the first delivery milestone. The user approved starting implementation on November 30, 2026.

### Implementation status

The first integrated Django prototype is implemented with an original, locally hosted TailAdmin-inspired/Material-style interface. It uses only the approved installed Django dependency set and Python's standard library. No theme package or frontend dependency was installed.

Delivered demo slices cover tenant/event-scoped access and onboarding, conditional submission forms, configurable weighted one-to-five-round review, immutable versions/publications, private documents and profiles, registration/check-in with QR credentials, personal agendas, partner portals/leads/packages, conceptual booth positioning, sandbox discounts/tax/instalments/refunds, a simulated persistent outbox, native document exports, audit views and deterministic assistance. The illustrative dataset and focused integration tests are included. An additive `upgrade_demo` command preserves existing users and workflows while adding the expanded fixtures.

This does not mark M0-M8 as fully accepted. Live delivery/payment/AI integrations, approved malware scanning, MFA, full offline operation, subscription billing, custom roles and production operational acceptance remain outstanding. Local substitutes are visibly labeled and disabled where appropriate outside development. [README.md](README.md) contains run instructions, demo journeys and the explicit production-gap register.

The initial implementation groups the integrated workflow models in `events` alongside a separate `accounts` app, using explicit access and transaction service boundaries. The additional bounded apps below remain the target decomposition as those domains mature; empty apps were not created merely to mirror the roadmap.

Dependency boundary confirmed by the user:

- Use the already-installed Django 5.2.19, its existing dependencies, and the Python standard library only.
- Do not install other Python packages, JavaScript packages, frontend frameworks, CDN assets, or externally hosted fonts.
- Installed software is not generally evidence of organizational approval; this approval applies to the dependency boundary above.
- No source code, abstracts, personal information, or other sensitive material may be sent to unapproved external services.
- Database drivers, deployment software, payment providers, AI services, identity providers, and other infrastructure require separate organizational approval where applicable.

The proposed implementation uses Python 3.12 and Django templates with locally maintained CSS and minimal plain JavaScript. No additional application libraries are required for the initial development foundation.

## 2. Product boundaries and acceptance

Deliver one integrated, modular, multi-tenant product, not separate conference and abstract applications. Shared identity, finance, notifications, audit history, and reporting connect both environments.

First acceptance milestone: the fictional Africa Innovation and Knowledge Conference, with two days, approximately 500 attendees, 150 submissions, 20 reviewers, two review rounds, 20 exhibitors, five sponsors, and 25 booths. These are demonstration fixtures, not production limits or actual DSA operational data.

Full production acceptance additionally requires tenant isolation, operational integrations, privileged-user MFA, approved hosting, load and accessibility testing, disaster recovery exercises, and operational handover. Demonstration substitutes must never be presented as production integrations.

## 3. Architecture that can grow without a rewrite

### Application shape

Use a Django modular monolith with one transactional database. Avoid microservices initially: the critical workflows span registrations, invoices, submissions, decisions, and sessions and benefit from atomic transactions.

Proposed Django project: `conference_platform`, with these bounded applications:

| Application | Responsibilities |
| --- | --- |
| `accounts` | Custom user model, organisation memberships, event roles, temporary access, profiles |
| `tenancy` | Organisations, tenant resolution, branding, enabled modules, subscription entitlements |
| `events` | Conferences, dates, venues, tracks, rooms, registration categories, event websites |
| `registration` | Registrations, invitations, groups, waitlists, attendance, badges and check-in |
| `submissions` | Calls, versioned forms, authors, files, submission versions and lifecycle |
| `reviews` | Review rounds, rubric versions, assignments, conflicts, evaluations and decisions |
| `programme` | Speakers, sessions, abstract conversion, scheduling, publication and personal agendas |
| `exhibition` | Halls, floor plans, booths, reservations, exhibitors, representatives and leads |
| `sponsorship` | Packages, contracts, sponsor commitments, benefits and deliverables |
| `finance` | Prices, taxes, discounts, invoices, transactions, refunds and reconciliation |
| `communications` | Templates, notifications, email outbox, delivery attempts and reminders |
| `reporting` | Permission-scoped dashboards, exports and management summaries |
| `intelligence` | Approved AI integration boundary, suggestions, provenance and human approval |
| `audit` | Business audit records, authorized operational access and retention jobs |

Keep cross-module operations in explicit service functions with transactions. Use ordinary Django forms, model validation, permissions, and ORM queries instead of inventing a generic framework.

### Interfaces and background processing

- Server-rendered, accessible pages first; small JavaScript enhancements for floor plans and interactive forms.
- Django `JsonResponse` endpoints for required integrations and interactive controls; no additional API framework.
- Version integration endpoints and document schemas, authentication, authorization, error formats, pagination and idempotency.
- Use a transactional outbox and Django management commands run by an approved scheduler for bounded background jobs. Persist attempts, leases, retry schedules, errors and dead-letter state.
- Do not send confirmation emails or call external providers inside database transactions.
- Start with polling where adequate. Introduce a queue or real-time framework only after an approved dependency decision and measured need.

### Persistence and deployment

- SQLite is suitable for local development and an isolated demonstration, not acceptance of 200 concurrent production users.
- Target PostgreSQL for production, conditional on approval of the database service and Python driver. Do not claim production concurrency guarantees on SQLite.
- Model transactional invariants with foreign keys, check constraints and unique constraints; use database locking where supported.
- Keep uploaded files private, outside static assets and source control. Use approved encrypted storage and malware scanning before production uploads.
- Use environment-specific configuration, secrets supplied by the deployment platform, TLS termination, private database networking and an approved production application server.
- Keep database-specific code limited and explicit so development behavior does not accidentally become the production concurrency contract.

## 4. Tenancy and authorization

- Define the custom user model before the first migration.
- Use shared user identities with explicit organisation memberships and event-scoped role grants. A user may belong to multiple organisations.
- Every tenant-owned record has an organisation; event-owned records additionally belong to a conference. Validate parent/child tenant consistency during writes.
- Resolve tenant context from authenticated membership and verified routing, never from an untrusted request field alone.
- Require tenant and permission scoping on HTML views, JSON endpoints, admin actions, exports, file downloads, jobs and integration callbacks.
- Django's model permissions alone are insufficient for tenant and record-level access. Centralize permission checks and scoped querysets; test both permitted and denied cases.
- Separate platform administration from tenant operations. Any exceptional platform access to client data must be explicitly authorized and audited.
- Implement the document's role matrix, including finance, event staff, programme coordinators, reviewer, author, sponsor and exhibitor representatives. Add custom roles by composing explicit capabilities.
- Expire temporary grants and enforce expiry on each access, not only in a nightly cleanup.
- Reviewers see only assigned submissions. Anonymized responses, templates, downloads and exports must omit identifying information; hide neither merely with CSS nor JavaScript.
- Full author anonymity in document contents cannot be guaranteed by metadata filtering: use screened/redacted reviewer copies and document that limitation.
- Privileged-user MFA is a production gate requiring an approved identity provider or maintained MFA dependency. Do not implement custom cryptography.

## 5. Core data and invariants

| Domain | Principal records and invariants |
| --- | --- |
| Organisation | Organisation, Membership, EventRoleGrant, Branding, Entitlement; scoped uniqueness and access expiry |
| Conference | Conference, Track, Room, RegistrationCategory, ConferenceDay; valid date ranges, timezone-aware times |
| Registration | Registration, Guest, Invitation, Attendance, SessionAttendance; explicit capacity and waitlist rules |
| Abstract | CallForSubmissions, FormSchemaVersion, Submission, SubmissionVersion, Author, Attachment; immutable submitted versions and traceability |
| Review | ReviewRound, RubricVersion, ReviewerProfile, Assignment, ConflictDeclaration, Evaluation; assignments scoped to a round and submission version |
| Decisions | CommitteeDecision and history; only authorized humans decide, with recorded rationale and policy prerequisites |
| Programme | SpeakerProfile, Session, Presentation, PublicationVersion; source-submission traceability and scheduling validation |
| Exhibition | Hall, Booth, Reservation, Exhibitor, Lead; exclusive live allocation and server-enforced expiry |
| Sponsorship | Package, Sponsorship, Deliverable; availability and benefit fulfilment tracked independently of payment |
| Finance | Invoice, InvoiceLine, PaymentAttempt, Transaction, Refund, DiscountRedemption; exact decimals, currency consistency and immutable posted records |
| Operations | Notification, OutboxMessage, JobAttempt, AuditEvent, AIAction; tenant scope, provenance and visible failures |

Never store payment-card details. Preserve original financial records through corrective entries, not destructive edits.

## 6. Workflows to implement

### Conference and registration

1. Create or clone configuration without copying registrations, transactions, reviews, credentials or consent.
2. Configure dates, venue, format, tracks, participant categories, limits, fees, tax, branding and public content.
3. Publish the conference and open registration according to configured dates.
4. Register individuals or groups, capture explicit privacy choices, and enforce capacity transactionally.
5. Issue confirmation, invoice where needed, participant portal access and a scoped check-in credential.
6. Support invitations, RSVP, substitutions, cancellations, waitlists and appropriate audit records.
7. Record conference/session check-in and check-out with duplicate-scan protection and authorized manual lookup.

### Abstracts, review and programme

1. Publish calls with category-specific deadlines, fees, eligibility, form versions and word limits.
2. Authors save drafts, manage co-authors and upload allowed supporting files.
3. Final submission freezes a version, validates requirements and queues confirmation.
4. Administrators screen submissions and assign reviewers for each configured round.
5. Reviewers declare conflicts, save draft evaluations and finalize scores and comments against a versioned rubric.
6. Committee users compare completed evaluations, disagreements, payment state and recorded conflicts.
7. Authorized humans record accepted, revision-required, rejected, waitlisted, deferred or additional-review decisions.
8. Authors receive appropriate notifications and may submit revisions according to the configured lifecycle.
9. Accepted submissions convert idempotently into presentations/sessions, preserving original content, authors, attachments and review traceability.
10. Programme coordinators assign speakers, rooms and times; validate overlap and capacity; publish a versioned agenda.

Submitted and finalized records require explicit reopening rather than silent mutation. Decision changes retain history and trigger clearly identified notifications. Round transitions and final-decision prerequisites must be configured and enforced server-side.

### Exhibition and sponsorship

1. Administrators draw/configure halls and booths using coordinates rendered as local SVG.
2. Display availability, pricing, categories, accessible booth details and a keyboard-operable list alternative.
3. Reserve booths with transaction-safe exclusivity and an explicit expiry time.
4. Create an invoice and initiate approved hosted checkout or a clearly labeled local sandbox flow.
5. Confirm allocation only through authorized, verified payment/allocation rules.
6. Handle late payment after reservation expiry through reconciliation; never silently double-allocate a booth.
7. Provide exhibitor and sponsor portals for profiles, representatives, materials, contracts, deliverables and payment state.
8. Capture leads only with appropriate attendee consent and tenant/exhibitor-level permissions.

### Payments

- Keep registration, submission, booth and sponsorship charges distinct while using the same invoice/payment infrastructure.
- Support currencies, tax snapshots, restricted discounts, instalments, outstanding balances, refunds and reconciliation.
- Prevent concurrent discount over-redemption and duplicate invoice/payment processing.
- Verify provider signatures, expected amount, currency, merchant/account context and invoice identity before posting.
- Use idempotency keys and unique provider transaction identifiers; browser redirects alone do not prove payment.
- Keep development payment simulation restricted to non-production environments and clearly labeled.
- Live integration and provider-specific sandbox testing depend on approved providers, credentials and callback specifications.

## 7. Configurability and user experience

- Use a validated, versioned JSON schema stored in the database for configurable fields. Render through Django forms using an allowlist of field and condition types.
- No executable expressions, arbitrary templates or user-provided HTML execution.
- Define bounded workflow transitions rather than a user-programmable workflow engine in the first release.
- Build all eleven portals in Annex 2 as permission-driven views over shared records, not independent data silos.
- Responsive layouts, visible errors, keyboard navigation, focus states, labels, contrast and status announcements are acceptance criteria.
- Use Django translation facilities from the outset; English first. Additional translations require editorial review.
- Brand via validated settings and local assets. Do not copy benchmark products' proprietary designs or code.

## 8. AI, exports and integrations under the approved dependency boundary

| Capability | Initial implementation | Production approval or limitation |
| --- | --- | --- |
| Analysis and reviewer suggestions | Transparent keyword/rubric checks and workload-based suggestions, explicitly labeled rule-based | Actual AI classification, summaries and evaluation assistance require an approved model/service |
| Administrative assistant | Permission-scoped structured queries and predefined summaries | Not described as generative AI; natural-language AI requires a separately approved integration |
| AI reporting and recommendations | Clearly labeled deterministic reports first | No external model calls or training use without explicit approval and privacy controls |
| Email | Django email backend and persistent outbox; local console/file backend for development | Approved SMTP service, credentials, sending identity and delivery monitoring |
| SMS, SSO, CRM, LMS, video and accounting | Document integration contracts and configuration boundaries | Provider selection, security review and approved adapters before activation |
| QR badges | Signed, revocable check-in tokens and manual lookup foundation | Standards-compliant QR rendering/scanning requires an approved library or approved device/service; a token alone is not a QR code |
| CSV and calendar | Standard-library CSV, safe spreadsheet cells, iCalendar text export | Test escaping, timezones and download permissions |
| PDF | Print-friendly pages for browser printing | Not a server-generated PDF export; approved renderer needed for that requirement |
| Excel and Word | CSV and HTML reports as explicitly labeled interim alternatives | Native XLSX/DOCX output requires an approved library or a separately reviewed format implementation |
| Upload scanning | Private storage, size/type checks and quarantine boundary | Approved malware-scanning service required before production file release |
| Offline check-in | Online/manual contingency first | Secure offline credentials, limited local data, expiry, revocation and conflict-aware synchronization require a dedicated later implementation and review |

Do not silently replace mandatory document requirements with these interim options. Track each as an outstanding acceptance gate until approved and delivered.

AI features must be tenant-configurable, disabled by default until approval, auditable and clearly distinguished from human output. Record provider/model identity, authorized input scope, output provenance and human disposition without unnecessarily retaining sensitive prompt content. Never autonomously accept or reject submissions.

## 9. Delivery sequence

The order below is dependency-based. Calendar dates and staffing require agreement after scope review.

| Milestone | Work and prerequisites | Exit criteria |
| --- | --- | --- |
| M0: Discovery and approvals | Approve this plan; resolve production hosting, data residency, dependency source, payment, AI, identity and retention decisions | Signed scope, role matrix, data classification and approval register |
| M1: Foundation | Project scaffolding, settings, custom user, tenancy, permissions, audit, accessible layout, CI and initial migrations | Cross-tenant negative tests pass; reproducible setup without new dependencies |
| M2: Conferences and registration | Event configuration, branding, public site, categories, registration, consent, capacity and notifications; depends on M1 | Registration and participant portal work end to end; capacity and ownership enforced |
| M3: Abstracts and peer review | Versioned forms, authors, files, screening, reviewer assignments, two rounds, anonymization and decisions; depends on M1/M2 event foundation | Independent role-based submission-to-decision demonstration |
| M4: Programme and speakers | Accepted-submission conversion, speaker portal, rooms, sessions, conflicts and publication; depends on M3 | Accepted abstract appears once in an approved public programme |
| M5: Finance and commercial workflows | Invoice/payment core, discounts, booths, sponsorships, deliverables and portals; depends on M1/M2, with submission fees linked to M3 | Race-safe booth allocation and reconciled, idempotent sandbox payments |
| M6: Integrated demonstration | Dashboards, CSV reports, rule-based assistance, realistic fixtures and all available section 13 journeys; depends on M2-M5 | Repeatable stakeholder demo; unavailable integrations explicitly disclosed |
| M7: Production integrations | Approved database/driver, MFA, payment gateway, email, QR, scanning, exports and AI as approved; depends on M0 approvals and relevant modules | Mandatory integration tests pass in staging; no simulated production features |
| M8: Production readiness | Load, accessibility, security, recovery, monitoring, data migration, operational training and UAT; depends on M7 | All mandatory acceptance gates met and launch approved |
| M9: Product expansion | Advanced intelligence, full localization, additional gateways, ecosystem integrations and mobile/offline experiences | Individually accepted releases with compatibility and migration plans |

Milestones can be split into reviewable vertical slices. Parallel work must not bypass shared finance, tenancy or authorization invariants. The full production platform is a multi-milestone engineering engagement, not a single unverified prototype delivery.

## 10. Verification and measurable acceptance

Use Django's test runner, `unittest`, Django's test client and standard-library tools for automated checks within the current dependency boundary. Use `check`, migration checks, and production `check --deploy` against appropriate settings.

Focused automated coverage:

- Attempt cross-tenant reads/writes, guessed identifiers, exports, attachments, admin actions and role escalation.
- Verify revoked/expired membership and event grants immediately deny access.
- Test author ownership, deadline boundaries, word limits, form-version changes and submission history.
- Verify reviewer assignment restrictions, conflict declarations, blind-review output and finalization rules.
- Complete two review rounds, compare scores, record authorized decisions and test revision/resubmission.
- Convert an accepted abstract repeatedly and prove one traceable result; reject conversion of non-accepted submissions.
- Test room/speaker overlaps, boundary times, timezones and unpublished programme visibility.
- Race the final registration place, final discount redemption and same-booth reservation on the production database.
- Replay payment callbacks; reject invalid signatures, mismatched amounts/currencies and cross-tenant invoice references.
- Test refund limits, partial payments, failed email jobs, retries, expiry and reconciliation.
- Verify scan replay behavior, revoked credentials, authorized manual check-in and lead-sharing consent.
- Exercise upload authorization, quarantine, disallowed files, CSV formula injection and export redaction.
- Verify AI-disabled behavior, scoped inputs, human approval and explicit unavailable-provider errors.

System acceptance:

- Seed the section 13 illustrative dataset reproducibly, clearly labeled fictional; no default production passwords.
- Demonstrate each section 13.3 journey with separate role accounts.
- Measure standard page response times on an agreed representative workload and approved staging infrastructure: proposed p95 below three seconds with at least 200 concurrent users. Agree request mix, think time, dataset size and test duration before treating the target as accepted.
- Verify no loss or duplication of confirmed submissions, financial records or allocations during retry/restart tests.
- Conduct manual keyboard, screen-reader and responsive checks against WCAG 2.2 AA alongside automated checks where approved tooling is available.
- Perform authorized security assessment and remediation before production.
- Restore database and documents into a separate environment, demonstrating the proposed 24-hour RPO and eight-hour RTO.

Browser print views, manual check-in and rule-based summaries do not pass native PDF, QR or AI acceptance by themselves.

## 11. Operations, privacy and handover

- Separate development, test, staging and production environments; use synthetic data outside production.
- Configure secure cookies, CSRF, trusted hosts/origins, HTTPS, safe redirects, login abuse controls, session expiry and password reset.
- Keep secrets out of source control; disable debug in production and avoid logging credentials, tokens, abstract content or payment secrets.
- Audit privileged changes, role grants, decisions, assignments, exports, financial actions and approved AI use. Restrict audit access and provide protected production log retention.
- Agree lawful bases, privacy notices, consent, data residency, retention schedules and data-subject request handling under applicable law, including Kenya's data protection framework.
- Reconcile deletion requests with statutory financial/audit retention; apply documented access restrictions and minimization.
- Back up database and documents, encrypt backups, restrict access and regularly exercise restoration.
- Monitor errors, job failures, email failures, suspicious access, payment discrepancies, storage and database health.
- Document support hours, incident ownership, escalation, release/rollback procedures, upgrade review and post-deployment maintenance.

Handover deliverables: source code, migrations, approved dependency manifest, setup/deployment guide, architecture and data model, API contracts, role matrix, user/admin guides, demo script, integration register, test evidence, recovery runbook and outstanding limitations.

## 12. Decisions required before implementation and production

Before implementation:

1. Approve this architecture and milestone sequence, beginning with M1 and the integrated prototype path.
2. Confirm branding ownership, terminology, initial languages and the people authorized to accept work.
3. Agree initial role permissions and the first conference's review rubric, anonymization and decision rules.

Before relevant production milestones:

1. Approve the package source/version policy and any additional dependencies, including database driver, MFA, QR, exports and deployment tooling.
2. Select hosting, production database, encrypted storage, malware scanning, scheduler and monitoring.
3. Select payment providers, currencies, tax policies, refund/allocation rules and reconciliation ownership.
4. Approve email/SMS and identity providers.
5. Decide AI provider/model, residency, retention, prohibited input categories and contractual training restrictions.
6. Agree upload formats/limits, retention, legal notices, lead-sharing consent and offline check-in scope.
7. Agree workload/performance test profile, recovery objectives, support expectations, staffing, budget and delivery dates.

Until these decisions are approved, progress only on milestones that do not depend on them, and keep production-only capabilities visibly unavailable rather than emulated.
