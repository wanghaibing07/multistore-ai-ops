import type {
  AdminAgisoEventsResponse,
  AdminAgisoPushCardsRequest,
  AdminAgisoPushCardsResponse,
  AdminAgisoRemoteSkusResponse,
  AdminAgisoRestockResponse,
  AdminAgisoRetryOrderResponse,
  AdminAgisoSkuMapping,
  AdminAgisoSkuMappingsResponse,
  AdminAgisoStatus,
  AdminAgisoStockResponse,
  AdminAgisoSyncOrdersRequest,
  AdminAgisoSyncOrdersResponse,
  AdminAgentApiLogsResponse,
  AdminAgentLedgerResponse,
  AdminAgentOrdersResponse,
  AdminAgentOverridePriceItem,
  AdminAgentOverridePricesResponse,
  AdminAgentPricingResponse,
  AdminAgentsListResponse,
  AdminAgentsSummary,
  AdminBatchActionRequest,
  AdminBatchActionResponse,
  AdminBatchCodeRequest,
  AdminBatchCodeResponse,
  AdminBatchesResponse,
  AdminChannel16688RestockResponse,
  AdminChannel16688StockResponse,
  AdminCodeDetail,
  AdminCodeListResponse,
  AdminCreateAgisoSkuMappingRequest,
  AdminCreateAgentRequest,
  AdminCreateAgentResponse,
  AdminDotDispatchRequest,
  AdminDotSyncRepliesResponse,
  AdminDotTestEmailResponse,
  AdminDotUpdateRequest,
  AdminExclusiveSettingsResponse,
  AdminIssueCodeRequest,
  AdminIssueCodeResponse,
  AdminManualDeliveryRequest,
  AdminOverviewResponse,
  AdminQuickFilter,
  AdminResetAgentCredentialsRequest,
  AdminSkuStatus,
  AdminTestEmailResponse,
  AdminUpdateAgentOverridePricesRequest,
  AdminUpdateAgentPricingRequest,
  AdminUpdateAgentRequest,
  AdminUpdateExclusiveSettingsRequest,
  AdminUpdateSkuRequest,
  AdminUpstreamCatalogHealthResponse,
  AdminUpstreamRebindSkuRequest,
  AdminUpstreamRebindSkuResponse,
  AdminUpstreamRefundRequest,
  AdminWalletAdjustRequest,
  AdminWalletAdjustResponse,
  AgentAccount,
  AgentRefundUnusedResponse,
  ApiErrorEnvelope,
  ExclusiveFulfillmentProvider,
  ExclusiveTierOverride,
  SkuKey,
} from "../types/api";
import { ApiError, requestJson } from "./publicClient";

export { ApiError };

function authHeaders(token: string, withJson = false): HeadersInit {
  const headers: Record<string, string> = {
    Authorization: `Bearer ${token}`,
  };
  if (withJson) {
    headers["Content-Type"] = "application/json";
  }
  return headers;
}

export async function getAdminOverview(token: string): Promise<AdminOverviewResponse> {
  return requestJson<AdminOverviewResponse>("/api/v1/admin/overview", {
    headers: authHeaders(token),
  });
}

export async function refreshAdminUpstream(token: string): Promise<AdminOverviewResponse> {
  return requestJson<AdminOverviewResponse>("/api/v1/admin/upstream/refresh", {
    method: "POST",
    headers: authHeaders(token),
  });
}

export async function issueAdminCode(
  token: string,
  payload: AdminIssueCodeRequest
): Promise<AdminIssueCodeResponse> {
  return requestJson<AdminIssueCodeResponse>("/api/v1/admin/codes/issue", {
    method: "POST",
    headers: authHeaders(token, true),
    body: JSON.stringify(payload),
  });
}

export async function batchAdminCodes(
  token: string,
  payload: AdminBatchCodeRequest
): Promise<AdminBatchCodeResponse> {
  return requestJson<AdminBatchCodeResponse>("/api/v1/admin/codes/batch", {
    method: "POST",
    headers: authHeaders(token, true),
    body: JSON.stringify(payload),
  });
}

