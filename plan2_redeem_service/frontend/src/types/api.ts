export type SkuKey =
  | "ultra_shared_slot"
  | "ultra_shared_slot_random"
  | "ultra_exclusive_slot"
  | "ultra_exclusive_admin"
  | "ultra_admin_mother"
  | "gpt_plus_apple"
  | "gpt_plus_ggpay"
  | "gpt_pro_100"
  | "gpt_pro_100_x5"
  | "gpt_pro_200"
  | "gpt_pro_500"
  | "gmail_ytb_trial"
  | "gmail_new_recovery"
  | "gmail_multi_trial"
  | "gmail_old_ytb_trial"
  | "capcut_pro_30d"
  | "canva_pro_1m"
  | "gpt_business_slot_1m"
  | "gpt_business_slot_renewable"
  | "adobe_cc_account_1m"
  | "adobe_cc_slot_1m"
  | "claude_api_10m"
  | "claude_api_50m"
  | "claude_api_100m"
  | "claude_api_200m"
  | "codex_api_10m"
  | "codex_api_50m"
  | "codex_api_100m"
  | "codex_api_200m"
  | "codex_api_500m"
  | "elevenlabs_131k"
  | "elevenlabs_300k"
  | "elevenlabs_1m"
  | "gemini_pro_1m_slot_5tb"
  | "gemini_pro_3m_slot"
  | "gemini_plus_12m_link"
  | "gmail_vip_2fa"
  | "gmail_kr_aged_2fa"
  | "gpt_plus_apple_new"
  | "capcut_pro_1m_new"
  | "capcut_pro_6_7m"
  | "deepseek_api_30"
  | "gemini_api_vibi_10"
  | "minimax_300k"
  | "office_365_2y"
  | "meitu_vip_plus_30d"
  | "suno_pro_1m"
  | "perplexity_pro_1m"
  | "gpt_plus_24h"
  | "gpt_plus_king_30d"
  | "gpt_plus_student_4m"
  | "gpt_go_1m"
  | "gmail_aged_2010_2022"
  | "gmail_clean_aged_2fa";
export type ProductType = "slot" | "account";
export type FulfillmentFlow =
  | "google_ultra_slot"
  | "generic_slot"
  | "exclusive_admin"
  | "direct_account";
export type DeliveryFormat =
  | "slot_invite"
  | "store_email"
  | "email_pass"
  | "invite_link"
  | "adobe_3field"
  | "api_relay"
  | "voucher";
export type Channel = "taobao" | "16688" | "ldxp" | "agent";

export type CodeStatus =
  | "unused"
  | "validating"
  | "purchasing"
  | "waiting_fulfillment"
  | "delivered_pending_warranty"
  | "completed"
  | "needs_manual_review"
  | "revoked";

export type AdminOrderStatusFilter =
  | CodeStatus
  | "in_stock"
  | "dispatched_unused"
  | "manual_attention"
  | "pending_warranty_ack";

export type WarrantyStatus = "pending" | "submitted" | "registered_upstream";

export type TgForwardStatus = "disabled" | "pending" | "sent" | "failed";

export interface ApiErrorEnvelope {
  error_code: string;
  message: string;
  retry_after_seconds?: number;
}

export interface DeliveryCredential {
  label: string;
  value: string;
}

export interface DeliveryPayload {
  account_text: string;
  credentials: DeliveryCredential[];
  raw_lines: string[];
  delivered_at: string;
}

export interface PublicWarrantyInfo {
  status: WarrantyStatus;
  admin_email_masked: string | null;
  submitted_at: string | null;
  has_screenshot: boolean;
  note: string | null;
}

export type PublicProgressStage =
  | "queued"
  | "submitted"
  | "dispatched"
  | "accepted"
  | "processing"
  | "completed"
  | "action_required"
  | "manual_review";

export type PublicActionReason =
  | "payment_profile_open"
  | "invite_missing"
  | "buyer_action_required"
  | "other";

export interface PublicFulfillmentInfo {
  eta_text: string | null;
  submitted_at: string | null;
  completed_at: string | null;
  last_polled_at: string | null;
  elapsed_minutes: number | null;
  warranty_submitted_at?: string | null;
  exclusive_activated_at?: string | null;
  warranty_elapsed_minutes?: number | null;
  progress_stage?: PublicProgressStage | null;
  progress_label?: string | null;
  progress_hint?: string | null;
  progress_updated_at?: string | null;
  action_reason?: PublicActionReason | null;
  buyer_recheck_eligible?: boolean;
  buyer_recheck_remaining?: number;
  buyer_recheck_cooldown_seconds?: number;
}

