import { useMemo, useState } from "react";
import { Terminal } from "lucide-react";
import type { SkuKey } from "../types/api";
import { CopyButton } from "./CopyButton";

interface DeveloperApiSnippetsProps {
  skuKey: SkuKey;
  rawCredentialText: string;
}

type SnippetTabKey = "env" | "config" | "curl";

interface SnippetEntry {
  key: SnippetTabKey;
  label: string;
  code: string;
  hint: string;
}

function extractDeliveredKey(raw: string): { keyValue: string; isDirectApiKey: boolean } {
  const match = raw.match(/\b(sk-[A-Za-z0-9._-]{12,})\b/);
  if (match) {
    return { keyValue: match[1], isDirectApiKey: true };
  }
  return { keyValue: "YOUR_API_KEY", isDirectApiKey: false };
}

export function isDeveloperApiSku(skuKey: SkuKey | string): boolean {
  return skuKey.startsWith("codex_api_") || skuKey.startsWith("claude_api_");
}

export function DeveloperApiSnippets({ skuKey, rawCredentialText }: DeveloperApiSnippetsProps) {
  const [activeTab, setActiveTab] = useState<SnippetTabKey>("env");

  const config = useMemo(() => {
    if (!isDeveloperApiSku(skuKey)) return null;
    const { keyValue, isDirectApiKey } = extractDeliveredKey(rawCredentialText);
    const isCodex = skuKey.startsWith("codex_api_");
    const isClaudeNg = skuKey === "claude_api_10m" || skuKey === "claude_api_50m";

    if (isCodex) {
      const baseUrl = "https://gpt.teamsoclo.site/v1";
      const snippets: SnippetEntry[] = [
        {
          key: "env",
          label: "export 环境变量",
          hint: isDirectApiKey
            ? "已自动填入本次交付的 API Key，粘贴到终端即可生效。"
            : "请先在 redeem.teamsoclo.site 将上方 CDK 兑换成 API Key，再替换 YOUR_API_KEY。",
          code: [
            "# macOS / Linux (bash / zsh)",
            `export OPENAI_BASE_URL="${baseUrl}"`,
            `export OPENAI_API_KEY="${keyValue}"`,
            "",
            "# Windows PowerShell",
            `$env:OPENAI_BASE_URL="${baseUrl}"`,
            `$env:OPENAI_API_KEY="${keyValue}"`,
          ].join("\n"),
        },
        {
          key: "config",
          label: "Codex config.toml",
          hint: "写入 ~/.codex/config.toml 后启动 codex 即可走当前中转线路。",
          code: [
            'model_provider = "teamsoclo"',
            'model = "gpt-5.3-codex"',
            "",
            "[model_providers.teamsoclo]",
            'name = "Teamsoclo Relay"',
            `base_url = "${baseUrl}"`,
            'env_key = "OPENAI_API_KEY"',
            'wire_api = "responses"',
          ].join("\n"),
        },
        {
          key: "curl",
          label: "curl 连通测试",
          hint: "发送最小测试请求验证 Base URL 与 API Key 是否连通。",
          code: [
            `curl -sS "${baseUrl}/chat/completions" \\`,
            '  -H "Content-Type: application/json" \\',
            `  -H "Authorization: Bearer ${keyValue}" \\`,
            `  -d '{"model":"gpt-5.3-codex","messages":[{"role":"user","content":"ping"}],"max_tokens":16}'`,
          ].join("\n"),
        },
      ];
      return {
        heading: "Codex API 一键接入配置",
        baseUrl,
        redeemNote: isDirectApiKey
          ? "已识别到 API Key 并自动填入下方片段，复制即可测试。"
          : "如上方发放的是 CDK，请先在 redeem.teamsoclo.site 兑换为 sk- 开头 API Key 后替换占位符。",
        snippets,
      };
    }

    const baseUrl = isClaudeNg ? "https://api.nghimmo.com" : "https://gpt.teamsoclo.site";
    const redeemHost = isClaudeNg ? "api.nghimmo.com/redeem" : "redeem.teamsoclo.site";
    const snippets: SnippetEntry[] = [
      {
        key: "env",
        label: "export 环境变量",
        hint: isDirectApiKey
          ? "已自动填入本次交付的 API Key，适用于 Claude Code CLI 与兼容 SDK。"
          : `如上方发放的是兑换码，请先前往 ${redeemHost} 兑换成 API Key 后替换 YOUR_API_KEY。`,
        code: [
          "# macOS / Linux (bash / zsh)",
          `export ANTHROPIC_BASE_URL="${baseUrl}"`,
          `export ANTHROPIC_AUTH_TOKEN="${keyValue}"`,
          "",
          "# Windows PowerShell",
          `$env:ANTHROPIC_BASE_URL="${baseUrl}"`,
          `$env:ANTHROPIC_AUTH_TOKEN="${keyValue}"`,
        ].join("\n"),
      },
      {
        key: "config",
        label: "Claude Code settings.json",
        hint: "保存到 ~/.claude/settings.json（重启终端或 Claude Code 后生效）。",
        code: JSON.stringify(
          {
            env: {
              ANTHROPIC_BASE_URL: baseUrl,
              ANTHROPIC_AUTH_TOKEN: keyValue,
            },
          },
          null,
          2
        ),
      },
      {
        key: "curl",
        label: "curl 连通测试",
        hint: "验证 Anthropic 协议端点与令牌可用性。",
        code: [
          `curl -sS "${baseUrl}/v1/messages" \\`,
          '  -H "Content-Type: application/json" \\',
          '  -H "anthropic-version: 2023-06-01" \\',
          `  -H "x-api-key: ${keyValue}" \\`,
          `  -d '{"model":"claude-sonnet-4-5-20250929","max_tokens":32,"messages":[{"role":"user","content":"ping"}]}'`,
        ].join("\n"),
      },
    ];
    return {
      heading: "Claude Code / API 一键接入配置",
      baseUrl,
      redeemNote: isDirectApiKey
        ? "已识别到 API Key 并自动填入下方片段，复制即可测试。"
        : `如上方发放的是 CDK，请先在 ${redeemHost} 兑换为 API Key 后再替换 YOUR_API_KEY。`,
      snippets,
    };
  }, [skuKey, rawCredentialText]);

  if (!config) return null;

  const activeSnippet =
    config.snippets.find((item) => item.key === activeTab) ?? config.snippets[0];

  return (
    <div className="dev-snippets-card" data-testid="developer-api-snippets">
      <div className="row-between" style={{ gap: 10, flexWrap: "wrap" }}>
        <div className="row" style={{ gap: 8 }}>
          <Terminal size={16} aria-hidden="true" style={{ color: "#7e22ce" }} />
          <strong style={{ fontSize: 14 }}>{config.heading}</strong>
        </div>
        <span className="field-hint mono" style={{ fontSize: 12 }}>
          Base URL: {config.baseUrl}
        </span>
      </div>

      <p style={{ margin: 0, fontSize: 12.5, color: "var(--ink-3)" }}>{config.redeemNote}</p>

      <div className="row-between" style={{ gap: 10, flexWrap: "wrap" }}>
        <div className="dev-snippets-tabs" role="tablist" aria-label="开发者接入片段切换">
          {config.snippets.map((item) => (
            <button
              key={item.key}
              type="button"
              role="tab"
              aria-selected={activeSnippet.key === item.key}
              className={`dev-snippet-tab ${activeSnippet.key === item.key ? "is-active" : ""}`}
              onClick={() => setActiveTab(item.key)}
            >
              {item.label}
            </button>
          ))}
        </div>

        <CopyButton
          text={activeSnippet.code}
          label={`复制 ${activeSnippet.label}`}
          copiedLabel="已复制配置"
          toastMessage={`已复制 ${activeSnippet.label}`}
          variant="primary"
          size="sm"
        />
      </div>

      <pre className="dev-snippet-pre mono">
        <code>{activeSnippet.code}</code>
      </pre>
      <div className="field-hint" style={{ fontSize: 12 }}>
        {activeSnippet.hint}
      </div>
    </div>
  );
}