export interface ListCodesParams {
  status?: string;
  channel?: string;
  sku_key?: string;
  batch_id?: string;
  q?: string;
  error_code?: string;
  quick_filter?: AdminQuickFilter | string;
  start_date?: string;
  end_date?: string;
  page?: number;
  page_size?: number;
}

export async function listAdminCodes(
  token: string,
  params: ListCodesParams
): Promise<AdminCodeListResponse> {
  const search = new URLSearchParams();
  if (params.status) search.set("status", params.status);
  if (params.channel) search.set("channel", params.channel);
  if (params.sku_key) search.set("sku_key", params.sku_key);
  if (params.batch_id) search.set("batch_id", params.batch_id);
  if (params.q) search.set("q", params.q);
  if (params.error_code) search.set("error_code", params.error_code);
  if (params.quick_filter) search.set("quick_filter", params.quick_filter);
  if (params.start_date) search.set("start_date", params.start_date);
  if (params.end_date) search.set("end_date", params.end_date);
  if (params.page) search.set("page", String(params.page));
  if (params.page_size) search.set("page_size", String(params.page_size));

  return requestJson<AdminCodeListResponse>(`/api/v1/admin/codes?${search.toString()}`, {
    headers: authHeaders(token),
  });
}

export async function listAdminBatches(
  token: string,
  params: { limit?: number; channel?: string; sku_key?: string } = {}
): Promise<AdminBatchesResponse> {
  const search = new URLSearchParams();
  if (params.limit) search.set("limit", String(params.limit));
  if (params.channel) search.set("channel", params.channel);
  if (params.sku_key) search.set("sku_key", params.sku_key);
  const qs = search.toString();
  return requestJson<AdminBatchesResponse>(`/api/v1/admin/batches${qs ? `?${qs}` : ""}`, {
    headers: authHeaders(token),
  });
}

export async function getAdminCodeDetail(token: string, code: string): Promise<AdminCodeDetail> {
  return requestJson<AdminCodeDetail>(`/api/v1/admin/codes/${encodeURIComponent(code)}`, {
    headers: authHeaders(token),
  });
}

export async function fetchAdminWarrantyScreenshot(
  token: string,
  code: string
): Promise<{ url: string; revoke: () => void }> {
  const response = await fetch(
    `/api/v1/admin/codes/${encodeURIComponent(code)}/warranty-screenshot`,
    { headers: authHeaders(token) }
  );
  if (!response.ok) {
    const contentType = response.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
      const raw = (await response.json().catch(() => null)) as
        | (Partial<ApiErrorEnvelope> & { detail?: Partial<ApiErrorEnvelope> | string })
        | null;
      const detailObj = raw?.detail && typeof raw.detail === "object" ? raw.detail : undefined;
      const errorCode = raw?.error_code || detailObj?.error_code || `HTTP_${response.status}`;
      const message =
        raw?.message ||
        detailObj?.message ||
        (typeof raw?.detail === "string" ? raw.detail : undefined) ||
        "无法加载保修截图";
      throw new ApiError(response.status, errorCode, message);
    }
    throw new ApiError(
      response.status,
      response.status === 401 ? "UNAUTHORIZED" : `HTTP_${response.status}`,
      response.status === 401 ? "登录凭据已失效，请重新登录" : "无法加载保修截图"
    );
  }
  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  return {
    url: objectUrl,
    revoke: () => URL.revokeObjectURL(objectUrl),
  };
}

export async function pollAdminCode(token: string, code: string): Promise<AdminCodeDetail> {
  return requestJson<AdminCodeDetail>(`/api/v1/admin/codes/${encodeURIComponent(code)}/poll`, {
    method: "POST",
    headers: authHeaders(token),
  });
}

