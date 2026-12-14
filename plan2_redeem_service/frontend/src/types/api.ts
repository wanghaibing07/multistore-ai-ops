export type SkuKey =
  | "ultra_shared_slot"
  | "ultra_shared_slot_random"
  | "ultra_exclusive_slot"
  | "ultra_exclusive_admin"
  | "gpt_plus_apple"
  | "gpt_plus_ggpay"
  | "gpt_pro_100"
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
  | "elevenlabs_1m";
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
export type Channel = "taobao" | "16688" | "ldxp";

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
  unused_codes_taobao: number;
  unused_codes_16688: number;
  unused_codes_ldxp?: number;
  in_stock_codes_taobao?: number;
  dispatched_unused_codes_taobao?: number;
  in_stock_codes_16688?: number;
  dispatched_unused_codes_16688?: number;
  in_stock_codes_ldxp?: number;
  dispatched_unused_codes_ldxp?: number;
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

export interface AdminOverviewResponse {
  public_base_url: string;
  canboso: AdminCanbosoStatus;
  skus: AdminSkuStatus[];
  counts: AdminOverviewCounts;
  telegram_warranty?: AdminTelegramWarrantyStatus;
  low_balance_recovery?: AdminLowBalanceRecoveryStatus;
}

export interface AdminCodeSummary {
  code: string;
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
  last_error_code: string | null;
  last_error_message: string | null;
  is_overdue_24h: boolean;
  elapsed_minutes: number | null;
  can_poll_upstream?: boolean;
  can_reorder?: boolean;
  can_reset_unused?: boolean;
  submitted_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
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
}

export interface AdminBatchCodeResponse {
  batch_id: string;
  sku_key: SkuKey;
  channel: Channel;
  count: number;
  codes: string[];
  export_lines_code_only: string;
  export_lines_with_url: string;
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
  dot_trigger_email?: string | null;
  dot_reply_allowed_senders?: string | null;
  dot_imap_enabled?: boolean | null;
  dot_reply_timeout_minutes?: number | null;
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
