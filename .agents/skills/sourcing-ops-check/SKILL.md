---
name: sourcing-ops-check
description: Run read-only daily ops checks, pre-restock anti-oversell & banned-word checks, multi-channel weighted-FX reconciliation verification, and safe Plan 2 cloud deploy/drain workflows for the ai-commerce-sourcing-ledger workspace. Use when inspecting Plan 2 production status/exceptions, preparing 16688/Taobao restocks or copy updates, reconciling multi-channel profit/cashflow, or deploying Plan 2 changes.
---

# Sourcing Ops Check (`ai-commerce-sourcing-ledger`)

Repository-scoped operational workflow for `ai-commerce-sourcing-ledger`. Keep all diagnostics read-only by default; any production mutation, code revocation, restock upload, refund action, or cloud deploy/rollback requires explicit user authorization for that action.

## 1. Plan 2 Production Status & Exception Triage (Read-Only First)

- Always inspect the live cloud instance via `plan2-prod` / `pwsh -File .\scripts\plan2-cloud.ps1` (run from repo root), never local `data/redeem.sqlite3` unless the user explicitly asks for local `dry_run` debugging.
- Standard read-only checks:
  ```powershell
  pwsh -File .\scripts\plan2-cloud.ps1 -Action status
  pwsh -File .\scripts\plan2-cloud.ps1 -Action health
  pwsh -File .\scripts\plan2-cloud.ps1 -Action logs
  ```
- When inspecting production SQLite over SSH, feed read-only Python via stdin here-string (never nested inline quotes):
  ```powershell
  @'
  import sqlite3
  conn = sqlite3.connect("file:/opt/plan2_redeem_service/data/redeem.sqlite3?mode=ro", uri=True)
  print(conn.execute("SELECT status, COUNT(*) FROM codes GROUP BY status").fetchall())
  '@ | ssh plan2-prod '/opt/plan2_redeem_service/.venv/bin/python -'
  ```
- Prioritize exception queues:
  - `needs_manual_review`: separate `LOW_BALANCE` (auto-resets to `unused` after top-up and price/stock checks so the buyer can resubmit, or reset manually via `reset-unused`), `UPSTREAM_EMPTY_DELIVERY` (verify upstream & fill delivery manually), and price-breaker/upstream failures.
  - **Anti-double-redeem rule**: before manually fulfilling an order via a backup upstream, revoke (`revoked`) the Plan 2 code first and verify persistence.
- **16688 smart shelf patrol (read-only audit first)**:
  ```powershell
  uv run python scripts/smart_16688_ops.py --mode audit
  ```
  Inspect stock drift, forced platform off-shelf items, and pending imports before requesting authorization for `--mode apply`.
- **Dot email/IMAP/Webhook fulfillment patrol**:
  - Check `codes` where `sku_key = 'ultra_exclusive_admin'` (inspect `dot_fulfillment_json` for Dot provider) for stalled `purchasing` / `waiting_fulfillment` / `needs_manual_review` records exceeding `PLAN2_DOT_REPLY_TIMEOUT_MINUTES`.
  - Verify `poller_health` / IMAP polling liveness in `/api/v1/health` and recent `/api/v1/webhooks/dot` logs (never print `PLAN2_DOT_WEBHOOK_TOKEN` or IMAP credentials).
- **B2B Agent Portal (`/agent`) & Partner API patrol**:
  - Inspect read-only SQLite tables `agents`, `agent_wallet_ledger`, `agent_orders`, `agent_order_items`, and recent non-2xx rows in `agent_api_logs` to verify wallet balance reconciliation, order fulfillment status, and zero cross-tenant leakage.

## 2. Pre-Restock, Pricing & Copy Gate

- Check `docs/sku-and-copy-spec.md` before updating any listing, FAQ, or restock batch for Plan 2. Verify live listings and stock separately from the SKU registry.
- **Tight-stock anti-oversell cap**: never apply a flat batch size (e.g., 30 codes) to low-inventory SKUs. Cap uploaded codes below the verified upstream sellable stock.
- **16688 degraded mode**: when 16688 OpenAPI returns 503/unavailable, follow the degraded manual restock & post-verification SOP in `docs/maintenance.md` and run conflict checks before uploading codes.
- **Buyer-facing copy boundary**: keep buyer pages clear, neutral, and action-oriented. Never leak upstream names, internal error codes, or defensive merchant jargon on buyer-facing UI.
- **Design drift check**: any Plan 2 frontend visual update must align with `plan2_redeem_service/frontend/DESIGN_REFERENCE.md` and rebuild `plan2_redeem_service/frontend/dist/`.

## 3. Multi-Channel Reconciliation & Cashflow Verification

- Follow `docs/reconciliation-and-risk-ops.md`:
  - Compute **realized profit** using **actual weighted FX rate** and **actually consumed orders** (never a hardcoded estimate rate or raw wallet top-up totals), netting platform fees, marketing deductions (e.g. coin discounts), and offline refunds.
  - Track **cashflow** separately from profit: explicitly show long-settlement locked funds, upstream wallet balance, and usable operating cash.

## 4. Safe Local Validation & Cloud Deploy / Rollback

- Run all affected module local validation gates defined in root `AGENTS.md` before any authorized commit or deploy.
- Deploy or roll back strictly from repo root via `pwsh -File .\scripts\plan2-cloud.ps1 -Action backup | deploy | rollback`, respecting the built-in `purchasing` drain check (details in `plan2_redeem_service/AGENTS.md`).
- Never print `.env` secrets, tokens, real customer contacts, order IDs, or card credentials in logs, docs, or versioned files.
