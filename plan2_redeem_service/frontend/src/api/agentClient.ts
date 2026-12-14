import type {
  AdminAgentLedgerResponse,
  AdminAgentOrdersResponse,
  AgentCatalogResponse,
  AgentCreateOrderRequest,
  AgentCreateOrderResponse,
  AgentLoginRequest,
  AgentLoginResponse,
  AgentMeResponse,
  AgentRefundUnusedResponse,
  AgentRotateKeysResponse,
  AgentSandboxRequest,
  AgentSandboxResponse,
  AgentUpdateSettingsRequest,
  AgentUpdateSettingsResponse,
} from "../types/api";
import { ApiError, requestJson } from "./publicClient";

export { ApiError };

export const AGENT_TOKEN_STORAGE_KEY = "plan2_agent_token";

export function readAgentToken(): string | null {
  try {
    return sessionStorage.getItem(AGENT_TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function writeAgentToken(token: string): void {
  try {
    sessionStorage.setItem(AGENT_TOKEN_STORAGE_KEY, token);
  } catch {
    // ignore storage errors
  }
}

export function clearAgentToken(): void {
  try {
    sessionStorage.removeItem(AGENT_TOKEN_STORAGE_KEY);
  } catch {
    // ignore storage errors
  }
}

function agentAuthHeaders(token: string, withJson = false): HeadersInit {
  const headers: Record<string, string> = {
    Authorization: `Bearer ${token}`,
  };
  if (withJson) {
    headers["Content-Type"] = "application/json";
  }
  return headers;
}

export async function loginAgent(payload: AgentLoginRequest): Promise<AgentLoginResponse> {
  return requestJson<AgentLoginResponse>("/api/v1/agent/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function getAgentMe(token: string): Promise<AgentMeResponse> {
  return requestJson<AgentMeResponse>("/api/v1/agent/me", {
    headers: agentAuthHeaders(token),
  });
}

export async function updateAgentSettings(
  token: string,
  payload: AgentUpdateSettingsRequest
): Promise<AgentUpdateSettingsResponse> {
  return requestJson<AgentUpdateSettingsResponse>("/api/v1/agent/me/settings", {
    method: "PATCH",
    headers: agentAuthHeaders(token, true),
    body: JSON.stringify(payload),
  });
}

export async function rotateAgentApiKeys(token: string): Promise<AgentRotateKeysResponse> {
  return requestJson<AgentRotateKeysResponse>("/api/v1/agent/me/rotate-api-keys", {
    method: "POST",
    headers: agentAuthHeaders(token),
  });
}

export async function getAgentCatalog(token: string): Promise<AgentCatalogResponse> {
  return requestJson<AgentCatalogResponse>("/api/v1/agent/catalog", {
    headers: agentAuthHeaders(token),
  });
}

export async function createAgentOrder(
  token: string,
  payload: AgentCreateOrderRequest
): Promise<AgentCreateOrderResponse> {
  return requestJson<AgentCreateOrderResponse>("/api/v1/agent/orders", {
    method: "POST",
    headers: agentAuthHeaders(token, true),
    body: JSON.stringify(payload),
  });
}

export async function listAgentOrders(
  token: string,
  params: {
    sku_key?: string;
    status?: string;
    q?: string;
    limit?: number;
    offset?: number;
  } = {}
): Promise<AdminAgentOrdersResponse> {
  const search = new URLSearchParams();
  if (params.sku_key) search.set("sku_key", params.sku_key);
  if (params.status) search.set("status", params.status);
  if (params.q) search.set("q", params.q);
  if (params.limit !== undefined) search.set("limit", String(params.limit));
  if (params.offset !== undefined) search.set("offset", String(params.offset));
  const qs = search.toString();
  return requestJson<AdminAgentOrdersResponse>(`/api/v1/agent/orders${qs ? `?${qs}` : ""}`, {
    headers: agentAuthHeaders(token),
  });
}

export async function refundAgentOrderUnused(
  token: string,
  agentOrderId: string,
  note = ""
): Promise<AgentRefundUnusedResponse> {
  return requestJson<AgentRefundUnusedResponse>(
    `/api/v1/agent/orders/${encodeURIComponent(agentOrderId)}/refund-unused`,
    {
      method: "POST",
      headers: agentAuthHeaders(token, true),
      body: JSON.stringify({ note }),
    }
  );
}

export async function listAgentLedger(
  token: string,
  params: {
    entry_type?: string;
    limit?: number;
    offset?: number;
  } = {}
): Promise<AdminAgentLedgerResponse> {
  const search = new URLSearchParams();
  if (params.entry_type) search.set("entry_type", params.entry_type);
  if (params.limit !== undefined) search.set("limit", String(params.limit));
  if (params.offset !== undefined) search.set("offset", String(params.offset));
  const qs = search.toString();
  return requestJson<AdminAgentLedgerResponse>(`/api/v1/agent/ledger${qs ? `?${qs}` : ""}`, {
    headers: agentAuthHeaders(token),
  });
}

export async function runAgentSandboxTest(
  token: string,
  payload: AgentSandboxRequest
): Promise<AgentSandboxResponse> {
  return requestJson<AgentSandboxResponse>("/api/v1/agent/sandbox/test-deliver", {
    method: "POST",
    headers: agentAuthHeaders(token, true),
    body: JSON.stringify(payload),
  });
}