export async function manualDeliverAdminCode(
  token: string,
  code: string,
  payload: AdminManualDeliveryRequest
): Promise<AdminCodeDetail> {
  return requestJson<AdminCodeDetail>(
    `/api/v1/admin/codes/${encodeURIComponent(code)}/manual-delivery`,
    {
      method: "POST",
      headers: authHeaders(token, true),
      body: JSON.stringify(payload),
    }
  );
}

export async function revokeAdminCode(
  token: string,
  code: string,
  reason: string,
  force = false
): Promise<AdminCodeDetail> {
  return requestJson<AdminCodeDetail>(`/api/v1/admin/codes/${encodeURIComponent(code)}/revoke`, {
    method: "POST",
    headers: authHeaders(token, true),
    body: JSON.stringify({ reason, force }),
  });
}

export async function resetAdminCodeToUnused(
  token: string,
  code: string,
  note = ""
): Promise<AdminCodeDetail> {
  return requestJson<AdminCodeDetail>(
    `/api/v1/admin/codes/${encodeURIComponent(code)}/reset-unused`,
    {
      method: "POST",
      headers: authHeaders(token, true),
      body: JSON.stringify({ note }),
    }
  );
}

export async function retryAdminCode(
  token: string,
  code: string,
  payload: {
    override_price_limit?: boolean;
    note?: string;
    merchant_verified_order_no?: string;
    merchant_verified_recipient_email?: string;
    force_new_order?: boolean;
    new_buyer_email?: string;
    force_provider?: ExclusiveFulfillmentProvider;
    tier_override?: ExclusiveTierOverride;
  }
): Promise<AdminCodeDetail> {
  return requestJson<AdminCodeDetail>(`/api/v1/admin/codes/${encodeURIComponent(code)}/retry`, {
    method: "POST",
    headers: authHeaders(token, true),
    body: JSON.stringify(payload),
  });
}

export async function batchActionAdminCodes(
  token: string,
  payload: AdminBatchActionRequest
): Promise<AdminBatchActionResponse> {
  return requestJson<AdminBatchActionResponse>("/api/v1/admin/codes/batch-action", {
    method: "POST",
    headers: authHeaders(token, true),
    body: JSON.stringify(payload),
  });
}

export async function getAdminUpstreamCatalogHealth(
  token: string,
  refresh = false
): Promise<AdminUpstreamCatalogHealthResponse> {
  const qs = refresh ? "?refresh=true" : "";
  return requestJson<AdminUpstreamCatalogHealthResponse>(
    `/api/v1/admin/upstream/catalog-health${qs}`,
    { headers: authHeaders(token) }
  );
}

export async function rebindAdminUpstreamSku(
  token: string,
  payload: AdminUpstreamRebindSkuRequest
): Promise<AdminUpstreamRebindSkuResponse> {
  const productId = payload.canboso_product_id || payload.product_id || "";
  return requestJson<AdminUpstreamRebindSkuResponse>("/api/v1/admin/upstream/rebind-sku", {
    method: "POST",
    headers: authHeaders(token, true),
    body: JSON.stringify({
      sku_key: payload.sku_key,
      canboso_product_id: productId,
      product_id: productId,
      ...(payload.max_cost_usd !== undefined ? { max_cost_usd: payload.max_cost_usd } : {}),
    }),
  });
}

export async function recordAdminUpstreamRefund(
  token: string,
  code: string,
  payload: AdminUpstreamRefundRequest
): Promise<AdminCodeDetail> {
  return requestJson<AdminCodeDetail>(`/api/v1/admin/codes/${encodeURIComponent(code)}/upstream-refund`, {
    method: "POST",
    headers: authHeaders(token, true),
    body: JSON.stringify(payload),
  });
}

export async function ackAdminWarranty(
  token: string,
  code: string,
  note: string
): Promise<AdminCodeDetail> {
  return requestJson<AdminCodeDetail>(
    `/api/v1/admin/codes/${encodeURIComponent(code)}/warranty-ack`,
    {
      method: "POST",
      headers: authHeaders(token, true),
      body: JSON.stringify({ note }),
    }
  );
}

