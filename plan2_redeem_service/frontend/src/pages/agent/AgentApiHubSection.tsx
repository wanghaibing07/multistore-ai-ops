import { useEffect, useMemo, useState, type FormEvent } from "react";
import {
  ApiError,
  rotateAgentApiKeys,
  runAgentSandboxTest,
  updateAgentSettings,
  writeAgentToken,
} from "../../api/agentClient";
import { CastoriceIcon } from "../../components/CastoriceIcon";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { CopyButton } from "../../components/CopyButton";
import { ToneBadge } from "../../components/StatusBadge";
import { useToast } from "../../components/ToastProvider";
import type {
  AgentAccount,
  AgentCatalogItem,
  AgentMeResponse,
  AgentRotateKeysResponse,
  AgentSandboxResponse,
  SkuKey,
} from "../../types/api";
import {
  SKU_CATEGORY_ORDER,
  formatFen,
  getSkuCategory,
  getSkuCategoryLabel,
  getSkuCategoryShortLabel,
  getSkuShortLabel,
  getSkuSpecSummary,
  groupBySkuCategory,
  sortBySkuCategory,
} from "../../utils/format";

interface AgentApiHubSectionProps {
  token: string;
  me: AgentMeResponse;
  catalog: AgentCatalogItem[];
  onUnauthorized: () => void;
  onAgentUpdated: (agent: AgentAccount, nextToken?: string) => void;
  onJumpToOrder: () => void;
}

type ApiHubTab = "credentials" | "guides" | "reference" | "sandbox";
type GuideTab = "agiso" | "ldxp" | "openapi";
type SandboxMode = "agiso_custom" | "partner_api" | "ldxp";
type OpenApiLang = "curl" | "python" | "nodejs" | "php" | "go";

const OPENAPI_LANG_LABELS: Record<OpenApiLang, string> = {
  curl: "cURL",
  python: "Python",
  nodejs: "Node.js",
  php: "PHP",
  go: "Go",
};

const API_ERROR_CODE_GUIDE: Array<{
  status: string;
  code: string;
  cause: string;
  action: string;
}> = [
  {
    status: "401",
    code: "INVALID_API_KEY",
    cause: "请求头缺少 X-Api-Key、Key 填错，或轮换凭证后未同步更新。",
    action: "核对最新 API Key；不要把 Secret 填到 X-Api-Key。不可重试，需先修正配置。",
  },
  {
    status: "401",
    code: "INVALID_SIGNATURE",
    cause: "开启了强制 HMAC 签名，但签名原文拼接、Body 字节或 X-Timestamp（±300s）不一致。",
    action: "校准服务器时钟，严格按 timestamp\\nMETHOD\\npath\\nsha256(raw_body) 计算；阿奇索直连需关闭强制签名。",
  },
  {
    status: "403",
    code: "IP_NOT_ALLOWED / AGENT_DISABLED",
    cause: "出口公网 IP 未在白名单中，或代理账户 / API 开关处于停用状态。",
    action: "把真实服务器出口 IP（非内网地址）加入上方白名单，或联系渠道管理员核实账号状态。",
  },
  {
    status: "400",
    code: "INSUFFICIENT_BALANCE",
    cause: "预存钱包可用余额不足以覆盖本次下单实付金额。",
    action: "前往「工作台与钱包」完成充值入账后，沿用同一个 out_trade_no 重新提交即可。",
  },
  {
    status: "409",
    code: "OUT_OF_STOCK / SKU_UNAVAILABLE",
    cause: "目标 SKU 当前暂缺库存，或未对该代理账号开放。",
    action: "先调用 /api/v1/partner/catalog 检查 can_order 字段，自动切换备用规格或等待补货。",
  },
  {
    status: "422",
    code: "VALIDATION_ERROR",
    cause: "sku_key 拼写错误、qty 超过单笔上限，或 JSON 字段类型不合法。",
    action: "对照下方 SKU 编码速查表核对 sku_key 与 max_qty_per_order，检查请求体 JSON 格式。",
  },
  {
    status: "429 / 5xx",
    code: "RATE_LIMITED / UPSTREAM_BUSY",
    cause: "瞬时并发请求过高或网络抖动导致上游响应超时。",
    action: "保留完全相同的 out_trade_no 执行指数退避重试（1s → 3s → 8s），幂等机制保证不重复扣款。",
  },
];

function resolveStockMeta(item: AgentCatalogItem): {
  label: string;
  tone: "success" | "warning" | "danger";
} {
  if (item.stock_state === "out_of_stock" || item.can_order === false) {
    return { label: item.stock_label || "暂缺", tone: "danger" };
  }
  if (item.stock_state === "low_stock") {
    return { label: item.stock_label || "余量偏紧", tone: "warning" };
  }
  return { label: item.stock_label || "现货", tone: "success" };
}

function makeSandboxOrderId(): string {
  const now = new Date();
  const stamp = [
    now.getFullYear(),
    String(now.getMonth() + 1).padStart(2, "0"),
    String(now.getDate()).padStart(2, "0"),
    String(now.getHours()).padStart(2, "0"),
    String(now.getMinutes()).padStart(2, "0"),
    String(now.getSeconds()).padStart(2, "0"),
  ].join("");
  const rand = Math.random().toString(36).slice(2, 6).toUpperCase();
  return `SANDBOX-${stamp}-${rand}`;
}