export interface PublicCodeResponse {
  code: string;
  sku_key: SkuKey;
  sku_title: string;
  product_type: ProductType;
  fulfillment_flow?: FulfillmentFlow;
  delivery_format?: DeliveryFormat;
  channel: Channel;
  status: CodeStatus;
  buyer_email_masked: string | null;
  exclusive_invite_email?: string | null;
  delivery: DeliveryPayload | null;
  warranty: PublicWarrantyInfo | null;
  fulfillment: PublicFulfillmentInfo;
  buyer_notice: string | null;
  support_hint: string;
  support_wechat?: string;
  created_at: string;
  updated_at: string;
  cooldown_seconds?: number;
}

export interface RedeemSlotRequest {
  buyer_email: string;
  buyer_email_confirm?: string;
  preflight_confirmed: true;
}

export interface RedeemExclusiveRequest {
  buyer_email: string;
  buyer_email_confirm?: string;
  preflight_confirmed: true;
}

export interface RedeemDirectAccountRequest {
  preflight_confirmed: true;
}

export interface SubmitPublicWarrantyRequest {
  admin_email: string;
  admin_email_confirm?: string;
  note?: string;
}

export interface RecheckPublicCodeRequest {
  confirmed: boolean;
  note?: string;
}

export interface AdminCanbosoStatus {
  balance_usd: number | null;
  low_balance_threshold_usd: number;
  is_low_balance: boolean;
  checked_at: string | null;
  error: string | null;
  today_purchases?: {
    order_count: number;
    gross_usd: number;
    cancelled_count: number;
    cancelled_gross_usd: number;
  };
}

export interface AdminExclusiveTierStatus {
  tier: ExclusiveTierOverride;
  product_id: string;
  product_name: string;
  current_price_usd: number | null;
  max_cost_usd: number;
  available: number | null;
  is_available: boolean;
  price_exceeded: boolean;
}

export interface AdminSkuStatus {
  sku_key: SkuKey;
  title: string;
  product_type: ProductType;
  fulfillment_flow?: FulfillmentFlow;
  delivery_format?: DeliveryFormat;
  canboso_product_id: string;
  goods_no: string | null;
  current_price_usd: number | null;
  max_cost_usd: number;
  available: number | null;
  is_available: boolean;
  price_exceeded: boolean;
  exclusive_tier_strategy?: string | null;
  exclusive_fulfillment_provider?: string | null;
  exclusive_tiers?: AdminExclusiveTierStatus[] | null;
  unused_codes_taobao: number;
  unused_codes_16688: number;
  unused_codes_ldxp?: number;
  unused_codes_agent?: number;
  in_stock_codes_taobao?: number;
  dispatched_unused_codes_taobao?: number;
  in_stock_codes_16688?: number;
  dispatched_unused_codes_16688?: number;
  in_stock_codes_ldxp?: number;
  dispatched_unused_codes_ldxp?: number;
  in_stock_codes_agent?: number;
  dispatched_unused_codes_agent?: number;
}

export interface AdminOverviewCounts {
  total: number;
  unused: number;
  in_stock: number;
  dispatched_unused: number;
  waiting_fulfillment: number;
  delivered_pending_warranty: number;
  pending_warranty_ack: number;
  manual_attention: number;
  completed: number;
  needs_manual_review: number;
  revoked: number;
  overdue_24h: number;
}

export interface AdminTelegramWarrantyStatus {
  enabled: boolean;
  ready: boolean;
  target_configured: boolean;
}

export interface AdminLowBalanceRecoveryStatus {
  enabled: boolean;
  interval_seconds: number;
  recovered_codes: string[];
}

export type AdminQuickFilter =
  | "overdue_24h"
  | "dot_timeout"
  | "buyer_action"
  | "stuck_purchasing"
  | "needs_review"
  | "exclusive_vip";

export interface AdminSlaMetrics {
  avg_fulfill_minutes_24h?: number | null;
  p95_fulfill_minutes_24h?: number | null;
  completed_24h?: number;
  completed_7d?: number;
  overdue_24h_count?: number;
  dot_timeout_count?: number;
  stuck_purchasing_count?: number;
  buyer_action_count?: number;
  needs_review_count?: number;
  success_rate_24h?: number | null;
}

export interface AdminFinanceSummary {
  spend_24h_usd?: number | null;
  spend_7d_usd?: number | null;
  spend_24h_rmb?: number | null;
  spend_7d_rmb?: number | null;
  fx_rate?: number | null;
  orders_24h?: number;
  orders_7d?: number;
  estimated_runway_days?: number | null;
  avg_daily_spend_usd?: number | null;
}

export interface AdminErrorTopItem {
  error_code: string;
  count: number;
  latest_at?: string | null;
  sample_message?: string | null;
}