export async function markAdminExclusiveActivated(
  token: string,
  code: string,
  activated: boolean,
  note = ""
): Promise<AdminCodeDetail> {
  return requestJson<AdminCodeDetail>(
    `/api/v1/admin/codes/${encodeURIComponent(code)}/exclusive-activated`,
    {
      method: "POST",
      headers: authHeaders(token, true),
      body: JSON.stringify({ activated, note }),
    }
  );
}

export async function forwardAdminWarranty(
  token: string,
  code: string
): Promise<AdminCodeDetail> {
  return requestJson<AdminCodeDetail>(
    `/api/v1/admin/codes/${encodeURIComponent(code)}/warranty-forward`,
    {
      method: "POST",
      headers: authHeaders(token),
    }
  );
}

export async function updateAdminSku(
  token: string,
  skuKey: SkuKey,
  payload: AdminUpdateSkuRequest
): Promise<AdminSkuStatus> {
  return requestJson<AdminSkuStatus>(
    `/api/v1/admin/settings/skus/${encodeURIComponent(skuKey)}`,
    {
      method: "PATCH",
      headers: authHeaders(token, true),
      body: JSON.stringify(payload),
    }
  );
}

export async function sendAdminTestEmail(token: string): Promise<AdminTestEmailResponse> {
  return requestJson<AdminTestEmailResponse>("/api/v1/admin/notifications/test-email", {
    method: "POST",
    headers: authHeaders(token),
  });
}

export interface ExportReconciliationParams {
  start_date?: string;
  end_date?: string;
  channel?: string;
  exclude_inactive?: boolean;
}

export async function exportAdminReconciliationCsv(
  token: string,
  params: ExportReconciliationParams = {}
): Promise<string> {
  const search = new URLSearchParams();
  search.set("format", "csv");
  if (params.start_date) search.set("start_date", params.start_date);
  if (params.end_date) search.set("end_date", params.end_date);
  if (params.channel) search.set("channel", params.channel);
  if (params.exclude_inactive) search.set("exclude_inactive", "true");

  let response: Response;
  try {
    response = await fetch(`/api/v1/admin/reconciliation-export?${search.toString()}`, {
      headers: authHeaders(token),
    });
  } catch {
    throw new ApiError(0, "NETWORK_ERROR", "无法连接服务器，导出对账 CSV 失败");
  }

  if (!response.ok) {
    const contentType = response.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
      const raw = (await response.json().catch(() => null)) as
        | (Partial<ApiErrorEnvelope> & { detail?: Partial<ApiErrorEnvelope> | string })
        | null;
      const detailObj = raw?.detail && typeof raw.detail === "object" ? raw.detail : undefined;
      throw new ApiError(
        response.status,
        raw?.error_code || detailObj?.error_code || `HTTP_${response.status}`,
        raw?.message ||
          detailObj?.message ||
          (typeof raw?.detail === "string" ? raw.detail : undefined) ||
          `导出对账 CSV 失败（HTTP ${response.status}）`
      );
    }
    throw new ApiError(
      response.status,
      response.status === 401 ? "UNAUTHORIZED" : `HTTP_${response.status}`,
      response.status === 401 ? "登录凭据已失效，请重新登录" : `导出对账 CSV 失败（HTTP ${response.status}）`
    );
  }

  const disposition = response.headers.get("content-disposition") || "";
  const match = /filename="?([^";]+)"?/i.exec(disposition);
  const filename = match?.[1] || `plan2-reconciliation-${new Date().toISOString().slice(0, 10)}.csv`;
  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  try {
    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
  } finally {
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
  }
  return filename;
}

export async function getAdminAgisoStatus(token: string): Promise<AdminAgisoStatus> {
  return requestJson<AdminAgisoStatus>("/api/v1/admin/agiso/status", {
    headers: authHeaders(token),
  });
}

