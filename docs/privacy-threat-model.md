# Privacy Threat Model

Invariant (spec 2.1, 15.1): Personal Dashboard content is owner-only. No manager, admin,
CEO, employee, candidate, support role or service acting for them may read it via UI, API,
services, DB queries, AI retrieval, vector search or exports.

Spec 15.1 note: owner-only governs human access. The AI service may process owner-authorized
content to deliver features; this must be disclosed in consent/privacy docs.

| # | Threat | Attack path | Controls | Tests (suite 19.1) |
|---|--------|-------------|----------|--------------------|
| 1 | IDOR | User B sends A's workspace/object id to a personal or manager endpoint | Personal routes take no user_id/workspace_id; owner derived from session (`WorkspaceContext`); object lookups always filtered by workspace/org; deny-by-default DRF perms; 404 not 403 on foreign objects | other_user_cannot_access_personal_api... |
| 2 | Manager override | Senior role opens subordinate view and reaches personal data, or impersonates | Manager view = professional repositories only; manager's own identity on every request; no token/session reuse; RBAC + relationship + scope; audit on sensitive reads | manager_view_returns_no_personal_data |
| 3 | Admin search | Org admin search/admin site indexes personal tables | Personal models not registered in Django admin; search only queries professional repos; no personal text in shared search index | org_admin_search_and_export... |
| 4 | AI retrieval leak | Job for workspace X retrieves from Y or other owner; prompt injection steers tools | Mandatory server-built `WorkspaceContext`; separate personal_*/professional_* stores and keys; mandatory payload filters; fixed tool allowlist + schema validation; app executes actions, never LLM; injected email cannot trigger unapproved action | ai_extraction_cannot_retrieve..., report_jobs_cannot_reach... |
| 5 | Export leak | Report/export joins personal data | Reporting imports professional repositories only (import-lint test); export serializers whitelist fields | org_admin_search_and_export..., report_jobs... |
| 6 | Token leak | OAuth tokens exposed in API, logs, browser, or reused across workspaces | Fernet-encrypted at rest; never serialized to API; never in logs/audit; connection bound to one workspace; revoke deletes credentials | revoked_connector_stops_jobs... |
| 7 | Context bleed on switch | Switching dashboards reuses personal context | Fresh server-side authorization per switch; frontend keeps separate route/state trees; no shared private state | switching_to_professional_does_not_reuse... |
| 8 | Log/audit content leak | Sensitive content in logs, error traces | Log metadata only; audit bodies carry no secrets or content | (Phase 5 audit completeness) |

Release rule: any red privacy test blocks the next phase.