export interface AdminUrgentOrderItem {
  code: string;
  sku_key: SkuKey;
  sku_title?: string;
  channel: Channel;
  status: CodeStatus;
  buyer_email_masked?: string | null;
  buyer_email?: string | null;
  fulfillment_provider?: string | null;
  dot_stage?: string | null;
  upstream_order_code?: string | null;
  dot_ordered_seen?: boolean;
  last_error_code?: string | null;
  last_error_message?: string | null;
  elapsed_minutes: number | null;
  is_overdue_24h?: boolean;
  urgent_reason?: string | null;
  submitted_at?: string | null;
  updated_at?: string | null;
}

export interface AdminPollerHealth {
  healthy?: boolean;
  status?: string;
  last_heartbeat_at?: string | null;
  last_run_at?: string | null;
  last_error?: string | null;
  interval_seconds?: number | null;
  stale_seconds?: number | null;
}

export interface AdminUpstreamHealthSummary {
  total_skus?: number;
  healthy_skus?: number;
  broken_skus?: number;
  missing_product_ids?: number;
  out_of_stock_skus?: number;
  price_exceeded_skus?: number;
  checked_at?: string | null;
  broken_sku_keys?: string[];
}

export interface AdminOverviewResponse {
  public_base_url: string;
  canboso: AdminCanbosoStatus;
  skus: AdminSkuStatus[];
  counts: AdminOverviewCounts;
  telegram_warranty?: AdminTelegramWarrantyStatus;
  telegram_bot_delivery?: AdminTelegramWarrantyStatus;
  low_balance_recovery?: AdminLowBalanceRecoveryStatus;
  canboso_degraded?: boolean;
  canboso_error?: string | null;
  sla_metrics?: AdminSlaMetrics | null;
  finance_summary?: AdminFinanceSummary | null;
  error_top?: AdminErrorTopItem[];
  urgent_orders?: AdminUrgentOrderItem[];
  poller_health?: AdminPollerHealth | null;
  upstream_health_summary?: AdminUpstreamHealthSummary | null;
}