export async function listAdminAgisoSkuMappings(
  token: string
): Promise<AdminAgisoSkuMappingsResponse> {
  return requestJson<AdminAgisoSkuMappingsResponse>("/api/v1/admin/agiso/sku-mappings", {
    headers: authHeaders(token),
  });
}

export async function createAdminAgisoSkuMapping(
  token: string,
  payload: AdminCreateAgisoSkuMappingRequest
): Promise<AdminAgisoSkuMapping> {
  return requestJson<AdminAgisoSkuMapping>("/api/v1/admin/agiso/sku-mappings", {
    method: "POST",
    headers: authHeaders(token, true),
    body: JSON.stringify(payload),
  });
}

export async function deleteAdminAgisoSkuMapping(
  token: string,
  mappingId: number
): Promise<{ ok: boolean; mapping_id: number }> {
  return requestJson<{ ok: boolean; mapping_id: number }>(
    `/api/v1/admin/agiso/sku-mappings/${encodeURIComponent(String(mappingId))}`,
    {
      method: "DELETE",
      headers: authHeaders(token),
    }
  );
}

export interface ListAgisoEventsParams {
  tid?: string;
  aopic?: number;
  status?: string;
  page?: number;
  page_size?: number;
}

export async function listAdminAgisoEvents(
  token: string,
  params: ListAgisoEventsParams = {}
): Promise<AdminAgisoEventsResponse> {
  const search = new URLSearchParams();
  if (params.tid) search.set("tid", params.tid);
  if (params.aopic !== undefined && Number.isFinite(params.aopic)) {
    search.set("aopic", String(params.aopic));
  }
  if (params.status) search.set("status", params.status);
  if (params.page) search.set("page", String(params.page));
  if (params.page_size) search.set("page_size", String(params.page_size));
  return requestJson<AdminAgisoEventsResponse>(`/api/v1/admin/agiso/events?${search.toString()}`, {
    headers: authHeaders(token),
  });
}

export async function retryAdminAgisoOrder(
  token: string,
  tid: string,
  fetchFromAgiso = true
): Promise<AdminAgisoRetryOrderResponse> {
  return requestJson<AdminAgisoRetryOrderResponse>(
    `/api/v1/admin/agiso/orders/${encodeURIComponent(tid.trim())}/retry`,
    {
      method: "POST",
      headers: authHeaders(token, true),
      body: JSON.stringify({ fetch_from_agiso: fetchFromAgiso }),
    }
  );
}

export async function syncAdminAgisoOrders(
  token: string,
  payload: AdminAgisoSyncOrdersRequest = {}
): Promise<AdminAgisoSyncOrdersResponse> {
  return requestJson<AdminAgisoSyncOrdersResponse>("/api/v1/admin/agiso/sync-orders", {
    method: "POST",
    headers: authHeaders(token, true),
    body: JSON.stringify(payload),
  });
}

export async function getAdminAgisoRemoteSkus(
  token: string,
  numIids: string
): Promise<AdminAgisoRemoteSkusResponse> {
  const search = new URLSearchParams({ num_iids: numIids.trim() });
  return requestJson<AdminAgisoRemoteSkusResponse>(
    `/api/v1/admin/agiso/remote-skus?${search.toString()}`,
    { headers: authHeaders(token) }
  );
}

export async function pushAdminAgisoCards(
  token: string,
  payload: AdminAgisoPushCardsRequest
): Promise<AdminAgisoPushCardsResponse> {
  return requestJson<AdminAgisoPushCardsResponse>("/api/v1/admin/agiso/push-cards", {
    method: "POST",
    headers: authHeaders(token, true),
    body: JSON.stringify(payload),
  });
}