export function AgentApiHubSection({
  token,
  me,
  catalog,
  onUnauthorized,
  onAgentUpdated,
  onJumpToOrder,
}: AgentApiHubSectionProps) {
  const { pushToast } = useToast();
  const { agent } = me;

  const apiOrigin = useMemo(() => {
    const raw = (me.api_base_url || "").trim();
    if (raw) {
      return raw.replace(/\/+$/, "");
    }
    if (typeof window !== "undefined") {
      return window.location.origin.replace(/\/+$/, "");
    }
    return "https://your-domain.example";
  }, [me.api_base_url]);

  const [requireSig, setRequireSig] = useState(Boolean(agent.require_api_signature));
  const signatureLockedByAdmin = Boolean(agent.require_api_signature);
  const [ipWhitelist, setIpWhitelist] = useState(agent.ip_whitelist ?? "");
  const [aftersaleTip, setAftersaleTip] = useState(
    agent.custom_aftersales_tip ?? agent.custom_aftersale_hint ?? ""
  );
  const [savingSettings, setSavingSettings] = useState(false);

  const [rotateConfirmOpen, setRotateConfirmOpen] = useState(false);
  const [rotatingKeys, setRotatingKeys] = useState(false);
  const [rotateError, setRotateError] = useState<string | null>(null);
  const [rotatedResult, setRotatedResult] = useState<AgentRotateKeysResponse | null>(null);

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [savingPassword, setSavingPassword] = useState(false);

  const [activeHubTab, setActiveHubTab] = useState<ApiHubTab>("credentials");
  const [guideTab, setGuideTab] = useState<GuideTab>("agiso");
  const [openApiLang, setOpenApiLang] = useState<OpenApiLang>("curl");

  const [skuCategoryFilter, setSkuCategoryFilter] = useState<string>("all");
  const [skuKeyword, setSkuKeyword] = useState("");

  const [sandboxMode, setSandboxMode] = useState<SandboxMode>("agiso_custom");
  const [sandboxSku, setSandboxSku] = useState<SkuKey>(
    catalog[0]?.sku_key ?? "gpt_plus_ggpay"
  );
  const [sandboxQty, setSandboxQty] = useState(1);
  const [sandboxOrderId, setSandboxOrderId] = useState<string>(() => makeSandboxOrderId());
  const [runningSandbox, setRunningSandbox] = useState(false);
  const [sandboxResult, setSandboxResult] = useState<AgentSandboxResponse | null>(null);

  useEffect(() => {
    setRequireSig(Boolean(agent.require_api_signature));
    setIpWhitelist(agent.ip_whitelist ?? "");
    setAftersaleTip(agent.custom_aftersales_tip ?? agent.custom_aftersale_hint ?? "");
  }, [agent]);

  useEffect(() => {
    if (catalog.length > 0 && !catalog.some((item) => item.sku_key === sandboxSku)) {
      setSandboxSku(catalog[0].sku_key);
    }
  }, [catalog, sandboxSku]);

  const categoryCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const item of catalog) {
      const cat = getSkuCategory(item.sku_key);
      counts.set(cat, (counts.get(cat) ?? 0) + 1);
    }
    return counts;
  }, [catalog]);

  const availableCategories = useMemo(
    () => SKU_CATEGORY_ORDER.filter((cat) => (categoryCounts.get(cat.category) ?? 0) > 0),
    [categoryCounts]
  );

  const filteredCatalog = useMemo(() => {
    const keyword = skuKeyword.trim().toLowerCase();
    const matched = catalog.filter((item) => {
      const category = getSkuCategory(item.sku_key);
      if (skuCategoryFilter !== "all" && category !== skuCategoryFilter) {
        return false;
      }
      if (!keyword) return true;
      const fullTitle = (item.sku_title || item.title || "").toLowerCase();
      const shortLabel = getSkuShortLabel(item.sku_key).toLowerCase();
      const catLabel = getSkuCategoryLabel(category).toLowerCase();
      const catShort = getSkuCategoryShortLabel(category).toLowerCase();
      return (
        fullTitle.includes(keyword) ||
        shortLabel.includes(keyword) ||
        catLabel.includes(keyword) ||
        catShort.includes(keyword) ||
        item.sku_key.toLowerCase().includes(keyword)
      );
    });
    return sortBySkuCategory(matched, (item) => item.sku_key);
  }, [catalog, skuCategoryFilter, skuKeyword]);

  const groupedCatalog = useMemo(
    () => groupBySkuCategory(catalog, (item) => item.sku_key),
    [catalog]
  );

  const handleSaveSettings = async (event: FormEvent) => {
    event.preventDefault();
    setSavingSettings(true);
    try {
      const tipTrimmed = aftersaleTip.trim();
      const res = await updateAgentSettings(token, {
        require_api_signature: signatureLockedByAdmin ? true : requireSig,
        ip_whitelist: ipWhitelist.trim(),
        custom_aftersales_tip: tipTrimmed,
        custom_aftersale_hint: tipTrimmed,
      });
      onAgentUpdated(res.agent, res.token);
      pushToast("安全策略与买家售后提示已保存，新订单即时生效", "success");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      pushToast(caught instanceof ApiError ? caught.message : "保存配置失败", "error");
    } finally {
      setSavingSettings(false);
    }
  };

  const handleRotateKeys = async () => {
    setRotatingKeys(true);
    setRotateError(null);
    try {
      const res = await rotateAgentApiKeys(token);
      setRotatedResult(res);
      onAgentUpdated(res.agent);
      setRotateConfirmOpen(false);
      setRotateError(null);
      pushToast("已生成全新 API Key 与 Secret，旧凭证已失效，请立即保存", "success");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      const message = caught instanceof ApiError ? caught.message : "轮换密钥失败";
      setRotateError(message);
      pushToast(message, "error");
    } finally {
      setRotatingKeys(false);
    }
  };

  const handleChangePassword = async (event: FormEvent) => {
    event.preventDefault();
    if (!currentPassword.trim()) {
      pushToast("请输入当前登录密码", "error");
      return;
    }
    if (newPassword.trim().length < 6) {
      pushToast("新密码至少需要 6 位字符", "error");
      return;
    }
    if (newPassword !== confirmPassword) {
      pushToast("两次输入的新密码不一致", "error");
      return;
    }
    setSavingPassword(true);
    try {
      const res = await updateAgentSettings(token, {
        current_password: currentPassword,
        new_password: newPassword,
      });
      if (res.token) {
        writeAgentToken(res.token);
      }
      onAgentUpdated(res.agent, res.token);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      pushToast("登录密码已修改", "success");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      pushToast(caught instanceof ApiError ? caught.message : "修改密码失败", "error");
    } finally {
      setSavingPassword(false);
    }
  };

  const handleRunSandbox = async (event: FormEvent) => {
    event.preventDefault();
    if (!sandboxSku) {
      pushToast("请先选择测试商品", "error");
      return;
    }
    const safeQty = Math.max(1, Math.min(20, Math.floor(sandboxQty) || 1));
    const safeOrderId = sandboxOrderId.trim() || makeSandboxOrderId();
    setSandboxOrderId(safeOrderId);
    setRunningSandbox(true);
    try {
      const res = await runAgentSandboxTest(token, {
        mode: sandboxMode,
        sku_key: sandboxSku,
        qty: safeQty,
        quantity: safeQty,
        out_trade_no: safeOrderId,
        external_order_id: safeOrderId,
      });
      setSandboxResult(res);
      pushToast("沙箱模拟请求完成（本次 Dry-Run 未扣款、未消耗真码）", "success");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      pushToast(caught instanceof ApiError ? caught.message : "沙箱联调失败", "error");
    } finally {
      setRunningSandbox(false);
    }
  };

  const displayApiKeyPlaceholder = rotatedResult?.api_key || "YOUR_API_KEY";
  const displayApiSecretPlaceholder = rotatedResult?.api_secret || "YOUR_API_SECRET";
  const hasAgisoSignatureConflict = Boolean(agent.require_api_signature || requireSig);
  const agisoUrl = `${apiOrigin}/api/v1/partner/adapters/agiso-custom`;
  const agisoBodyTemplate = `{"productCode": "{$第三方商品编码}", "num": "{$发货数量}", "orderId": "{$订单编号}"}`;
  const agisoHeadersTemplate = `Content-Type: application/json\nX-Api-Key: ${displayApiKeyPlaceholder}`;
  const sampleSku = catalog[0]?.sku_key || "gpt_plus_ggpay";

  const ldxpScriptExample = `import requests

API_BASE = "${apiOrigin}"
API_KEY = "${displayApiKeyPlaceholder}"

# 1. 查询当前代理商品目录与现货状态
catalog = requests.get(
    f"{API_BASE}/api/v1/partner/catalog",
    headers={"X-Api-Key": API_KEY},
    timeout=15,
).json()

# 2. 低水位批量补卡（同一 out_trade_no 幂等防重）
resp = requests.post(
    f"{API_BASE}/api/v1/partner/orders",
    headers={"X-Api-Key": API_KEY, "Content-Type": "application/json"},
    json={
        "sku_key": "${sampleSku}",
        "qty": 5,
        "out_trade_no": "LDXP-RESTOCK-20261214-001",
        "note": "链动小铺低水位补货",
    },
    timeout=20,
).json()

# 直接读取链动小铺直粘格式（每行：兑换码 + 提货链接）
print(resp.get("export_lines_ldxp", ""))`;

  const curlOpenApiExample = `# 1) 查询钱包余额
curl -sS "${apiOrigin}/api/v1/partner/balance" \\
  -H "X-Api-Key: ${displayApiKeyPlaceholder}"

# 2) 查询开放商品目录与拿货价
curl -sS "${apiOrigin}/api/v1/partner/catalog" \\
  -H "X-Api-Key: ${displayApiKeyPlaceholder}"

# 3) 幂等下单提货（重复提交相同 out_trade_no 直接返回原单，不重复扣款）
curl -sS -X POST "${apiOrigin}/api/v1/partner/orders" \\
  -H "X-Api-Key: ${displayApiKeyPlaceholder}" \\
  -H "Content-Type: application/json" \\
  -d '{"sku_key":"${sampleSku}","qty":1,"out_trade_no":"ORDER-20261214-0001","note":"闲管家自动发货"}'

# 4) 退回未核销兑换码并原路退回钱包（将 ORDER_NO 替换为订单号）
curl -sS -X POST "${apiOrigin}/api/v1/partner/orders/{order_no}/refund-unused" \\
  -H "X-Api-Key: ${displayApiKeyPlaceholder}" \\
  -H "Content-Type: application/json" \\
  -d '{"note":"买家退款，退回未核销卡密"}'`;

  const pythonOpenApiExample = `import hashlib
import hmac
import json
import time
import requests

API_BASE = "${apiOrigin}"
API_KEY = "${displayApiKeyPlaceholder}"
API_SECRET = "${displayApiSecretPlaceholder}"  # 开启「强制 HMAC 签名」时填写

def signed_post(path: str, payload: dict) -> dict:
    raw_body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    timestamp = str(int(time.time()))
    body_sha = hashlib.sha256(raw_body.encode("utf-8")).hexdigest()
    signing_str = f"{timestamp}\\nPOST\\n{path}\\n{body_sha}"
    sig = hmac.new(
        API_SECRET.encode("utf-8"),
        signing_str.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    headers = {
        "Content-Type": "application/json",
        "X-Api-Key": API_KEY,
        "X-Timestamp": timestamp,
        "X-Signature": sig,
    }
    resp = requests.post(f"{API_BASE}{path}", data=raw_body.encode("utf-8"), headers=headers, timeout=20)
    resp.raise_for_status()
    return resp.json()

result = signed_post("/api/v1/partner/orders", {
    "sku_key": "${sampleSku}",
    "qty": 1,
    "out_trade_no": "BOT-20261214-0001",
    "note": "机器人自动发货",
})
print("发给买家话术:", result.get("delivery_message"))`;

  const nodeOpenApiExample = `import crypto from "node:crypto";

const API_BASE = "${apiOrigin}";
const API_KEY = "${displayApiKeyPlaceholder}";
const API_SECRET = "${displayApiSecretPlaceholder}"; // 开启「强制 HMAC 签名」时填写

async function signedPost(path, payload) {
  const rawBody = JSON.stringify(payload);
  const timestamp = String(Math.floor(Date.now() / 1000));
  const bodySha = crypto.createHash("sha256").update(rawBody, "utf8").digest("hex");
  const signingStr = \`\${timestamp}\\nPOST\\n\${path}\\n\${bodySha}\`;
  const signature = crypto
    .createHmac("sha256", API_SECRET)
    .update(signingStr, "utf8")
    .digest("hex");

  const res = await fetch(\`\${API_BASE}\${path}\`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Api-Key": API_KEY,
      "X-Timestamp": timestamp,
      "X-Signature": signature,
    },
    body: rawBody,
  });
  if (!res.ok) throw new Error(\`HTTP \${res.status}: \${await res.text()}\`);
  return res.json();
}

const order = await signedPost("/api/v1/partner/orders", {
  sku_key: "${sampleSku}",
  qty: 1,
  out_trade_no: "NODE-20261214-0001",
  note: "Node.js 自动发货",
});
console.log("发给买家话术:", order.delivery_message);`;

  const phpOpenApiExample = `<?php
$apiBase   = '${apiOrigin}';
$apiKey    = '${displayApiKeyPlaceholder}';
$apiSecret = '${displayApiSecretPlaceholder}'; // 开启「强制 HMAC 签名」时填写

$path = '/api/v1/partner/orders';
$payload = [
    'sku_key'      => '${sampleSku}',
    'qty'          => 1,
    'out_trade_no' => 'PHP-20261214-0001',
    'note'         => 'PHP 自动发货',
];
$rawBody   = json_encode($payload, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
$timestamp = (string) time();
$bodySha   = hash('sha256', $rawBody);
$sig       = hash_hmac('sha256', "{$timestamp}\\nPOST\\n{$path}\\n{$bodySha}", $apiSecret);

$ch = curl_init($apiBase . $path);
curl_setopt_array($ch, [
    CURLOPT_POST           => true,
    CURLOPT_RETURNTRANSFER => true,
    CURLOPT_TIMEOUT        => 20,
    CURLOPT_POSTFIELDS     => $rawBody,
    CURLOPT_HTTPHEADER     => [
        'Content-Type: application/json',
        "X-Api-Key: {$apiKey}",
        "X-Timestamp: {$timestamp}",
        "X-Signature: {$sig}",
    ],
]);
$response = curl_exec($ch);
curl_close($ch);
var_dump(json_decode($response, true));`;

  const goOpenApiExample = `package main

import (
\t"bytes"
\t"crypto/hmac"
\t"crypto/sha256"
\t"encoding/hex"
\t"encoding/json"
\t"fmt"
\t"io"
\t"net/http"
\t"strconv"
\t"time"
)

func main() {
\tapiBase := "${apiOrigin}"
\tapiKey := "${displayApiKeyPlaceholder}"
\tapiSecret := "${displayApiSecretPlaceholder}" // 开启「强制 HMAC 签名」时填写
\tpath := "/api/v1/partner/orders"

\trawBody, _ := json.Marshal(map[string]any{
\t\t"sku_key":      "${sampleSku}",
\t\t"qty":          1,
\t\t"out_trade_no": "GO-20261214-0001",
\t\t"note":         "Go 自动发货",
\t})
\tts := strconv.FormatInt(time.Now().Unix(), 10)
\tbodyHash := sha256.Sum256(rawBody)
\tsigningStr := fmt.Sprintf("%s\\nPOST\\n%s\\n%s", ts, path, hex.EncodeToString(bodyHash[:]))
\tmac := hmac.New(sha256.New, []byte(apiSecret))
\tmac.Write([]byte(signingStr))
\tsig := hex.EncodeToString(mac.Sum(nil))

\treq, _ := http.NewRequest(http.MethodPost, apiBase+path, bytes.NewReader(rawBody))
\treq.Header.Set("Content-Type", "application/json")
\treq.Header.Set("X-Api-Key", apiKey)
\treq.Header.Set("X-Timestamp", ts)
\treq.Header.Set("X-Signature", sig)

\tclient := &http.Client{Timeout: 20 * time.Second}
\tresp, err := client.Do(req)
\tif err != nil {
\t\tpanic(err)
\t}
\tdefer resp.Body.Close()
\tbody, _ := io.ReadAll(resp.Body)
\tfmt.Println(string(body))
}`;

  const openApiCodeByLang: Record<OpenApiLang, string> = {
    curl: curlOpenApiExample,
    python: pythonOpenApiExample,
    nodejs: nodeOpenApiExample,
    php: phpOpenApiExample,
    go: goOpenApiExample,
  };
  const activeOpenApiCode = openApiCodeByLang[openApiLang];

  return (
    <div className="stack">
      <header className="admin-header admin-header--minimal ops-page-header">
        <div>
          <h1 className="admin-title">API 自动发货对接中心</h1>
          <p className="admin-sub">
            一站配置闲鱼/淘宝阿奇索 91卡券、链动小铺与通用 OpenAPI，支持 Dry-Run 沙箱零成本联调
          </p>
        </div>
        <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          <ToneBadge
            tone={agent.api_enabled === false ? "danger" : "success"}
            label={agent.api_enabled === false ? "API 已停用" : "API 已启用"}
          />
          <ToneBadge
            tone={agent.require_api_signature ? "info" : "neutral"}
            label={agent.require_api_signature ? "强制 HMAC 签名" : "API Key 快速模式"}
          />
        </div>
      </header>

      {rotatedResult && (
        <section className="card ops-card agent-reveal-card stack-sm" aria-live="polite">
          <div className="row-between">
            <div className="row">
              <CastoriceIcon name="check" size={20} />
              <strong>新 API 凭证已生成（明文仅展示这一次，刷新页面后将隐藏）</strong>
            </div>
            <CopyButton
              text={`接口域名：${apiOrigin}\nAPI Key：${rotatedResult.api_key}\nAPI Secret：${rotatedResult.api_secret}`}
              label="复制整套凭证"
              variant="primary"
              toastMessage="已复制新 API Key 与 Secret"
            />
          </div>
          <div className="agent-cred-grid">
            <div className="inset-panel stack-xs">
              <span className="field-hint">X-Api-Key</span>
              <div className="row-between">
                <code className="mono">{rotatedResult.api_key}</code>
                <CopyButton text={rotatedResult.api_key} label="复制" />
              </div>
            </div>
            <div className="inset-panel stack-xs">
              <span className="field-hint">API Secret（HMAC 签名密钥）</span>
              <div className="row-between">
                <code className="mono">{rotatedResult.api_secret}</code>
                <CopyButton text={rotatedResult.api_secret} label="复制" />
              </div>
            </div>
          </div>
          <div className="field-hint">
            新生成的 API Key 与 Secret 已自动填入下方配置卡与 Python 示例代码，仅当前页面内存临时可见，刷新即隐藏。
          </div>
        </section>
      )}

      <div className="agent-apihub-nav">
        <nav className="ops-subtabs" role="tablist" aria-label="API 对接中心功能切换">
          <button
            type="button"
            role="tab"
            aria-selected={activeHubTab === "credentials"}
            className={`ops-subtab ${activeHubTab === "credentials" ? "is-active" : ""}`}
            onClick={() => setActiveHubTab("credentials")}
          >
            <span>凭证与安全</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeHubTab === "guides"}
            className={`ops-subtab ${activeHubTab === "guides" ? "is-active" : ""}`}
            onClick={() => setActiveHubTab("guides")}
          >
            <span>平台接入指南</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeHubTab === "reference"}
            className={`ops-subtab ${activeHubTab === "reference" ? "is-active" : ""}`}
            onClick={() => setActiveHubTab("reference")}
          >
            <span>错误码与 SKU</span>
            <span className="ops-subtab-count">{catalog.length}</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeHubTab === "sandbox"}
            className={`ops-subtab ${activeHubTab === "sandbox" ? "is-active" : ""}`}
            onClick={() => setActiveHubTab("sandbox")}
          >
            <span>在线沙箱</span>
          </button>
        </nav>
      </div>

      {activeHubTab === "credentials" && (
        <div className="agent-apihub-panel">
          <div className="agent-portal-two-col">
            <section className="card ops-card stack">
          <div className="row-between">
            <div>
              <h2 className="card-title">凭证、安全与售后话术</h2>
              <p className="card-subtitle">配置 API 安全限制，自定义发货话术里的买家售后联系方式</p>
            </div>
            <button
              type="button"
              className="btn btn-warm btn-sm"
              onClick={() => {
                setRotateError(null);
                setRotateConfirmOpen(true);
              }}
            >
              <CastoriceIcon name="refresh" size={15} />
              <span>轮换 API Key & Secret</span>
            </button>
          </div>

          <div className="inset-panel stack-xs">
            <div className="row-between">
              <div>
                <div className="field-hint">
                  {rotatedResult?.api_key
                    ? "当前 API Key（本次轮换明文 · 仅当前页内存可见）"
                    : "当前 API Key（脱敏显示）"}
                </div>
                <div className="mono" style={{ fontWeight: 700, fontSize: 14, marginTop: 2 }}>
                  {rotatedResult?.api_key || agent.api_key_masked || agent.api_key_prefix || "未生成"}
                </div>
              </div>
              <div className="row">
                {rotatedResult?.api_key && (
                  <CopyButton
                    text={rotatedResult.api_key}
                    label="复制 Key"
                    toastMessage="已复制新 API Key"
                  />
                )}
                <ToneBadge
                  tone="info"
                  label={`限流 ${agent.rate_limit_rpm ?? 120} 次/分`}
                />
              </div>
            </div>
            {rotatedResult?.api_secret && (
              <div
                className="row-between"
                style={{
                  paddingTop: 8,
                  borderTop: "1px dashed rgba(122, 92, 170, 0.22)",
                  flexWrap: "wrap",
                  gap: 8,
                }}
              >
                <div style={{ minWidth: 0 }}>
                  <div className="field-hint">
                    当前 API Secret（仅当前页内存临时可见，刷新即隐藏）
                  </div>
                  <div
                    className="mono"
                    style={{ fontWeight: 700, fontSize: 13.5, marginTop: 2, wordBreak: "break-all" }}
                  >
                    {rotatedResult.api_secret}
                  </div>
                </div>
                <CopyButton
                  text={rotatedResult.api_secret}
                  label="复制 Secret"
                  toastMessage="已复制新 API Secret"
                />
              </div>
            )}
          </div>

          <form className="stack-sm" onSubmit={handleSaveSettings}>
            <label
              className="issue-checkbox-card"
              style={signatureLockedByAdmin ? { opacity: 0.85, cursor: "not-allowed" } : undefined}
            >
              <input
                type="checkbox"
                checked={signatureLockedByAdmin ? true : requireSig}
                disabled={signatureLockedByAdmin}
                onChange={(event) => {
                  if (signatureLockedByAdmin) return;
                  setRequireSig(event.target.checked);
                }}
              />
              <div>
                <strong>
                  强制 HMAC-SHA256 请求签名
                  {signatureLockedByAdmin ? "（已锁定）" : ""}
                </strong>
                <div className="field-hint">
                  {signatureLockedByAdmin
                    ? "已由管理员强制开启，如需关闭请联系管理员处理"
                    : "阿奇索 91卡券建议保持关闭（仅用 X-Api-Key）；自建脚本/服务器对接建议开启防重放（开启后仅管理员可关闭）"}
                </div>
              </div>
            </label>

            <div className="field-group">
              <label className="field-label" htmlFor="agent-ip-whitelist">
                <span>IP 白名单（可选）</span>
                <span className="field-hint">逗号或换行分隔，留空不限制来源 IP</span>
              </label>
              <textarea
                id="agent-ip-whitelist"
                className="textarea"
                rows={2}
                placeholder="例如：123.45.67.89, 101.200.30.40（阿奇索出口 IP 较多，通常留空即可）"
                value={ipWhitelist}
                onChange={(event) => setIpWhitelist(event.target.value)}
              />
            </div>

            <div className="field-group">
              <label className="field-label" htmlFor="agent-aftersale-tip">
                <span>自定义买家售后提示文案</span>
                <span className="field-hint">自动拼入手动提货与 API 发货话术末尾</span>
              </label>
              <textarea
                id="agent-aftersale-tip"
                className="textarea"
                rows={2}
                maxLength={300}
                placeholder="例如：提货或使用遇到任何问题，请在闲鱼/微信号 xxx 联系店主秒处理～"
                value={aftersaleTip}
                onChange={(event) => setAftersaleTip(event.target.value)}
              />
            </div>

            <div className="row-between">
              <span className="field-hint">保存后立即对手动提货和 API 自动发货生效</span>
              <button
                type="submit"
                className={`btn btn-primary btn-sm ${savingSettings ? "is-loading" : ""}`}
                disabled={savingSettings}
              >
                {savingSettings ? "保存中..." : "保存配置"}
              </button>
            </div>
          </form>
        </section>

        <section className="card ops-card stack">
          <div>
            <h2 className="card-title">修改工作台登录密码</h2>
            <p className="card-subtitle">首次拿到初始密码后建议立即修改为个人强密码，不影响 API 密钥</p>
          </div>

          <form className="stack-sm" onSubmit={handleChangePassword}>
            <div className="field-group">
              <label className="field-label" htmlFor="agent-cur-pwd">
                <span>当前登录密码</span>
              </label>
              <input
                id="agent-cur-pwd"
                type="password"
                className="input"
                autoComplete="current-password"
                placeholder="输入当前登录密码"
                value={currentPassword}
                onChange={(event) => setCurrentPassword(event.target.value)}
              />
            </div>
            <div className="field-group">
              <label className="field-label" htmlFor="agent-new-pwd">
                <span>新密码</span>
                <span className="field-hint">至少 6 位，建议字母+数字组合</span>
              </label>
              <input
                id="agent-new-pwd"
                type="password"
                className="input"
                autoComplete="new-password"
                placeholder="输入新密码"
                value={newPassword}
                onChange={(event) => setNewPassword(event.target.value)}
              />
            </div>
            <div className="field-group">
              <label className="field-label" htmlFor="agent-confirm-pwd">
                <span>确认新密码</span>
              </label>
              <input
                id="agent-confirm-pwd"
                type="password"
                className="input"
                autoComplete="new-password"
                placeholder="再次输入新密码"
                value={confirmPassword}
                onChange={(event) => setConfirmPassword(event.target.value)}
              />
            </div>
            <div className="row-between" style={{ marginTop: 4 }}>
              <span className="field-hint">当前登录账号：{agent.username}</span>
              <button
                type="submit"
                className={`btn btn-secondary btn-sm ${savingPassword ? "is-loading" : ""}`}
                disabled={savingPassword}
              >
                {savingPassword ? "提交中..." : "确认修改密码"}
              </button>
            </div>
          </form>
        </section>
      </div>
        </div>
      )}

      {activeHubTab === "guides" && (
        <div className="agent-apihub-panel">
      <section className="card ops-card stack">
        <div className="row-between">
          <div>
            <h2 className="card-title">多平台「抄作业级」接入指南</h2>
            <p className="card-subtitle">
              以下地址已自动填入当前服务域名 <code className="mono">{apiOrigin}</code>，照填即可上线自动发货
            </p>
          </div>
          <div className="ops-subtabs" role="tablist" aria-label="接入平台指引切换">
            <button
              type="button"
              role="tab"
              aria-selected={guideTab === "agiso"}
              className={`ops-subtab ${guideTab === "agiso" ? "is-active" : ""}`}
              onClick={() => setGuideTab("agiso")}
            >
              闲鱼 / 淘宝（阿奇索 91卡券）
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={guideTab === "ldxp"}
              className={`ops-subtab ${guideTab === "ldxp" ? "is-active" : ""}`}
              onClick={() => setGuideTab("ldxp")}
            >
              链动小铺上货 & 自动对接
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={guideTab === "openapi"}
              className={`ops-subtab ${guideTab === "openapi" ? "is-active" : ""}`}
              onClick={() => setGuideTab("openapi")}
            >
              通用 REST OpenAPI
            </button>
          </div>
        </div>

        {guideTab === "agiso" && (
          <div className="stack-sm">
            {hasAgisoSignatureConflict && (
              <div className="issue-intel-warning" role="alert">
                <CastoriceIcon name="alert" size={16} style={{ flex: "0 0 auto" }} />
                <span>
                  <strong>阿奇索 / 91卡券兼容性警告：</strong>
                  当前账号已开启「强制 API HMAC 签名」，但阿奇索普通自定义接口发卡不支持自定义 HMAC 请求头，开启强制签名会导致自动发卡验签失败。请联系管理员在后台关闭强制签名，或改走支持 HMAC 签名的自建中转服务。
                </span>
              </div>
            )}
            <div className="agent-guide-steps">
              <div className="inset-panel stack-xs">
                <div className="row-between">
                  <strong>① 接口地址（POST）</strong>
                  <CopyButton text={agisoUrl} label="复制地址" toastMessage="已复制阿奇索接口地址" />
                </div>
                <pre className="code-output mono">{agisoUrl}</pre>
                <span className="field-hint">
                  在阿奇索 / 91卡券仓库后台 → 自定义接口发货 → 请求方式选 <strong>POST</strong>，提交格式选 <strong>JSON</strong>
                </span>
              </div>

              <div className="inset-panel stack-xs">
                <div className="row-between">
                  <strong>② 请求头（Headers）</strong>
                  <CopyButton
                    text={agisoHeadersTemplate}
                    label="复制请求头"
                    toastMessage="已复制请求头模板"
                  />
                </div>
                <pre className="code-output mono">{agisoHeadersTemplate}</pre>
                <span className="field-hint">
                  将 <code className="mono">YOUR_API_KEY</code> 替换为你的真实 API Key（阿奇索直连需保持「强制 HMAC 签名」关闭，如已开启请联系管理员关闭）
                </span>
              </div>

              <div className="inset-panel stack-xs">
                <div className="row-between">
                  <strong>③ JSON 请求体模板（Body）</strong>
                  <CopyButton
                    text={agisoBodyTemplate}
                    label="复制 Body"
                    toastMessage="已复制阿奇索 JSON 模板"
                  />
                </div>
                <pre className="code-output mono">{agisoBodyTemplate}</pre>
                <span className="field-hint">
                  在阿奇索商品映射中，将「第三方商品编码」填为下方速查表的 <code className="mono">sku_key</code>；同一 <code className="mono">orderId</code> 重推天然幂等不重复扣款
                </span>
              </div>
            </div>

            <div className="inset-panel stack-xs">
              <strong>④ 返回结果 JSONPath 提取配置（直接照填）</strong>
              <div className="agent-jsonpath-grid">
                <div className="agent-jsonpath-item">
                  <span className="field-hint">成功标志判断</span>
                  <div className="row-between">
                    <code className="mono">$.code == 200</code>
                    <CopyButton text="$.code" label="复制" />
                  </div>
                </div>
                <div className="agent-jsonpath-item">
                  <span className="field-hint">卡号（兑换码）</span>
                  <div className="row-between">
                    <code className="mono">$.card_no</code>
                    <CopyButton text="$.card_no" label="复制" />
                  </div>
                </div>
                <div className="agent-jsonpath-item">
                  <span className="field-hint">卡密 / 自助提货链接</span>
                  <div className="row-between">
                    <code className="mono">$.card_pwd</code>
                    <CopyButton text="$.card_pwd" label="复制" />
                  </div>
                </div>
                <div className="agent-jsonpath-item">
                  <span className="field-hint">完整买家发货话术</span>
                  <div className="row-between">
                    <code className="mono">$.delivery_message</code>
                    <CopyButton text="$.delivery_message" label="复制" />
                  </div>
                </div>
              </div>
            </div>
          </div>
        )}

        {guideTab === "ldxp" && (
          <div className="stack-sm">
            <div className="agent-portal-two-col">
              <div className="inset-panel stack-sm">
                <div className="row-between">
                  <strong>模式 ① 零压货批量提卡直粘（推荐）</strong>
                  <ToneBadge tone="success" label="最稳零开发" />
                </div>
                <ol className="agent-guide-list">
                  <li>
                    进入左侧「手动提货台」，选择对应商品和数量（如每次拿 5~20 张）一键下单。
                  </li>
                  <li>
                    下单成功后，在交付卡直接点击 <strong>「复制链动小铺直粘格式」</strong>（或下载 TXT 导入），一行一卡直接贴入链动小铺卡密库。
                  </li>
                  <li>
                    <strong>彻底零压货保障：</strong>若商品调价或长期未售出，随时到「订单与账单」一键作废未用卡密，按实付拿货价原路退回钱包余额！
                  </li>
                </ol>
                <div>
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    onClick={onJumpToOrder}
                  >
                    <CastoriceIcon name="arrow-right" size={15} />
                    <span>前往手动提货台批量拿卡</span>
                  </button>
                </div>
              </div>

              <div className="inset-panel stack-sm">
                <div className="row-between">
                  <strong>模式 ② 外部脚本自动监控补卡</strong>
                  <ToneBadge tone="info" label="OpenAPI" />
                </div>
                <p className="field-hint">
                  如果你在链动小铺挂了大量 SKU，可以用定时脚本检查在售卡密水位，低于阈值自动调用下方 OpenAPI 拉取{" "}
                  <code className="mono">export_lines_ldxp</code> 补货。
                </p>
                <div className="row-between">
                  <span className="field-hint">Python 自动补卡示例</span>
                  <CopyButton
                    text={ldxpScriptExample}
                    label="复制 Python 示例"
                    toastMessage="已复制链动小铺自动补卡示例代码"
                  />
                </div>
                <pre className="code-output mono">{ldxpScriptExample}</pre>
              </div>
            </div>
          </div>
        )}

        {guideTab === "openapi" && (
          <div className="stack-sm">
            <div className="agent-endpoint-list">
              <div className="agent-endpoint-row">
                <ToneBadge tone="info" label="GET" />
                <code className="mono">/api/v1/partner/balance</code>
                <span className="field-hint">查询可用余额（分/元）与账号状态</span>
              </div>
              <div className="agent-endpoint-row">
                <ToneBadge tone="info" label="GET" />
                <code className="mono">/api/v1/partner/catalog</code>
                <span className="field-hint">查询全部开放商品、代理拿货价与实时库存状态</span>
              </div>
              <div className="agent-endpoint-row">
                <ToneBadge tone="success" label="POST" />
                <code className="mono">/api/v1/partner/orders</code>
                <span className="field-hint">按单号下单提货（传 out_trade_no 防重复扣款，返回发货话术与直达链接）</span>
              </div>
              <div className="agent-endpoint-row">
                <ToneBadge tone="warning" label="POST" />
                <code className="mono">/api/v1/partner/orders/&#123;order_no&#125;/refund-unused</code>
                <span className="field-hint">作废订单内未用兑换码并原路退回钱包</span>
              </div>
            </div>

            <div className="inset-panel stack-sm">
              <div className="row-between" style={{ flexWrap: "wrap", gap: 8 }}>
                <div className="agent-subtabs" role="tablist" aria-label="OpenAPI 示例代码语言">
                  {(Object.keys(OPENAPI_LANG_LABELS) as OpenApiLang[]).map((lang) => (
                    <button
                      key={lang}
                      type="button"
                      role="tab"
                      aria-selected={openApiLang === lang}
                      className={`filter-pill ${openApiLang === lang ? "is-active" : ""}`}
                      onClick={() => setOpenApiLang(lang)}
                    >
                      {OPENAPI_LANG_LABELS[lang]}
                    </button>
                  ))}
                </div>
                <CopyButton
                  text={activeOpenApiCode}
                  label={`复制 ${OPENAPI_LANG_LABELS[openApiLang]} 示例`}
                  toastMessage={`已复制 ${OPENAPI_LANG_LABELS[openApiLang]} 示例代码`}
                />
              </div>
              {rotatedResult?.api_secret && (
                <span className="field-hint">
                  已自动注入本次轮换生成的新 API Key 与 API Secret（仅当前页内存临时可见，刷新即隐藏），可直接复制联调。
                </span>
              )}
              <pre className="code-output mono">{activeOpenApiCode}</pre>
            </div>
          </div>
        )}
      </section>
        </div>
      )}

      {activeHubTab === "reference" && (
        <div className="agent-apihub-panel">
      <section className="card ops-card stack">
        <div className="row-between">
          <div>
            <h2 className="card-title">常见错误码速查表与排查清单</h2>
            <p className="card-subtitle">
              联调遇到报错或自动发货未命中时，优先按错误码与下方签名 / 状态同步清单逐项定位
            </p>
          </div>
          <ToneBadge tone="info" label="同单号防重 · 支持重试" />
        </div>

        <div className="ops-table-wrap">
          <table className="ops-table">
            <thead>
              <tr>
                <th style={{ width: 96 }}>HTTP 状态</th>
                <th style={{ width: 220 }}>常见错误码</th>
                <th>触发原因</th>
                <th>处理与重试建议</th>
              </tr>
            </thead>
            <tbody>
              {API_ERROR_CODE_GUIDE.map((item) => (
                <tr key={item.code}>
                  <td>
                    <code className="ops-code-pill">{item.status}</code>
                  </td>
                  <td>
                    <code className="ops-code-pill">{item.code}</code>
                  </td>
                  <td>{item.cause}</td>
                  <td>{item.action}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="agent-troubleshoot-grid">
          <div className="inset-panel stack-xs">
            <strong>HMAC 签名排查清单</strong>
            <ol className="agent-guide-list">
              <li>
                签名原文严格使用 4 行 <code className="mono">\n</code> 拼接：
                <code className="mono">timestamp\nMETHOD大写\n仅路径不含域名与参数\nsha256(raw_body)</code>。
              </li>
              <li>
                计算 SHA-256 的 <code className="mono">raw_body</code> 必须与实际发送的 HTTP Body 字节逐字一致，避免序列化后再次改动空格或键序。
              </li>
              <li>
                <code className="mono">X-Timestamp</code> 必须为 10 位 Unix 秒级时间戳，服务器时间误差需控制在 ±5 分钟内。
              </li>
              <li>
                使用阿奇索 / 91 卡券无签名自定义接口时，请勿开启「强制 HMAC 签名」。
              </li>
            </ol>
          </div>
          <div className="inset-panel stack-xs">
            <strong>同单号防重复扣款与状态排查</strong>
            <ol className="agent-guide-list">
              <li>
                每个下游电商订单务必透传唯一 <code className="mono">out_trade_no</code>；超时或 5xx 时沿用原单号重试，系统直接回放原单且绝不重复扣款。
              </li>
              <li>
                建议每 5~10 分钟同步一次 <code className="mono">/api/v1/partner/catalog</code> 检查{" "}
                <code className="mono">can_order</code> 与拿货价，避免缺货超卖或售价倒挂。
              </li>
              <li>
                买家售前退款时，若兑换码尚未使用，可调用{" "}
                <code className="mono">/refund-unused</code> 自动作废并原路退回预存钱包。
              </li>
              <li>
                正式放量前，先在下方「在线 API 沙箱联调测试台」验证 JSONPath 字段提取，全程零扣款。
              </li>
            </ol>
          </div>
        </div>
      </section>

      <section className="card ops-card stack">
        <div className="row-between">
          <div>
            <h2 className="card-title">SKU 编码速查表（productCode）</h2>
            <p className="card-subtitle">
              在阿奇索、闲管家或 OpenAPI 对接时，直接复制对应商品的 <code className="mono">sku_key</code> 填入商品编码
            </p>
          </div>
          <span className="issue-filter-count">
            共 {filteredCatalog.length} / {catalog.length} 款开放规格
          </span>
        </div>

        <div className="agent-toolbar">
          <div className="issue-filter-bar" style={{ flex: "1 1 320px" }}>
            <input
              type="search"
              className="input issue-filter-search"
              placeholder="搜索商品名称或 sku_key..."
              value={skuKeyword}
              onChange={(event) => setSkuKeyword(event.target.value)}
            />
          </div>
          <div className="row" style={{ flexWrap: "wrap", gap: 6 }}>
            <button
              type="button"
              className={`filter-pill ${skuCategoryFilter === "all" ? "is-active" : ""}`}
              onClick={() => setSkuCategoryFilter("all")}
            >
              全部品类 ({catalog.length})
            </button>
            {availableCategories.map((cat) => (
              <button
                key={cat.category}
                type="button"
                className={`filter-pill ${skuCategoryFilter === cat.category ? "is-active" : ""}`}
                onClick={() => setSkuCategoryFilter(cat.category)}
              >
                {cat.shortLabel} ({categoryCounts.get(cat.category) ?? 0})
              </button>
            ))}
          </div>
        </div>

        <div className="ops-table-wrap">
          <table className="ops-table">
            <thead>
              <tr>
                <th>商品名称</th>
                <th>productCode（sku_key）</th>
                <th>品类</th>
                <th>我的拿货价</th>
                <th>建议零售价</th>
                <th>单笔上限</th>
                <th>实时状态</th>
              </tr>
            </thead>
            <tbody>
              {filteredCatalog.length === 0 ? (
                <tr>
                  <td colSpan={7}>
                    <div className="ops-empty-state">
                      <p className="ops-empty-state-title">暂无匹配的开放商品</p>
                      <span>尝试切换品类筛选或清空搜索关键词</span>
                    </div>
                  </td>
                </tr>
              ) : (
                filteredCatalog.map((item) => {
                  const stockMeta = resolveStockMeta(item);
                  const fullTitle = item.sku_title || item.title || "";
                  const shortLabel = getSkuShortLabel(item.sku_key);
                  const specSummary = getSkuSpecSummary(item.sku_key, fullTitle);
                  return (
                    <tr key={item.sku_key}>
                      <td>
                        <div className="stack-xs" style={{ gap: 2 }}>
                          <strong>{shortLabel}</strong>
                          {specSummary && <span className="field-hint">{specSummary}</span>}
                        </div>
                      </td>
                      <td>
                        <div className="row" style={{ gap: 6 }}>
                          <code className="mono">{item.sku_key}</code>
                          <CopyButton
                            text={item.sku_key}
                            label="复制"
                            size="sm"
                            variant="ghost"
                            toastMessage={`已复制编码 ${item.sku_key}`}
                          />
                        </div>
                      </td>
                      <td>{getSkuCategoryShortLabel(getSkuCategory(item.sku_key))}</td>
                      <td>
                        <strong className="agent-price-ink">{formatFen(item.price_fen)}</strong>
                      </td>
                      <td>{formatFen(item.suggested_retail_fen)}</td>
                      <td>{item.max_qty_per_order} 张/单</td>
                      <td>
                        <ToneBadge tone={stockMeta.tone} label={stockMeta.label} />
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </section>
        </div>
      )}

      {activeHubTab === "sandbox" && (
        <div className="agent-apihub-panel">
      <section className="card ops-card stack">
        <div className="row-between">
          <div>
            <h2 className="card-title">在线 API 沙箱联调测试台（Dry-Run 不扣款）</h2>
            <p className="card-subtitle">
              模拟真实发货请求并预览完整请求头、请求体与平台返回 JSON，安全验证字段映射，零余额消耗
            </p>
          </div>
          <ToneBadge tone="success" label="模拟测试 · 不扣余额 · 不耗真码" />
        </div>

        {sandboxMode === "agiso_custom" && hasAgisoSignatureConflict && (
          <div className="issue-intel-warning" role="alert">
            <CastoriceIcon name="alert" size={16} style={{ flex: "0 0 auto" }} />
            <span>
              <strong>注意：当前已开启「强制 API HMAC 签名」</strong>
              —— 阿奇索 / 91卡券普通自定义发卡不支持自定义 HMAC 请求头，真实发卡时会被验签拦截。如需直连阿奇索，请联系管理员在后台关闭强制签名，或改走支持 HMAC 签名的中转服务。
            </span>
          </div>
        )}

        <form className="agent-sandbox-form" onSubmit={handleRunSandbox}>
          <div className="field-group">
            <label className="field-label" htmlFor="sandbox-mode">
              <span>适配模式</span>
            </label>
            <select
              id="sandbox-mode"
              className="select"
              value={sandboxMode}
              onChange={(event) => setSandboxMode(event.target.value as SandboxMode)}
            >
              <option value="agiso_custom">阿奇索 · 91卡券自定义接口</option>
              <option value="partner_api">通用 REST OpenAPI</option>
              <option value="ldxp">链动小铺卡密直粘格式</option>
            </select>
          </div>

          <div className="field-group">
            <label className="field-label" htmlFor="sandbox-sku">
              <span>测试商品</span>
            </label>
            <select
              id="sandbox-sku"
              className="select"
              value={sandboxSku}
              onChange={(event) => setSandboxSku(event.target.value as SkuKey)}
            >
              {groupedCatalog.map((group) => (
                <optgroup key={group.category} label={group.label}>
                  {group.items.map((item) => (
                    <option key={item.sku_key} value={item.sku_key}>
                      {getSkuShortLabel(item.sku_key)} ({item.sku_key})
                    </option>
                  ))}
                </optgroup>
              ))}
            </select>
          </div>

          <div className="field-group">
            <label className="field-label" htmlFor="sandbox-qty">
              <span>数量</span>
            </label>
            <input
              id="sandbox-qty"
              type="number"
              className="input"
              min={1}
              max={20}
              value={sandboxQty}
              onChange={(event) =>
                setSandboxQty(Math.max(1, Math.min(20, Number(event.target.value) || 1)))
              }
            />
          </div>

          <div className="field-group">
            <label className="field-label" htmlFor="sandbox-order-id">
              <span>测试外部单号</span>
              <button
                type="button"
                className="issue-inline-action"
                onClick={() => setSandboxOrderId(makeSandboxOrderId())}
              >
                换一个
              </button>
            </label>
            <input
              id="sandbox-order-id"
              type="text"
              className="input mono"
              value={sandboxOrderId}
              onChange={(event) => setSandboxOrderId(event.target.value)}
            />
          </div>

          <div className="agent-sandbox-submit">
            <button
              type="submit"
              className={`btn btn-primary ${runningSandbox ? "is-loading" : ""}`}
              disabled={runningSandbox || catalog.length === 0}
            >
              {runningSandbox ? (
                <>
                  <CastoriceIcon name="refresh" size={16} spin />
                  <span>正在发送模拟请求...</span>
                </>
              ) : (
                <>
                  <CastoriceIcon name="arrow-right" size={16} />
                  <span>发送模拟请求（不扣款）</span>
                </>
              )}
            </button>
          </div>
        </form>

        {sandboxResult && (
          <div className="agent-sandbox-output">
            <div className="inset-panel stack-xs">
              <div className="row-between">
                <strong>请求目标 & Headers</strong>
                <CopyButton
                  text={`${sandboxResult.request_url}\n${JSON.stringify(
                    sandboxResult.request_headers,
                    null,
                    2
                  )}`}
                  label="复制"
                />
              </div>
              <pre className="code-output mono">
                {`POST ${sandboxResult.request_url}\n${JSON.stringify(
                  sandboxResult.request_headers,
                  null,
                  2
                )}`}
              </pre>
            </div>

            <div className="inset-panel stack-xs">
              <div className="row-between">
                <strong>请求体（Request Body）</strong>
                <CopyButton
                  text={JSON.stringify(sandboxResult.request_body, null, 2)}
                  label="复制 JSON"
                />
              </div>
              <pre className="code-output mono">
                {JSON.stringify(sandboxResult.request_body, null, 2)}
              </pre>
            </div>

            <div className="inset-panel stack-xs agent-sandbox-response-box">
              <div className="row-between">
                <strong>模拟返回结果（Simulated Response JSON）</strong>
                <CopyButton
                  text={JSON.stringify(sandboxResult.simulated_response, null, 2)}
                  label="复制响应"
                />
              </div>
              <pre className="code-output mono">
                {JSON.stringify(sandboxResult.simulated_response, null, 2)}
              </pre>
            </div>
          </div>
        )}
      </section>
        </div>
      )}

      <ConfirmDialog
        open={rotateConfirmOpen}
        title="确认轮换 API Key 与 Secret？"
        confirmLabel="确认立即轮换"
        confirmVariant="danger"
        busy={rotatingKeys}
        errorMessage={rotateError}
        onConfirm={handleRotateKeys}
        onClose={() => {
          if (!rotatingKeys) {
            setRotateConfirmOpen(false);
            setRotateError(null);
          }
        }}
      >
        <p>
          轮换后将立即生成全新的 <strong>API Key</strong> 与 <strong>API Secret</strong>，原凭证会立刻失效。
        </p>
        <p className="field-hint">
          如果你已在阿奇索 / 91卡券仓库或自建脚本中配置了旧 Key，请记得在轮换后同步更新，避免自动发货中断。
        </p>
      </ConfirmDialog>
    </div>
  );
}