export interface AdminCodeSummary {
  code: string;
  batch_id?: string | null;
  sku_key: SkuKey;
  sku_title: string;
  product_type: ProductType;
  fulfillment_flow?: FulfillmentFlow;
  delivery_format?: DeliveryFormat;
  channel: Channel;
  goods_no: string | null;
  external_order_id: string | null;
  remark: string | null;
  status: CodeStatus;
  display_status?: AdminOrderStatusFilter;
  is_dispatched?: boolean;
  buyer_email: string | null;
  buyer_email_masked: string | null;
  store_email: string | null;
  upstream_order_code: string | null;
  upstream_status: string | null;
  cost_usd: number | null;
  upstream_refund_usd: number | null;
  upstream_refund_note: string | null;
  warranty_status: WarrantyStatus | null;
  fulfillment_provider?: string | null;
  dot_stage?: string | null;
  dot_timeout_alerted_at?: string | null;
  exclusive_tier?: ExclusiveTierOverride | null;
  selected_tier?: ExclusiveTierOverride | null;
  last_error_code: string | null;
  last_error_message: string | null;
  is_overdue_24h: boolean;
  elapsed_minutes: number | null;
  can_poll_upstream?: boolean;
  can_reorder?: boolean;
  can_reset_unused?: boolean;
  can_manual_deliver?: boolean;
  submitted_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface AdminManualDeliveryRequest {
  delivery_text: string;
  note?: string;
}

export interface AdminWarrantyDetail {
  status: WarrantyStatus;
  admin_email: string | null;
  submitted_at: string | null;
  registered_at: string | null;
  note: string | null;
  has_screenshot: boolean;
  screenshot_url: string | null;
  forward_template: string | null;
  auto_forwarded?: boolean;
  tg_forward_status?: TgForwardStatus | null;
  tg_message_id?: number | string | null;
  tg_sent_at?: string | null;
  tg_error?: string | null;
  activated_at?: string | null;
}

export interface AuditEventItem {
  event_id: number;
  from_status: string | null;
  to_status: string;
  reason: string;
  created_at: string;
}

export interface AdminDotFulfillment {
  provider: string;
  stage: string;
  dispatch_count: number;
  dispatch_message_id: string | null;
  dispatched_at: string | null;
  last_dispatched_at: string | null;
  reply_count: number;
  last_reply_at: string | null;
  last_reply_source: string | null;
  last_reply_status: string | null;
  last_reply_summary: string | null;
  pm_sent: boolean;
  buyer_action_code: string | null;
  buyer_action_hint: string | null;
  error_code: string | null;
  api_last_checked_at: string | null;
  api_last_status: string | null;
  timeout_alerted_at: string | null;
  buyer_recheck_count?: number;
  last_buyer_recheck_at?: string | null;
}

export interface AdminCodeDetail extends AdminCodeSummary {
  can_override_tier_before_purchase?: boolean;
  redeem_url: string;
  batch_id: string | null;
  buyer_email: string | null;
  idempotency_key: string | null;
  delivery: DeliveryPayload | null;
  warranty: AdminWarrantyDetail | null;
  dot_fulfillment?: AdminDotFulfillment | null;
  audit_events: AuditEventItem[];
}

export interface AdminCodeListResponse {
  items: AdminCodeSummary[];
  total: number;
  page: number;
  page_size: number;
}

export interface AdminIssueCodeRequest {
  sku_key: SkuKey;
  channel: Channel;
  external_order_id: string;
  remark?: string;
  exclusive_tier?: ExclusiveTierOverride | null;
}

export interface AdminIssueCodeResponse {
  code: string;
  redeem_url: string;
  wangwang_message: string;
  item: AdminCodeSummary;
}

export interface AdminBatchCodeRequest {
  sku_key: SkuKey;
  channel: Channel;
  count: number;
  goods_no?: string;
  batch_label?: string;
  skip_channel_push?: boolean;
  exclusive_tier?: ExclusiveTierOverride | null;
}

export interface AdminBatchCodeResponse {
  batch_id: string;
  sku_key: SkuKey;
  channel: Channel;
  count: number;
  codes: string[];
  export_lines_code_only: string;
  export_lines_with_url: string;
  export_lines_16688_multiline?: string;
  import_confirmed?: boolean;
  channel_push_skipped?: boolean;
  exclusive_tier?: ExclusiveTierOverride | null;
}

export interface AdminBatchSummary {
  batch_id: string;
  sku_key: SkuKey;
  sku_title?: string;
  channel: Channel;
  goods_no?: string | null;
  batch_label?: string | null;
  exclusive_tier?: ExclusiveTierOverride | null;
  count?: number;
  total_count?: number;
  unused_count: number;
  redeemed_count?: number;
  revoked_count: number;
  waiting_count?: number;
  completed_count?: number;
  created_at: string;
}

export interface AdminBatchesResponse {
  items: AdminBatchSummary[];
}

export interface AdminUpdateSkuRequest {
  max_cost_usd: number;
  goods_no?: string | null;
}

export interface AdminTestEmailResponse {
  ok: boolean;
  message: string;
}

export interface AdminUpstreamRefundRequest {
  upstream_refund_usd: number;
  note?: string;
}

export interface AdminAgisoStatus {
  configured: boolean;
  webhook_ready: boolean;
  api_ready: boolean;
  app_id: string;
  has_app_secret: boolean;
  has_access_token: boolean;
  webhook_url: string;
  api_base_url: string;
  execution_mode: string;
  auto_create_result: boolean;
  auto_dummy_send: boolean;
  auto_send_tb_card: boolean;
  auto_send_ww_msg: boolean;
  auto_revoke_on_refund: boolean;
  auto_restore_on_refund_close: boolean;
  poll_enabled: boolean;
  poll_interval_seconds: number;
  restock_enabled: boolean;
  restock_interval_seconds: number;
  restock_rules_count: number;
  sku_mappings_count: number;
  deliveries_summary: Record<string, number>;
  events_total: number;
}

export interface AdminAgisoSkuMapping {
  mapping_id?: number;
  sku_key: SkuKey;
  num_iid: string;
  sku_id: string;
  outer_iid: string;
  outer_sku_id: string;
  sku_props_contains: string;
  enabled: boolean;
  note: string;
  source: "db" | "env";
  created_at?: string;
  updated_at?: string;
}

export interface AdminAgisoSkuMappingsResponse {
  items: AdminAgisoSkuMapping[];
  env_rules: AdminAgisoSkuMapping[];
}

export interface AdminCreateAgisoSkuMappingRequest {
  sku_key: SkuKey;
  num_iid?: string;
  sku_id?: string;
  outer_iid?: string;
  outer_sku_id?: string;
  sku_props_contains?: string;
  enabled?: boolean;
  note?: string;
}

export interface AdminAgisoDelivery {
  delivery_key: string;
  tid: string;
  oid: string;
  seq: number;
  num_iid: string;
  sku_id: string;
  sku_key: SkuKey | string;
  code: string;
  buyer_nick: string;
  delivery_status: string;
  result_created: number | boolean;
  card_sent: number | boolean;
  ww_sent: number | boolean;
  dummy_sent: number | boolean;
  last_error: string | null;
  created_at: string;
  updated_at: string;
}

export interface AdminAgisoEvent {
  event_id: number;
  event_key: string | null;
  source: string;
  from_platform: string;
  aopic: number | null;
  tid: string;
  oid: string;
  status: string;
  detail: string;
  payload_summary: string;
  created_at: string;
}

export interface AdminAgisoEventsResponse {
  items: AdminAgisoEvent[];
  total: number;
  page: number;
  page_size: number;
  deliveries?: AdminAgisoDelivery[];
}

export interface AdminAgisoSyncOrdersRequest {
  lookback_minutes?: number;
  page_size?: number;
  max_pages?: number;
}

export interface AdminAgisoSyncOrdersResponse {
  modify_time_start: string;
  fetched: number;
  fulfilled: number;
  skipped: number;
  failed: number;
  items: Array<{
    tid?: string;
    status?: string;
    codes?: string[];
  }>;
}

export interface AdminAgisoRetryOrderResponse {
  status: string;
  tid?: string;
  trade_status?: string;
  codes?: string[];
  deliveries?: AdminAgisoDelivery[];
  [key: string]: unknown;
}

export interface AdminAgisoRemoteSkuItem {
  NumIid?: string | number;
  SkuId?: string | number;
  PropertiesName?: string;
  Properties?: string;
  OuterId?: string;
  Quantity?: number;
  Price?: string | number;
  [key: string]: unknown;
}

export interface AdminAgisoRemoteSkusResponse {
  items: AdminAgisoRemoteSkuItem[];
}

export interface AdminAgisoPushCardsRequest {
  sku_key: SkuKey;
  cpc_id: number;
  count: number;
  batch_label?: string;
  is_use_first?: boolean;
  allow_replace?: boolean;
}

export interface AdminAgisoPushCardsResponse {
  batch_id: string;
  sku_key: SkuKey;
  cpc_id: number;
  count: number;
  codes: string[];
  partial_failure?: boolean;
  add_success_count?: number;
  add_fail_count?: number;
  agiso_result?: Record<string, unknown>;
}

export interface AdminAgisoStockItem {
  sku_key: SkuKey;
  sku_title: string;
  cpc_id: number;
  enabled: boolean;
  min_stock: number;
  target_stock: number;
  max_push: number;
  current_qty: number | null;
  storage_found: boolean;
  needs_restock: boolean;
  planned_push: number;
  local_unused_taobao: number;
  local_in_stock_taobao: number;
  local_dispatched_unused_taobao: number;
}

export interface AdminAgisoStockResponse {
  restock_enabled: boolean;
  items: AdminAgisoStockItem[];
}

export interface AdminRestockResultItem {
  sku_key: string;
  cpc_id?: number;
  goods_no?: string;
  current_qty: number | null;
  after_qty?: number;
  min_stock: number;
  target_stock: number;
  action: string;
  planned_push?: number;
  pushed_count: number;
  batch_id?: string;
  error?: string;
}

export interface AdminAgisoRestockResponse {
  trigger: string;
  dry_check: boolean;
  checked: number;
  restocked: number;
  total_pushed: number;
  errors: string[];
  items: AdminRestockResultItem[];
}

export interface AdminChannel16688StockItem {
  sku_key: SkuKey;
  sku_title: string;
  goods_no: string;
  enabled: boolean;
  min_stock: number;
  target_stock: number;
  max_push: number;
  current_qty: number | null;
  locked_qty: number | null;
  sold_qty: number | null;
  stock_found: boolean;
  needs_restock: boolean;
  planned_push: number;
  error: string | null;
  local_unused_16688: number;
  local_in_stock_16688: number;
  local_dispatched_unused_16688: number;
  upstream_available?: number | null;
}

export interface AdminChannel16688StockResponse {
  restock_enabled: boolean;
  restock_interval_seconds: number;
  items: AdminChannel16688StockItem[];
}

export interface AdminChannel16688RestockResponse {
  trigger: string;
  dry_check: boolean;
  checked: number;
  restocked: number;
  total_pushed: number;
  sync_sold?: Record<string, unknown>;
  stock_conflicts?: number;
  errors: string[];
  items: AdminRestockResultItem[];
}

export type ExclusiveFulfillmentProvider = "canboso" | "dot_email";
export type ExclusiveAdminTierStrategy =
  | "vip_first"
  | "standard_only"
  | "standard_then_vip"
  | "vip_pro_first";
export type ExclusiveTierOverride = "vip" | "standard" | "vip_pro";

export interface AdminExclusiveSettingsCapabilities {
  smtp_configured: boolean;
  imap_configured: boolean;
  webhook_configured: boolean;
  status_api_configured: boolean;
  dot_ready: boolean;
}

export interface AdminExclusiveSettingsResponse {
  exclusive_admin_invite_email: string;
  exclusive_admin_fulfillment_provider: ExclusiveFulfillmentProvider;
  exclusive_admin_tier_strategy?: ExclusiveAdminTierStrategy;
  exclusive_admin_standard_product_id?: string | null;
  exclusive_admin_standard_max_cost_usd?: number | null;
  exclusive_admin_vip_product_id?: string | null;
  exclusive_admin_vip_max_cost_usd?: number | null;
  exclusive_admin_vip_pro_product_id?: string | null;
  exclusive_admin_vip_pro_max_cost_usd?: number | null;
  dot_trigger_email: string;
  dot_reply_allowed_senders: string;
  dot_imap_enabled: boolean;
  dot_reply_timeout_minutes: number;
  overrides: string[];
  capabilities: AdminExclusiveSettingsCapabilities;
}

export interface AdminUpdateExclusiveSettingsRequest {
  exclusive_admin_invite_email?: string | null;
  exclusive_admin_fulfillment_provider?: ExclusiveFulfillmentProvider | null;
  exclusive_admin_tier_strategy?: ExclusiveAdminTierStrategy | null;
  exclusive_admin_standard_product_id?: string | null;
  exclusive_admin_standard_max_cost_usd?: number | null;
  exclusive_admin_vip_product_id?: string | null;
  exclusive_admin_vip_max_cost_usd?: number | null;
  exclusive_admin_vip_pro_product_id?: string | null;
  exclusive_admin_vip_pro_max_cost_usd?: number | null;
  dot_trigger_email?: string | null;
  dot_reply_allowed_senders?: string | null;
  dot_imap_enabled?: boolean | null;
  dot_reply_timeout_minutes?: number | null;
}

export type AdminBatchActionType = "retry" | "recheck" | "revoke" | "switch_to_canboso";

export interface AdminBatchActionRequest {
  codes: string[];
  action: AdminBatchActionType;
  tier_override?: ExclusiveTierOverride;
  reason?: string;
}

export interface AdminBatchActionResultItem {
  code: string;
  ok: boolean;
  status?: string;
  error_code?: string;
  message?: string;
  error?: string;
}

export interface AdminBatchActionResponse {
  ok: boolean;
  action: string;
  total: number;
  succeeded: number;
  failed: number;
  results: AdminBatchActionResultItem[];
}

export interface AdminUpstreamCandidateItem {
  product_id: string;
  name?: string;
  title?: string;
  price_usd?: number | null;
  available?: number | null;
  score?: number | null;
}

export interface AdminUpstreamCatalogHealthItem {
  sku_key: SkuKey | string;
  sku_title?: string;
  title?: string;
  configured_product_id?: string | null;
  canboso_product_id?: string | null;
  healthy?: boolean;
  status?: "ok" | "healthy" | "missing" | "out_of_stock" | "price_exceeded" | "error" | string;
  current_price_usd?: number | null;
  max_cost_usd?: number | null;
  available?: number | null;
  upstream_name?: string | null;
  error?: string | null;
  suggested_product_id?: string | null;
  candidates?: AdminUpstreamCandidateItem[];
}

export interface LdxpUltraListing {
  product_id: string;
  item_code: string;
  price_usd: number | null;
  available: number | null;
  status: "listed" | "out_of_stock" | "unavailable" | "missing" | "mismatch" | "incomplete";
}

export interface AdminUpstreamCatalogHealthResponse {
  ldxp_ultra_listing?: LdxpUltraListing;
  ok?: boolean;
  checked_at?: string | null;
  total?: number;
  healthy_count?: number;
  broken_count?: number;
  error?: string | null;
  items: AdminUpstreamCatalogHealthItem[];
  catalog_items?: AdminUpstreamCandidateItem[];
}

export interface AdminUpstreamRebindSkuRequest {
  sku_key: SkuKey | string;
  canboso_product_id?: string;
  product_id?: string;
  max_cost_usd?: number | null;
}

export interface AdminUpstreamRebindSkuResponse {
  ok: boolean;
  sku_key: string;
  canboso_product_id?: string;
  product_id?: string;
  message?: string;
  sku?: AdminSkuStatus;
}

export interface AdminDotSyncRepliesResponse {
  ok: boolean;
  checked: number;
  matched: number;
  test_matched?: number;
  updated_codes: string[];
  ignored: number;
  errors: string[];
}

export interface AdminDotTestEmailResponse {
  ok: boolean;
  recipient: string;
  message_id: string;
  mode: string;
}

export interface AdminDotDispatchRequest {
  force?: boolean;
}

export interface AdminDotUpdateRequest {
  status: string;
  upstream_order_code?: string;
  cost_usd?: number | null;
  pm_sent?: boolean;
  note?: string;
  buyer_hint?: string;
  error_code?: string | null;
  poll_now?: boolean;
}

/* =========================================================================
   Self-Hosted Agent Distribution & Partner API Types
   ========================================================================= */

export type AgentTier = "bronze" | "silver" | "gold" | "vip";
export type AgentStatus = "active" | "frozen";

export interface AgentAccount {
  agent_id: string;
  display_name?: string;
  name?: string;
  username: string;
  tier: AgentTier | string;
  status: AgentStatus;
  balance_fen: number;
  total_recharged_fen: number;
  total_spent_fen: number;
  total_refunded_fen?: number;
  discount_bps: number;
  contact?: string;
  note?: string;
  allow_self_refund_unused: boolean;
  require_api_signature: boolean;
  api_enabled?: boolean;
  api_key_masked?: string;
  api_key_prefix?: string;
  ip_whitelist?: string;
  rate_limit_rpm?: number;
  custom_aftersales_tip?: string;
  custom_aftersale_hint?: string;
  orders_count?: number;
  today_orders_count?: number;
  today_spent_fen?: number;
  last_active_at?: string | null;
  last_login_at?: string | null;
  created_at: string;
  updated_at?: string;
}

export interface AdminAgentsSummary {
  total_agents: number;
  active_agents: number;
  frozen_agents: number;
  total_balance_fen: number;
  today_orders_count: number;
  today_revenue_fen: number;
  today_profit_fen: number;
  fx_rate?: number;
  enabled_skus_count: number;
}

export interface AdminAgentsListResponse {
  summary: AdminAgentsSummary;
  items: AgentAccount[];
}

export interface AdminAgentCredentials {
  username: string;
  password?: string;
  api_key: string;
  api_secret: string;
  portal_url: string;
}

export interface AdminCreateAgentRequest {
  display_name: string;
  name?: string;
  username: string;
  password?: string;
  tier?: AgentTier | string;
  discount_bps?: number;
  contact?: string;
  note?: string;
  allow_self_refund_unused?: boolean;
  require_api_signature?: boolean;
  api_enabled?: boolean;
  ip_whitelist?: string;
  custom_aftersales_tip?: string;
  custom_aftersale_hint?: string;
}

export interface AdminCreateAgentResponse {
  agent: AgentAccount;
  credentials: AdminAgentCredentials;
}

export interface AdminUpdateAgentRequest {
  display_name?: string;
  name?: string;
  tier?: AgentTier | string;
  status?: AgentStatus;
  discount_bps?: number;
  contact?: string;
  note?: string;
  allow_self_refund_unused?: boolean;
  require_api_signature?: boolean;
  api_enabled?: boolean;
  ip_whitelist?: string;
  rate_limit_rpm?: number;
  custom_aftersales_tip?: string;
  custom_aftersale_hint?: string;
}

export interface AdminResetAgentCredentialsRequest {
  reset_password?: boolean;
  new_password?: string;
  reset_api_keys?: boolean;
}

export type AgentLedgerEntryType =
  | "recharge"
  | "order_debit"
  | "refund_unused"
  | "adjust_plus"
  | "adjust_minus";

export interface AdminWalletAdjustRequest {
  entry_type: "recharge" | "adjust_plus" | "adjust_minus";
  amount_yuan?: number;
  amount_fen?: number;
  ref_no: string;
  payment_method?: string;
  note?: string;
}

export interface AgentWalletLedgerItem {
  ledger_id: number;
  agent_id: string;
  agent_name?: string;
  agent_display_name?: string;
  agent_username?: string;
  entry_type: AgentLedgerEntryType | string;
  delta_fen: number;
  balance_before_fen: number;
  balance_after_fen: number;
  ref_no?: string | null;
  payment_method?: string | null;
  operator?: string | null;
  related_order_id?: string | null;
  related_order_no?: string | null;
  note?: string | null;
  created_at: string;
}

export interface AdminWalletAdjustResponse {
  agent: AgentAccount;
  ledger: AgentWalletLedgerItem;
}

export interface AdminAgentPricingItem {
  sku_key: SkuKey;
  sku_title?: string;
  title?: string;
  agent_enabled?: boolean;
  enabled?: boolean;
  default_price_fen?: number;
  price_fen?: number;
  suggested_retail_fen: number;
  max_qty_per_order: number;
  min_upstream_reserve?: number;
  upstream_reserve_min?: number;
  upstream_cost_usd?: number | null;
  current_price_usd?: number | null;
  max_cost_usd?: number | null;
  upstream_available?: number | null;
  cost_rmb_fen?: number | null;
  profit_fen?: number | null;
  profit_margin_pct?: number | null;
}

export interface AdminAgentPricingResponse {
  fx_rate: number;
  recharge_guide: string;
  items: AdminAgentPricingItem[];
}

export interface AdminUpdateAgentPricingRequest {
  fx_rate?: number;
  recharge_guide?: string;
  items?: Array<{
    sku_key: SkuKey;
    agent_enabled: boolean;
    enabled?: boolean;
    default_price_fen: number;
    price_fen?: number;
    suggested_retail_fen: number;
    max_qty_per_order: number;
    min_upstream_reserve: number;
    upstream_reserve_min?: number;
  }>;
}

export interface AdminAgentOverridePriceItem {
  sku_key: SkuKey;
  sku_title?: string;
  title?: string;
  global_enabled: boolean;
  default_price_fen: number;
  override_enabled: boolean | null;
  override_price_fen: number | null;
  effective_enabled: boolean;
  effective_price_fen: number;
  upstream_cost_usd?: number | null;
  cost_rmb_fen?: number | null;
}

export interface AdminAgentOverridePricesResponse {
  agent: AgentAccount;
  fx_rate?: number;
  items: AdminAgentOverridePriceItem[];
}

export interface AdminUpdateAgentOverridePricesRequest {
  discount_bps?: number;
  items: Array<{
    sku_key: SkuKey;
    override_price_fen: number | null;
    override_enabled: boolean | null;
  }>;
}

export interface AgentOrderCodeItem {
  code: string;
  status: CodeStatus;
  redeem_url?: string;
  buyer_email_masked?: string | null;
  updated_at?: string;
}

export interface AgentOrderItem {
  agent_order_id: string;
  order_no?: string;
  agent_id: string;
  agent_name?: string;
  agent_display_name?: string;
  agent_username?: string;
  sku_key: SkuKey;
  sku_title?: string;
  quantity?: number;
  qty?: number;
  unit_price_fen: number;
  total_fen: number;
  refunded_fen?: number;
  source: string;
  external_order_id?: string | null;
  out_trade_no?: string | null;
  status: string;
  remark?: string | null;
  note?: string | null;
  codes: string[];
  code_items?: AgentOrderCodeItem[];
  items?: AgentOrderCodeItem[];
  unused_count?: number;
  delivery_message?: string;
  created_at: string;
  updated_at?: string;
}

export interface AdminAgentOrdersResponse {
  total: number;
  items: AgentOrderItem[];
}

export interface AdminAgentLedgerResponse {
  total: number;
  items: AgentWalletLedgerItem[];
}

export interface AgentRefundUnusedResponse {
  agent_order_id: string;
  refunded_codes: string[];
  skipped_codes: string[];
  refunded_fen: number;
  balance_after_fen: number;
}

export interface AdminAgentApiLogItem {
  log_id: number;
  agent_id?: string | null;
  agent_name?: string | null;
  agent_display_name?: string | null;
  agent_username?: string | null;
  source?: string;
  endpoint: string;
  method?: string;
  external_order_id?: string | null;
  out_trade_no?: string | null;
  sku_key?: string | null;
  quantity?: number | null;
  qty?: number | null;
  http_status?: number;
  status_code?: number;
  ok: boolean;
  error_code?: string | null;
  error_message?: string | null;
  client_ip?: string | null;
  duration_ms?: number | null;
  created_at: string;
}

export interface AdminAgentApiLogsResponse {
  items: AdminAgentApiLogItem[];
}

/* Agent Portal Types */

export interface AgentLoginRequest {
  username: string;
  password: string;
}

export interface AgentLoginResponse {
  token: string;
  expires_at: string;
  agent: AgentAccount;
}

export interface AgentMeResponse {
  agent: AgentAccount;
  recharge_guide: string;
  today_orders_count: number;
  today_spent_fen: number;
  api_base_url: string;
}

export interface AgentUpdateSettingsRequest {
  current_password?: string;
  new_password?: string;
  require_api_signature?: boolean;
  ip_whitelist?: string;
  custom_aftersales_tip?: string;
  custom_aftersale_hint?: string;
  contact?: string;
}

export interface AgentUpdateSettingsResponse {
  agent: AgentAccount;
  token?: string;
}

export interface AgentRotateKeysResponse {
  agent: AgentAccount;
  api_key: string;
  api_secret: string;
}

export interface AgentCatalogItem {
  sku_key: SkuKey;
  sku_title?: string;
  title?: string;
  product_type?: ProductType;
  fulfillment_flow?: FulfillmentFlow;
  delivery_format?: DeliveryFormat;
  price_fen: number;
  suggested_retail_fen: number;
  max_qty_per_order: number;
  stock_state: "in_stock" | "low_stock" | "out_of_stock" | string;
  stock_label?: string;
  can_order?: boolean;
  delivery_summary?: string;
}

export interface AgentCatalogResponse {
  items: AgentCatalogItem[];
}

export interface AgentCreateOrderRequest {
  sku_key: SkuKey;
  quantity?: number;
  qty: number;
  external_order_id?: string;
  out_trade_no?: string;
  remark?: string;
  note?: string;
}

export interface AgentCreateOrderResponse {
  order: AgentOrderItem;
  delivery_message: string;
  export_lines_with_url: string;
  export_lines_code_only: string;
  export_lines_ldxp: string;
  balance_after_fen: number;
  idempotent_replay: boolean;
}

export interface AgentSandboxRequest {
  mode: "agiso_custom" | "partner_api" | "ldxp";
  sku_key: SkuKey;
  quantity?: number;
  qty: number;
  external_order_id?: string;
  out_trade_no?: string;
}

export interface AgentSandboxResponse {
  request_url: string;
  request_headers: Record<string, string>;
  request_body: Record<string, unknown>;
  simulated_response: Record<string, unknown>;
}