export async function getAdminAgisoStock(
  token: string,
  skuKeys?: string[]
): Promise<AdminAgisoStockResponse> {
  const search = new URLSearchParams();
  if (skuKeys && skuKeys.length > 0) search.set("sku_keys", skuKeys.join(","));
  const qs = search.toString();
  return requestJson<AdminAgisoStockResponse>(`/api/v1/admin/agiso/stock${qs ? `?${qs}` : ""}`, {
    headers: authHeaders(token),
  });
}

export async function restockAdminAgisoCards(
  token: string,
  payload: { dry_check?: boolean; sku_keys?: string[] } = {}
): Promise<AdminAgisoRestockResponse> {
  return requestJson<AdminAgisoRestockResponse>("/api/v1/admin/agiso/restock", {
    method: "POST",
    headers: authHeaders(token, true),
    body: JSON.stringify(payload),
  });
}

export async function getAdminChannel16688Stock(
  token: string,
  skuKeys?: string[]
): Promise<AdminChannel16688StockResponse> {
  const search = new URLSearchParams();
  if (skuKeys && skuKeys.length > 0) search.set("sku_keys", skuKeys.join(","));
  const qs = search.toString();
  return requestJson<AdminChannel16688StockResponse>(
    `/api/v1/admin/channel16688/stock${qs ? `?${qs}` : ""}`,
    { headers: authHeaders(token) }
  );
}

export async function restockAdminChannel16688Cards(
  token: string,
  payload: { dry_check?: boolean; sku_keys?: string[]; sync_sold?: boolean } = {}
): Promise<AdminChannel16688RestockResponse> {
  return requestJson<AdminChannel16688RestockResponse>("/api/v1/admin/channel16688/restock", {
    method: "POST",
    headers: authHeaders(token, true),
    body: JSON.stringify(payload),
  });
}

export async function getAdminExclusiveSettings(
  token: string
): Promise<AdminExclusiveSettingsResponse> {
  try {
    return await requestJson<AdminExclusiveSettingsResponse>("/api/v1/admin/settings/exclusive", {
      headers: authHeaders(token),
    });
  } catch (caught) {
    if (caught instanceof ApiError && (caught.status === 404 || caught.status === 405)) {
      return requestJson<AdminExclusiveSettingsResponse>("/api/v1/admin/settings", {
        headers: authHeaders(token),
      });
    }
    throw caught;
  }
}

export async function updateAdminExclusiveSettings(
  token: string,
  payload: AdminUpdateExclusiveSettingsRequest
): Promise<AdminExclusiveSettingsResponse> {
  try {
    return await requestJson<AdminExclusiveSettingsResponse>("/api/v1/admin/settings/exclusive", {
      method: "PATCH",
      headers: authHeaders(token, true),
      body: JSON.stringify(payload),
    });
  } catch (caught) {
    if (caught instanceof ApiError && (caught.status === 404 || caught.status === 405)) {
      return requestJson<AdminExclusiveSettingsResponse>("/api/v1/admin/settings", {
        method: "PATCH",
        headers: authHeaders(token, true),
        body: JSON.stringify(payload),
      });
    }
    throw caught;
  }
}

export async function syncAdminDotReplies(
  token: string
): Promise<AdminDotSyncRepliesResponse> {
  return requestJson<AdminDotSyncRepliesResponse>("/api/v1/admin/dot/sync-replies", {
    method: "POST",
    headers: authHeaders(token),
  });
}

export async function sendAdminDotTestEmail(
  token: string
): Promise<AdminDotTestEmailResponse> {
  return requestJson<AdminDotTestEmailResponse>("/api/v1/admin/dot/test-email", {
    method: "POST",
    headers: authHeaders(token),
  });
}

export async function dispatchAdminDotEmail(
  token: string,
  code: string,
  payload: AdminDotDispatchRequest = {}
): Promise<AdminCodeDetail> {
  return requestJson<AdminCodeDetail>(
    `/api/v1/admin/codes/${encodeURIComponent(code)}/dot-dispatch`,
    {
      method: "POST",
      headers: authHeaders(token, true),
      body: JSON.stringify(payload),
    }
  );
}

export async function updateAdminDotStatus(
  token: string,
  code: string,
  payload: AdminDotUpdateRequest
): Promise<AdminCodeDetail> {
  return requestJson<AdminCodeDetail>(
    `/api/v1/admin/codes/${encodeURIComponent(code)}/dot-update`,
    {
      method: "POST",
      headers: authHeaders(token, true),
      body: JSON.stringify(payload),
    }
  );
}

/* =========================================================================
   Admin Agent Distribution APIs
   ========================================================================= */

export interface AdminAgentsSummaryCompat extends AdminAgentsSummary {
  inverted_enabled_count?: number;
  recharge_guide_configured?: boolean;
}

export interface AdminAgentsListResponseCompat extends Omit<AdminAgentsListResponse, "summary"> {
  summary: AdminAgentsSummaryCompat;
}

export interface AdminAgentOverridePriceItemCompat extends AdminAgentOverridePriceItem {
  est_cost_fen?: number | null;
  est_profit_fen?: number | null;
  is_inverted?: boolean;
}

export interface AdminAgentOverridePricesResponseCompat
  extends Omit<AdminAgentOverridePricesResponse, "items"> {
  items: AdminAgentOverridePriceItemCompat[];
}

export async function listAdminAgents(
  token: string,
  params: { status?: string; q?: string } = {}
): Promise<AdminAgentsListResponseCompat> {
  const search = new URLSearchParams();
  if (params.status) search.set("status", params.status);
  if (params.q) search.set("q", params.q);
  const qs = search.toString();
  return requestJson<AdminAgentsListResponseCompat>(`/api/v1/admin/agents${qs ? `?${qs}` : ""}`, {
    headers: authHeaders(token),
  });
}

export async function createAdminAgent(
  token: string,
  payload: AdminCreateAgentRequest
): Promise<AdminCreateAgentResponse> {
  return requestJson<AdminCreateAgentResponse>("/api/v1/admin/agents", {
    method: "POST",
    headers: authHeaders(token, true),
    body: JSON.stringify(payload),
  });
}

export async function updateAdminAgent(
  token: string,
  agentId: string,
  payload: AdminUpdateAgentRequest
): Promise<{ agent: AgentAccount }> {
  return requestJson<{ agent: AgentAccount }>(
    `/api/v1/admin/agents/${encodeURIComponent(agentId)}`,
    {
      method: "PATCH",
      headers: authHeaders(token, true),
      body: JSON.stringify(payload),
    }
  );
}

export async function resetAdminAgentCredentials(
  token: string,
  agentId: string,
  payload: AdminResetAgentCredentialsRequest = {}
): Promise<AdminCreateAgentResponse> {
  return requestJson<AdminCreateAgentResponse>(
    `/api/v1/admin/agents/${encodeURIComponent(agentId)}/reset-credentials`,
    {
      method: "POST",
      headers: authHeaders(token, true),
      body: JSON.stringify(payload),
    }
  );
}

export async function adjustAdminAgentWallet(
  token: string,
  agentId: string,
  payload: AdminWalletAdjustRequest
): Promise<AdminWalletAdjustResponse> {
  return requestJson<AdminWalletAdjustResponse>(
    `/api/v1/admin/agents/${encodeURIComponent(agentId)}/wallet-adjust`,
    {
      method: "POST",
      headers: authHeaders(token, true),
      body: JSON.stringify(payload),
    }
  );
}

export async function getAdminAgentPricing(token: string): Promise<AdminAgentPricingResponse> {
  return requestJson<AdminAgentPricingResponse>("/api/v1/admin/agents/pricing", {
    headers: authHeaders(token),
  });
}

export async function updateAdminAgentPricing(
  token: string,
  payload: AdminUpdateAgentPricingRequest
): Promise<AdminAgentPricingResponse> {
  return requestJson<AdminAgentPricingResponse>("/api/v1/admin/agents/pricing", {
    method: "PUT",
    headers: authHeaders(token, true),
    body: JSON.stringify(payload),
  });
}

export async function getAdminAgentOverridePrices(
  token: string,
  agentId: string
): Promise<AdminAgentOverridePricesResponseCompat> {
  return requestJson<AdminAgentOverridePricesResponseCompat>(
    `/api/v1/admin/agents/${encodeURIComponent(agentId)}/prices`,
    { headers: authHeaders(token) }
  );
}

export async function updateAdminAgentOverridePrices(
  token: string,
  agentId: string,
  payload: AdminUpdateAgentOverridePricesRequest
): Promise<AdminAgentOverridePricesResponseCompat> {
  return requestJson<AdminAgentOverridePricesResponseCompat>(
    `/api/v1/admin/agents/${encodeURIComponent(agentId)}/prices`,
    {
      method: "PUT",
      headers: authHeaders(token, true),
      body: JSON.stringify(payload),
    }
  );
}

export async function listAdminAgentLedger(
  token: string,
  params: {
    agent_id?: string;
    entry_type?: string;
    q?: string;
    limit?: number;
    offset?: number;
  } = {}
): Promise<AdminAgentLedgerResponse> {
  const search = new URLSearchParams();
  if (params.agent_id) search.set("agent_id", params.agent_id);
  if (params.entry_type) search.set("entry_type", params.entry_type);
  if (params.q) search.set("q", params.q);
  if (params.limit !== undefined) search.set("limit", String(params.limit));
  if (params.offset !== undefined) search.set("offset", String(params.offset));
  const qs = search.toString();
  return requestJson<AdminAgentLedgerResponse>(`/api/v1/admin/agents/ledger${qs ? `?${qs}` : ""}`, {
    headers: authHeaders(token),
  });
}

export async function listAdminAgentOrders(
  token: string,
  params: {
    agent_id?: string;
    sku_key?: string;
    source?: string;
    status?: string;
    q?: string;
    limit?: number;
    offset?: number;
  } = {}
): Promise<AdminAgentOrdersResponse> {
  const search = new URLSearchParams();
  if (params.agent_id) search.set("agent_id", params.agent_id);
  if (params.sku_key) search.set("sku_key", params.sku_key);
  if (params.source) search.set("source", params.source);
  if (params.status) search.set("status", params.status);
  if (params.q) search.set("q", params.q);
  if (params.limit !== undefined) search.set("limit", String(params.limit));
  if (params.offset !== undefined) search.set("offset", String(params.offset));
  const qs = search.toString();
  return requestJson<AdminAgentOrdersResponse>(`/api/v1/admin/agents/orders${qs ? `?${qs}` : ""}`, {
    headers: authHeaders(token),
  });
}

export async function refundAdminAgentOrderUnused(
  token: string,
  agentOrderId: string,
  note = ""
): Promise<AgentRefundUnusedResponse> {
  return requestJson<AgentRefundUnusedResponse>(
    `/api/v1/admin/agents/orders/${encodeURIComponent(agentOrderId)}/refund-unused`,
    {
      method: "POST",
      headers: authHeaders(token, true),
      body: JSON.stringify({ note }),
    }
  );
}

export async function listAdminAgentApiLogs(
  token: string,
  params: {
    agent_id?: string;
    ok?: boolean;
    q?: string;
    limit?: number;
  } = {}
): Promise<AdminAgentApiLogsResponse> {
  const search = new URLSearchParams();
  if (params.agent_id) search.set("agent_id", params.agent_id);
  if (params.ok !== undefined) search.set("ok", params.ok ? "true" : "false");
  if (params.q) search.set("q", params.q);
  if (params.limit !== undefined) search.set("limit", String(params.limit));
  const qs = search.toString();
  return requestJson<AdminAgentApiLogsResponse>(
    `/api/v1/admin/agents/api-logs${qs ? `?${qs}` : ""}`,
    { headers: authHeaders(token) }
  );
}
