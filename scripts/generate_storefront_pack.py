#!/usr/bin/env python3
"""Programmatic 10x Storefront Visual & Copy Pack Generator.

Renders 9 pixel-crisp storefront PNG assets via headless Chromium (2x DPR -> LANCZOS)
and emits a ready-to-publish multi-platform copy pack JSON (16688 / Taobao / Liandong
+ AI 店小蜜 Top-5 FAQ replies) aligned with docs/sku-and-copy-spec.md.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Callable

from PIL import Image
from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT_DIR = REPO_ROOT / ".local_data" / "work" / "storefront-pack"
SPEC_PATH = REPO_ROOT / "docs" / "sku-and-copy-spec.md"

BANNED_TERMS = [
    "要点1",
    "要点2",
    "要点3",
    "急单慎拍",
    "掉包",
    "死亡（DIE）",
    "死亡",
    "DIE",
    "9Router",
    "印度正规 UPI",
    "防呆",
    "防扯皮",
    "违者不保",
    "后果自负",
]

PUBLIC_IMAGE_FORBIDDEN_PATTERNS: list[tuple[str, str]] = [
    ("cross_platform_name", r"淘宝|16688|链动"),
    ("platform_goods_no", r"\bG\d{8}\b"),
    ("upstream_name", r"Canboso|FatBunny"),
    ("external_domain_or_url", r"https?://|nghimmo\.com|teamsoclo\.site|xiaomaoai\.me"),
    ("internal_metric", r"34\.9%|28\.2%|27\.8%|18\.8%|16\.9%"),
    ("ad_law_superlative", r"最适合|最省心|最高|极限|顶级|第一|唯一|全网|绝对|百分百|最优|永久|永不"),
]

AD_LAW_COPY_FORBIDDEN_PATTERNS: list[tuple[str, str]] = [
    ("ad_law_superlative", r"最适合|最省心|最高|极限|顶级|第一|唯一|全网|绝对|百分百|最优|永久|永不"),
]


def build_storefront_data(brand_name: str, brand_short: str) -> dict[str, Any]:
    skus: list[dict[str, Any]] = [
        {
            "sku_key": "ultra_shared_slot",
            "code_prefix": "U20S",
            "category": "Google Ultra 20x 专区",
            "status": "active",
            "goods_no_16688": "后台配置",
            "mobile_short_title": "Google Ultra 共享稳车 · 20x家庭组 30天保",
            "strict_platform_title": "Ultra 20x 共享车位 · 家庭组邀请 30天保",
            "price_reference_cny": "¥239.9（淘宝基准）",
            "fulfillment_flow": "google_ultra_slot",
            "delivery_format": "slot_invite",
            "warranty_summary": "30天套餐全保（非个人违规失效优先修复或按余天退）",
            "selling_points": [
                "官方家庭组邀请直入，自己邮箱使用更安全",
                "稳车 0 积分保底档，轻度体验高性价比",
                "一般 3-7 小时发出邀请，最晚 24 小时交付",
            ],
            "buyer_reminders": [
                "下单前确认 Gmail 近 12 个月未切换/退出家庭组",
                "请使用稳定常用个人网络环境登录使用",
            ],
        },
        {
            "sku_key": "ultra_shared_slot_random",
            "code_prefix": "U20R",
            "category": "Google Ultra 20x 专区",
            "status": "active",
            "goods_no_16688": "后台配置",
            "mobile_short_title": "Google Ultra 随机积分 · 20x家庭组 30天保",
            "strict_platform_title": "Ultra 20x 随机积分 · 家庭组邀请 30天保",
            "price_reference_cny": "¥239.9（淘宝基准）",
            "fulfillment_flow": "google_ultra_slot",
            "delivery_format": "slot_invite",
            "warranty_summary": "30天套餐全保",
            "selling_points": [
                "20x 共享家庭组车位，附带组内随机 Flow 积分",
                "自己邮箱收官方家庭组邀请，免换主号",
                "30 天套餐全保，一般 3-7 小时内发出邀请",
            ],
            "buyer_reminders": [
                "组内积分随车随机，对独享额度有硬需求建议选独享席位或整组",
                "确认 Gmail 无 12 个月家庭组冷却限制",
            ],
        },
        {
            "sku_key": "ultra_exclusive_slot",
            "code_prefix": "U20F",
            "category": "Google Ultra 20x 专区",
            "status": "active",
            "goods_no_16688": "后台配置",
            "mobile_short_title": "Google Ultra 全额独享 · 反重力专席 30天保",
            "strict_platform_title": "Ultra 20x 全额独享席 · 反重力专用 30天保",
            "price_reference_cny": "后台/渠道核价",
            "fulfillment_flow": "google_ultra_slot",
            "delivery_format": "slot_invite",
            "warranty_summary": "30天套餐全保（换绑服务按 38 元/次计费）",
            "selling_points": [
                "100% 独享整组 20x 额度，不与他人拼配额",
                "专供 Antigravity（反重力）高频开发场景",
                "30 天套餐全保，一般 3-7 小时完成拉组",
            ],
            "buyer_reminders": [
                "专用于 Antigravity，请勿用于 VEO3 或 Flow 消耗",
                "下单前请先确认 Gmail 无 12 个月家庭组冷却",
            ],
        },
        {
            "sku_key": "ultra_exclusive_admin",
            "code_prefix": "U20E",
            "category": "Google Ultra 20x 专区",
            "status": "active",
            "goods_no_16688": "G80111131",
            "mobile_short_title": "Google Ultra 独享整组 · VIP直连 5席管理员",
            "strict_platform_title": "Ultra 20x 独享整组 · VIP直连 5席30TB",
            "price_reference_cny": "¥859.9（淘宝）/ ¥899.9（16688）",
            "fulfillment_flow": "exclusive_admin",
            "delivery_format": "store_email",
            "warranty_summary": "30天套餐全保 · VIP 优先通道直连",
            "selling_points": [
                "VIP 优先通道直连进组，告别漫长中转等待",
                "自己 Gmail 做家庭组管理员，1 席权益承载 + 可自拉 4 位亲友",
                "整组独享 30TB 云盘 + 25,000 Flow 积分 + Antigravity 满血额度",
                "提货页 4 步直通指引 + VIP 优先直连极速交付（3-7h，最晚 24h），30 天套餐全保",
            ],
            "buyer_reminders": [
                "建组前在 Google 付款中心仅关闭付款资料，千万不要删除已绑银行卡",
                "确保管理员 Gmail 近 12 个月未切换/退出家庭组且无生效订阅",
            ],
        },
        {
            "sku_key": "gpt_plus_apple",
            "code_prefix": "GPTA",
            "category": "ChatGPT 旗舰会员专区",
            "status": "active",
            "goods_no_16688": "G92514493",
            "mobile_short_title": "ChatGPT Plus 精选版 · 独享月卡 内置2FA",
            "strict_platform_title": "G Plus 精选独享月卡 · 30天全保 内置2FA",
            "price_reference_cny": "¥62.9（16688）/ ¥63.9（链动）",
            "fulfillment_flow": "direct_account",
            "delivery_format": "email_pass",
            "warranty_summary": "30天全保",
            "selling_points": [
                "VIP PRO 精选高稳定独享成品号，一人一号不拼车",
                "24h 自助秒发，提货页内置 2FA 实时一键取 6 位验证码",
                "30 天套餐全保，稳定省心",
            ],
            "buyer_reminders": [
                "请使用稳定常用个人网络环境单人登录，避免多人共用",
            ],
        },
        {
            "sku_key": "gpt_plus_ggpay",
            "code_prefix": "GPTG",
            "category": "ChatGPT 旗舰会员专区",
            "status": "active",
            "goods_no_16688": "G81569337",
            "mobile_short_title": "ChatGPT Plus 标准版 · 独享月卡 内置2FA",
            "strict_platform_title": "G Plus 标准独享月卡 · 30天全保 内置2FA",
            "price_reference_cny": "¥56.9（16688）/ ¥57.9（链动）",
            "fulfillment_flow": "direct_account",
            "delivery_format": "email_pass",
            "warranty_summary": "30天全保",
            "selling_points": [
                "高性价比独享成品月卡，24h 现货秒发",
                "提货页内置 2FA 实时取码，无需额外装验证器",
                "30 天套餐全保，支持代理阶梯供货",
            ],
            "buyer_reminders": [
                "建议在个人常用设备与稳定网络环境下使用",
            ],
        },
        {
            "sku_key": "gpt_pro_100",
            "code_prefix": "GPTP",
            "category": "ChatGPT 旗舰会员专区",
            "status": "active",
            "goods_no_16688": "G43648209",
            "mobile_short_title": "ChatGPT Pro 100 月卡 · 10x升级 7天双保",
            "strict_platform_title": "G Pro 100 独享月卡 · 10x升级 7天双保",
            "price_reference_cny": "¥549.99（全渠道统一）",
            "fulfillment_flow": "direct_account",
            "delivery_format": "email_pass",
            "warranty_summary": "交付起 7 天双保",
            "selling_points": [
                "10x 个人高阶推理与 Codex 权益，单人独享成品号",
                "24 小时内人工现配交付，缺货自动全额退款",
                "享交付起 7 天双保，提货页支持实时查进度与内置 2FA",
            ],
            "buyer_reminders": [
                "人工现配排单处理中不支持中途取消，缺货自动全额退",
                "仅含会员订阅权益，不含 API Credits",
            ],
        },
        {
            "sku_key": "gpt_pro_200",
            "code_prefix": "GP2H",
            "category": "ChatGPT 旗舰会员专区",
            "status": "active",
            "goods_no_16688": "G31635133",
            "mobile_short_title": "ChatGPT Pro 200 月卡 · 20x旗舰 24h现配",
            "strict_platform_title": "G Pro 200 旗舰月卡 · 20x配额 24h现配",
            "price_reference_cny": "¥828（16688）/ ¥838（链动）",
            "fulfillment_flow": "direct_account",
            "delivery_format": "email_pass",
            "warranty_summary": "交付起 24 小时套餐订阅与首登保障（不含违规封号）",
            "selling_points": [
                "20x 进阶旗舰独享，Work & Codex 无 5 小时窗口限额",
                "部分支持 Ultrafast 极速响应，重度科研与编程优选",
                "24 小时内人工现配交付，缺货自动全额退，内置 2FA 一键取码",
            ],
            "buyer_reminders": [
                "交付起 24 小时内保障首登可用与套餐订阅正常，不含违规或共享触发的风控",
                "排单处理中不支持取消，不含 API Credits",
            ],
        },
        {
            "sku_key": "gpt_pro_500",
            "code_prefix": "GP5H",
            "category": "ChatGPT 旗舰会员专区",
            "status": "active",
            "goods_no_16688": "G51169465",
            "mobile_short_title": "ChatGPT Pro 500 月卡 · 50x顶配 24h现配",
            "strict_platform_title": "G Pro 500 顶配月卡 · 50x满血 24h现配",
            "price_reference_cny": "¥1488（16688）/ ¥1498（链动）",
            "fulfillment_flow": "direct_account",
            "delivery_format": "email_pass",
            "warranty_summary": "交付起 24 小时套餐订阅与首登保障（不含违规封号）",
            "selling_points": [
                "50x 满血顶配独享，原生全量支持 Ultrafast 极速模式",
                "Work & Codex 无 5 小时限额，高吞吐旗舰首选",
                "24 小时内人工现配交付，缺货自动全额退，内置 2FA 一键取码",
            ],
            "buyer_reminders": [
                "交付起 24 小时内保障首登可用与套餐订阅正常，不含违规或共享触发的风控",
                "排单处理中不支持取消，不含 API Credits",
            ],
        },
        {
            "sku_key": "gmail_ytb_trial",
            "code_prefix": "GMLY",
            "category": "效率设计 & 稳定邮箱",
            "status": "active",
            "goods_no_16688": "G73725925",
            "mobile_short_title": "Gmail 精养稳定号 · 含YTB试用 现货秒发",
            "strict_platform_title": "谷歌邮箱精养稳定版 · 含试用资格 24h首登保",
            "price_reference_cny": "按实盘/汇率浮动",
            "fulfillment_flow": "direct_account",
            "delivery_format": "email_pass",
            "warranty_summary": "24小时首登保障",
            "selling_points": [
                "手工精养稳定 Gmail，附带 YouTube 试用资格",
                "24h 现货秒发，提货页即时显示账密",
            ],
            "buyer_reminders": ["首登成功后建议及时完善辅助安全信息"],
        },
        {
            "sku_key": "gmail_new_recovery",
            "code_prefix": "GMLR",
            "category": "效率设计 & 稳定邮箱",
            "status": "active",
            "goods_no_16688": "G89861239",
            "mobile_short_title": "Gmail 独立新号 · 全设备可登 24h首登保",
            "strict_platform_title": "谷歌邮箱独立新号 · 全设备可登 24h首登保",
            "price_reference_cny": "¥9.5",
            "fulfillment_flow": "direct_account",
            "delivery_format": "email_pass",
            "warranty_summary": "24小时首登保障",
            "selling_points": [
                "手工精养 7-15 天独立新号，手机电脑全设备直登",
                "现货秒发，适合作为 AI 服务独立注册邮箱",
            ],
            "buyer_reminders": ["首次登录稳定后再绑定个人恢复信息"],
        },
        {
            "sku_key": "gmail_multi_trial",
            "code_prefix": "GMLM",
            "category": "效率设计 & 稳定邮箱",
            "status": "active",
            "goods_no_16688": "G77693778",
            "mobile_short_title": "Gmail 多资格稳定号 · 多订阅试用 现货秒发",
            "strict_platform_title": "谷歌邮箱多资格版 · 手工精养 24h首登保",
            "price_reference_cny": "按实盘/汇率浮动",
            "fulfillment_flow": "direct_account",
            "delivery_format": "email_pass",
            "warranty_summary": "24小时首登保障",
            "selling_points": [
                "支持多项官方订阅试用资格，现货秒发",
                "24 小时首登保障，提货即时可见账密",
            ],
            "buyer_reminders": ["试用权益以 Google 官方当下政策为准"],
        },
        {
            "sku_key": "gmail_old_ytb_trial",
            "code_prefix": "GMLO",
            "category": "效率设计 & 稳定邮箱",
            "status": "active",
            "goods_no_16688": "G90854840",
            "mobile_short_title": "Gmail 高权重老号 · 201X-202X 现货秒发",
            "strict_platform_title": "谷歌高权重老邮箱 · 含试用资格 24h首登保",
            "price_reference_cny": "按实盘/汇率浮动",
            "fulfillment_flow": "direct_account",
            "delivery_format": "email_pass",
            "warranty_summary": "24小时首登保障",
            "selling_points": [
                "201X-202X 高年份高权重老邮箱，稳定性更佳",
                "含试用资格，24h 现货秒发",
            ],
            "buyer_reminders": ["登录初期避免频繁切换设备与地区"],
        },
        {
            "sku_key": "capcut_pro_30d",
            "code_prefix": "CC30",
            "category": "效率设计 & 稳定邮箱",
            "status": "delisted",
            "goods_no_16688": "G14859982",
            "mobile_short_title": "CapCut Pro 个人月卡 · 30天全保 现货秒发",
            "strict_platform_title": "CapCut Pro 月卡 · 1手机1电脑 30天全保",
            "price_reference_cny": "¥28.9–¥29.9（当前下架）",
            "fulfillment_flow": "direct_account",
            "delivery_format": "email_pass",
            "warranty_summary": "30天全保（复架生效）",
            "selling_points": [
                "CapCut Pro 个人版月卡，支持 1 台手机 + 1 台电脑登录",
                "复架后支持 24h 现货秒发与 30 天全保",
            ],
            "buyer_reminders": ["当前暂处下架状态，复架前请勿在店铺保留空栏"],
        },
        {
            "sku_key": "canva_pro_1m",
            "code_prefix": "CNVA",
            "category": "效率设计 & 稳定邮箱",
            "status": "active",
            "goods_no_16688": "后台配置",
            "mobile_short_title": "Canva Pro 团队月卡 · 秒发链接 30天全保",
            "strict_platform_title": "Canva 可画 Pro 月卡 · 邀请直通 30天全保",
            "price_reference_cny": "¥8.9–¥9.9",
            "fulfillment_flow": "direct_account",
            "delivery_format": "invite_link",
            "warranty_summary": "30天全保",
            "selling_points": [
                "24h 秒发一次性官方团队邀请链接，点击即升级 Pro",
                "绑定自己的 Canva 账号，素材作品归属清晰",
            ],
            "buyer_reminders": ["点击链接前先在浏览器登录您要开通的 Canva 账号"],
        },
        {
            "sku_key": "gpt_business_slot_1m",
            "code_prefix": "GPTB",
            "category": "ChatGPT 旗舰会员专区",
            "status": "active",
            "goods_no_16688": "G53821208",
            "mobile_short_title": "ChatGPT Business 席位 · 自己邮箱 30天全保",
            "strict_platform_title": "G Business 独享席位 · 自己邮箱 30天全保",
            "price_reference_cny": "¥106.9（16688）/ ¥109.9（链动）",
            "fulfillment_flow": "generic_slot",
            "delivery_format": "slot_invite",
            "warranty_summary": "30天全保",
            "selling_points": [
                "用自己邮箱直收官方工作区邀请，无需切换陌生账号",
                "提交邮箱后系统自动发起邀请，通常数分钟内送达",
                "独享工作区席位，30 天全程保障",
            ],
            "buyer_reminders": [
                "提交邮箱若不慎填错，请于 2 小时内联系客服加急核查",
                "进组时请选择独立工作区，切勿将原个人空间直接合并迁移",
                "官方 Business 工作区暂不支持一键导出历史聊天记录，重要内容请随时本地备份",
            ],
        },
        {
            "sku_key": "gpt_business_slot_renewable",
            "code_prefix": "GPTR",
            "category": "ChatGPT 旗舰会员专区",
            "status": "active",
            "goods_no_16688": "G91799825",
            "mobile_short_title": "ChatGPT Business 可续费 · 自己邮箱 30天保",
            "strict_platform_title": "G Business 可续费席 · 自己邮箱 30天全保",
            "price_reference_cny": "¥149.9（16688）/ ¥154.9（链动）",
            "fulfillment_flow": "generic_slot",
            "delivery_format": "slot_invite",
            "warranty_summary": "30天全保 · 到期前可按月续费留工作区",
            "selling_points": [
                "支持到期前原位续费，长期保留团队工作区配置",
                "自己邮箱接收官方邀请，最晚 24 小时交付",
                "30 天全程保障，适合持续深度办公用户",
            ],
            "buyer_reminders": [
                "错填邮箱请于 2 小时内联系客服加急核查",
                "进组勿合并个人空间；工作区暂不支持一键导出聊天记录，请做好本地留存",
            ],
        },
        {
            "sku_key": "adobe_cc_account_1m",
            "code_prefix": "ADBA",
            "category": "效率设计 & 稳定邮箱",
            "status": "active",
            "goods_no_16688": "后台配置",
            "mobile_short_title": "Adobe CC 全套成品号 · 100GB云盘 30天保",
            "strict_platform_title": "Adobe CC 创意全套月卡 · 100GB云盘 30天保",
            "price_reference_cny": "¥99.9–¥105.0",
            "fulfillment_flow": "direct_account",
            "delivery_format": "adobe_3field",
            "warranty_summary": "30天全保",
            "selling_points": [
                "Photoshop / Premiere / Illustrator / AE 等全套正版可用",
                "含 100GB 云存储空间，支持 2 台设备登录，24h 现货秒发",
            ],
            "buyer_reminders": ["最多同时登录 2 台设备，换设备前请先退出旧设备"],
        },
        {
            "sku_key": "adobe_cc_slot_1m",
            "code_prefix": "ADBS",
            "category": "效率设计 & 稳定邮箱",
            "status": "active",
            "goods_no_16688": "后台配置",
            "mobile_short_title": "Adobe CC 团队席位 · 自己邮箱直充 30天保",
            "strict_platform_title": "Adobe CC 团队直充席 · 自己邮箱 30天全保",
            "price_reference_cny": "¥108.0–¥112.0",
            "fulfillment_flow": "generic_slot",
            "delivery_format": "slot_invite",
            "warranty_summary": "30天全保",
            "selling_points": [
                "直充自己 Adobe 邮箱，历史工程与云端预设无缝衔接",
                "官方团队席位邀请，最晚 24 小时交付，30 天全保",
            ],
            "buyer_reminders": ["下单时请准确填写已注册 Adobe 的个人邮箱"],
        },
        {
            "sku_key": "claude_api_10m",
            "code_prefix": "CL10",
            "category": "开发者 API 专线（Claude / Codex）",
            "status": "active",
            "goods_no_16688": "后台配置",
            "mobile_short_title": "Claude API 10M 额度 · VIP2直连 30天保",
            "strict_platform_title": "Claude 接口 10M 额度 · VIP2秒发 30天按余保",
            "price_reference_cny": "¥19.9–¥21.9",
            "fulfillment_flow": "direct_account",
            "delivery_format": "api_relay",
            "warranty_summary": "30天按未用额度比例保障",
            "selling_points": [
                "VIP2 稳定通道现货秒发，适合 Claude Code / IDE 轻度测试",
                "支持 Opus / Sonnet / Haiku 全系模型，在线实时查余",
            ],
            "buyer_reminders": ["请在兑换页自助激活密钥并妥善保管 API Key"],
            "endpoints": {
                "base_url": "https://api.nghimmo.com",
                "redeem_url": "https://api.nghimmo.com/redeem",
                "check_url": "https://api.nghimmo.com/check",
            },
        },
        {
            "sku_key": "claude_api_50m",
            "code_prefix": "CL50",
            "category": "开发者 API 专线（Claude / Codex）",
            "status": "active",
            "goods_no_16688": "后台配置",
            "mobile_short_title": "Claude API 50M 额度 · VIP2直连 30天保",
            "strict_platform_title": "Claude 接口 50M 额度 · VIP2秒发 30天按余保",
            "price_reference_cny": "¥39.9–¥42.9",
            "fulfillment_flow": "direct_account",
            "delivery_format": "api_relay",
            "warranty_summary": "30天按未用额度比例保障",
            "selling_points": [
                "VIP2 高性价比主力档，覆盖日常代码生成与重构",
                "现货秒发 CDK，自助兑换与实时查额一站直达",
            ],
            "buyer_reminders": ["请在兑换页自助激活密钥，避免泄露 Key 给第三方"],
            "endpoints": {
                "base_url": "https://api.nghimmo.com",
                "redeem_url": "https://api.nghimmo.com/redeem",
                "check_url": "https://api.nghimmo.com/check",
            },
        },
        {
            "sku_key": "claude_api_100m",
            "code_prefix": "CL1H",
            "category": "开发者 API 专线（Claude / Codex）",
            "status": "active",
            "goods_no_16688": "后台配置",
            "mobile_short_title": "Claude API 100M 额度 · VIP3高阶 30天保",
            "strict_platform_title": "Claude 接口 100M 额度 · VIP3秒发 30天按余保",
            "price_reference_cny": "¥79.9–¥83.9",
            "fulfillment_flow": "direct_account",
            "delivery_format": "api_relay",
            "warranty_summary": "30天按未用额度比例保障",
            "selling_points": [
                "VIP3 高阶稳定专线，高并发响应更快",
                "现货秒发 CDK，适合中重度 Agent / Claude Code 开发",
            ],
            "buyer_reminders": ["按页面说明在 redeem.teamsoclo.site 兑换并配置 Base URL"],
            "endpoints": {
                "base_url": "https://gpt.teamsoclo.site/",
                "redeem_url": "https://redeem.teamsoclo.site/",
                "check_url": "https://gpt.teamsoclo.site/check",
            },
        },
        {
            "sku_key": "claude_api_200m",
            "code_prefix": "CL2H",
            "category": "开发者 API 专线（Claude / Codex）",
            "status": "active",
            "goods_no_16688": "后台配置",
            "mobile_short_title": "Claude API 200M 额度 · VIP3高阶 30天保",
            "strict_platform_title": "Claude 接口 200M 额度 · VIP3秒发 30天按余保",
            "price_reference_cny": "¥109.0–¥115.0",
            "fulfillment_flow": "direct_account",
            "delivery_format": "api_relay",
            "warranty_summary": "30天按未用额度比例保障",
            "selling_points": [
                "VIP3 大额旗舰档，单价更省、长上下文会话无忧",
                "现货秒发 CDK，30 天按未用额度比例透明保障",
            ],
            "buyer_reminders": ["请妥善保管 API Key，并定期在查额页核对用量"],
            "endpoints": {
                "base_url": "https://gpt.teamsoclo.site/",
                "redeem_url": "https://redeem.teamsoclo.site/",
                "check_url": "https://gpt.teamsoclo.site/check",
            },
        },
        {
            "sku_key": "codex_api_10m",
            "code_prefix": "CX10",
            "category": "开发者 API 专线（Claude / Codex）",
            "status": "active",
            "goods_no_16688": "G92798949",
            "mobile_short_title": "Codex API 10M 额度 · VIP2直连 入门尝鲜",
            "strict_platform_title": "Codex 编程接口 10M · VIP2秒发 30天按余保",
            "price_reference_cny": "¥19.9（16688）/ ¥20.9（链动）",
            "fulfillment_flow": "direct_account",
            "delivery_format": "api_relay",
            "warranty_summary": "30天按未用额度比例保障",
            "selling_points": [
                "适配 Codex CLI / Cursor / OpenAI 兼容协议，入门零门槛",
                "覆盖 gpt-6.1-sol / gpt-6-sol / gpt-6-luna / gpt-5.6-sol",
            ],
            "buyer_reminders": ["提货后前往 redeem.teamsoclo.site 兑换 API Key"],
            "endpoints": {
                "base_url": "https://gpt.teamsoclo.site/v1",
                "redeem_url": "https://redeem.teamsoclo.site/",
                "check_url": "https://gpt.teamsoclo.site/check",
                "docs_url": "https://docs.teamsoclo.site/",
            },
        },
        {
            "sku_key": "codex_api_50m",
            "code_prefix": "CX50",
            "category": "开发者 API 专线（Claude / Codex）",
            "status": "active",
            "goods_no_16688": "G38521433",
            "mobile_short_title": "Codex API 50M 额度 · VIP2直连 日常开发",
            "strict_platform_title": "Codex 编程接口 50M · VIP2秒发 30天按余保",
            "price_reference_cny": "¥35.9（16688）/ ¥36.9（链动）",
            "fulfillment_flow": "direct_account",
            "delivery_format": "api_relay",
            "warranty_summary": "30天按未用额度比例保障",
            "selling_points": [
                "个人日常编程高频档，24h 现货秒发 CDK",
                "OpenAI 兼容接口即配即用，附中文配置文档",
            ],
            "buyer_reminders": ["支持在查额页随时查看剩余 Token 与有效期"],
            "endpoints": {
                "base_url": "https://gpt.teamsoclo.site/v1",
                "redeem_url": "https://redeem.teamsoclo.site/",
                "check_url": "https://gpt.teamsoclo.site/check",
                "docs_url": "https://docs.teamsoclo.site/",
            },
        },
        {
            "sku_key": "codex_api_100m",
            "code_prefix": "CX1H",
            "category": "开发者 API 专线（Claude / Codex）",
            "status": "active",
            "goods_no_16688": "G85115512",
            "mobile_short_title": "Codex API 100M 额度 · VIP2直连 高频主推",
            "strict_platform_title": "Codex 编程接口 100M · VIP2秒发 30天按余保",
            "price_reference_cny": "¥56.9（16688）/ ¥58.9（链动）",
            "fulfillment_flow": "direct_account",
            "delivery_format": "api_relay",
            "warranty_summary": "30天按未用额度比例保障",
            "selling_points": [
                "全店最热销开发者档位，单价与额度黄金平衡",
                "VIP2 高并发直连通道，稳定驱动 Codex CLI / IDE",
                "现货秒发 CDK，30 天按未用额度比例保障",
            ],
            "buyer_reminders": ["兑换后请把 Base URL 配置为 https://gpt.teamsoclo.site/v1"],
            "endpoints": {
                "base_url": "https://gpt.teamsoclo.site/v1",
                "redeem_url": "https://redeem.teamsoclo.site/",
                "check_url": "https://gpt.teamsoclo.site/check",
                "docs_url": "https://docs.teamsoclo.site/",
            },
        },
        {
            "sku_key": "codex_api_200m",
            "code_prefix": "CX2H",
            "category": "开发者 API 专线（Claude / Codex）",
            "status": "active",
            "goods_no_16688": "G21892203",
            "mobile_short_title": "Codex API 200M 额度 · VIP2直连 重度工程",
            "strict_platform_title": "Codex 编程接口 200M · VIP2秒发 30天按余保",
            "price_reference_cny": "¥98.9（16688）/ ¥102.9（链动）",
            "fulfillment_flow": "direct_account",
            "delivery_format": "api_relay",
            "warranty_summary": "30天按未用额度比例保障",
            "selling_points": [
                "200M 充沛 Token 池，适合大型仓库重构与自动化脚本",
                "VIP2 高并发低延迟直连，现货秒发",
            ],
            "buyer_reminders": ["兑换即生效，30 天内随时在线查额"],
            "endpoints": {
                "base_url": "https://gpt.teamsoclo.site/v1",
                "redeem_url": "https://redeem.teamsoclo.site/",
                "check_url": "https://gpt.teamsoclo.site/check",
                "docs_url": "https://docs.teamsoclo.site/",
            },
        },
        {
            "sku_key": "codex_api_500m",
            "code_prefix": "CX5H",
            "category": "开发者 API 专线（Claude / Codex）",
            "status": "active",
            "goods_no_16688": "G44342808",
            "mobile_short_title": "Codex API 500M 额度 · VIP2直连 团队旗舰",
            "strict_platform_title": "Codex 编程接口 500M · VIP2秒发 30天按余保",
            "price_reference_cny": "¥159.9（16688）/ ¥165.9（链动）",
            "fulfillment_flow": "direct_account",
            "delivery_format": "api_relay",
            "warranty_summary": "30天按未用额度比例保障",
            "selling_points": [
                "500M 超大工程配额，每百万 Token 综合成本更低",
                "现货秒发 CDK，支持代理批量拿货与开发团队常备",
            ],
            "buyer_reminders": ["适合高强度连续编码团队，请按文档妥善保管密钥"],
            "endpoints": {
                "base_url": "https://gpt.teamsoclo.site/v1",
                "redeem_url": "https://redeem.teamsoclo.site/",
                "check_url": "https://gpt.teamsoclo.site/check",
                "docs_url": "https://docs.teamsoclo.site/",
            },
        },
        {
            "sku_key": "elevenlabs_131k",
            "code_prefix": "EL13",
            "category": "效率设计 & 稳定邮箱",
            "status": "delisted",
            "goods_no_16688": "后台配置",
            "mobile_short_title": "Vibi.Pro 131K 语音 · 长期积分 现货秒发",
            "strict_platform_title": "AI语音 Vibi.Pro 131K · 长期积分 现货秒发",
            "price_reference_cny": "¥29.9–¥31.9（当前下架）",
            "fulfillment_flow": "direct_account",
            "delivery_format": "voucher",
            "warranty_summary": "激活码长期有效（复架生效）",
            "selling_points": ["Vibi.Pro 语音合成 131K 积分激活码，无月度过期限制"],
            "buyer_reminders": ["当前暂处下架状态，复架后再上架展示"],
        },
        {
            "sku_key": "elevenlabs_300k",
            "code_prefix": "EL30",
            "category": "效率设计 & 稳定邮箱",
            "status": "delisted",
            "goods_no_16688": "后台配置",
            "mobile_short_title": "Vibi.Pro 300K 语音 · 长期积分 现货秒发",
            "strict_platform_title": "AI语音 Vibi.Pro 300K · 长期积分 现货秒发",
            "price_reference_cny": "¥55.9–¥58.9（当前下架）",
            "fulfillment_flow": "direct_account",
            "delivery_format": "voucher",
            "warranty_summary": "激活码长期有效（复架生效）",
            "selling_points": ["Vibi.Pro 语音合成 300K 积分激活码，无月度过期限制"],
            "buyer_reminders": ["当前暂处下架状态，复架后再上架展示"],
        },
        {
            "sku_key": "elevenlabs_1m",
            "code_prefix": "EL1M",
            "category": "效率设计 & 稳定邮箱",
            "status": "delisted",
            "goods_no_16688": "后台配置",
            "mobile_short_title": "Vibi.Pro 1M 语音 · 长期积分 现货秒发",
            "strict_platform_title": "AI语音 Vibi.Pro 1M · 长期积分 现货秒发",
            "price_reference_cny": "¥119.0–¥125.0（当前下架）",
            "fulfillment_flow": "direct_account",
            "delivery_format": "voucher",
            "warranty_summary": "激活码长期有效（复架生效）",
            "selling_points": ["Vibi.Pro 语音合成 1M 积分激活码，无月度过期限制"],
            "buyer_reminders": ["当前暂处下架状态，复架后再上架展示"],
        },
    ]

    store_announcements = {
        "16688": {
            "title": f"{brand_name} 全店升级 · 31 款 AI 正版直供 · 独享 VIP 极速通道 & Pro 200/500 上新",
            "body": (
                f"欢迎光临 {brand_name}！全店已完成 24h 自助提货与通道升级：\n"
                "1. Google Ultra 20x 独享整组已升级 VIP 优先直连：自己 Gmail 做家庭组管理员（1 席权益承载 + 自拉 4 席亲友），"
                "共享 30TB 云盘 + 25,000 Flow 积分，30 天套餐全保，直连排单更快更省心！\n"
                "2. ChatGPT Pro 200 / Pro 500 旗舰独享全新上架：20x / 50x 个人高阶推理与 Codex 权益，"
                "24 小时内人工现配交付（缺货自动全额退），享交付起 24 小时套餐订阅与首登保障（不含违规封号），内置 2FA 一键取码。\n"
                "3. 开发者 API 24h 秒发：Claude API（VIP2 10M/50M 原生协议；VIP3 100M/200M 高阶通道）与 "
                "Codex API VIP2（10M–500M，100M 高频主推）全系现货秒发 CDK（提货页附完整 Base URL、兑换与查额指引），30 天按未用额度比例保障。\n"
                "4. 高效提货与代理合作：下单即领兑换码自助提货，支持实时查进度与内置 2FA 取码；全品类开放代理阶梯价与白标 API 对接，欢迎咨询合作。"
            ),
        },
        "taobao": {
            "title": f"{brand_short} · 24h 自助秒发 · Google Ultra VIP 独享整组 & ChatGPT Pro 旗舰全系",
            "body": (
                f"欢迎来到 {brand_short}！下单后系统 24 小时自动发送兑换码，打开提货页一键查进度、领账密并内置 2FA 实时取验证码：\n"
                "• Google Ultra 20x：提供共享稳车 / 随机积分 / 反重力全额独享席 / 独享整组（5 席管理员 · VIP 优先直连 · 30TB + 25K 积分 · 30 天全保）；\n"
                "• ChatGPT 全系：Plus 独享月卡（现货秒发+30 天全保）、Business 自己邮箱席位（含可续费版）、Pro 100（7 天双保）与新款 Pro 200 / Pro 500 旗舰独享（24h 现配，缺货自动全额退）；\n"
                "• 开发者 API & 效率设计：Claude / Codex API 现货秒发 CDK，Canva Pro 与 Adobe CC 全套 30 天全保。\n"
                "买前小贴士：Google 家庭组请先确认账号近 12 个月未切换家庭组；独享整组仅关闭付款资料、切勿删除银行卡；Business 错填邮箱请 2 小时内联系客服加急核查。"
            ),
        },
        "liandong": {
            "title": f"{brand_name} · 自助发卡与全品类代理直供（Pro 200/500 & Ultra VIP 通道已上线）",
            "body": (
                f"{brand_name} 店铺公告：全线对接 24h 自动化发卡与提货系统，现货类秒发、现配类透明查进度：\n"
                "★ 新品推荐：ChatGPT Pro 200（20x · ¥838）/ Pro 500（50x 原生全量 Ultrafast · ¥1498）已上线，24 小时内人工现配，缺货自动全额退款；\n"
                "★ 通道升级：Google Ultra 20x 独享整组全面切换 VIP 优先直连通道，5 席管理员 + 30TB + 25K 积分，30 天套餐全保；\n"
                "★ 开发者热销：Codex API VIP2（10M–500M，¥20.9 起）与 Claude API（VIP2 api.nghimmo.com / VIP3 teamsoclo.site）全系现货秒发；\n"
                "★ 代理招募：支持阶梯供货价与自动化提货对接，下单前可先查看商品对比图快速选档。"
            ),
        },
    }

    top5_faq_xiaomi = [
        {
            "id": "faq_1_shared_vs_exclusive",
            "topic": "共享车位 vs 全额独享席位 vs 独享整组区别",
            "buyer_share_pct": 34.9,
            "trigger_keywords": ["共享", "独享", "区别", "整组", "管理员", "车位", "怎么选", "几个席位"],
            "quick_reply_xiaomi": (
                "三档核心区别：①共享车位（¥239.9起）加入店铺家庭组体验 Ultra 20x，性价比高；"
                "②全额独享席（Antigravity 专用）100% 独享完整 20x 额度不拼车，勿用于 VEO3/Flow；"
                "③独享整组 VIP 直连（5 席管理员）自己 Gmail 当组长，1 席权益承载+可拉 4 位亲友，共享 30TB+25,000 Flow 积分，30 天全保更省心。"
            ),
            "standard_reply_qianniu": (
                "您好，Google Ultra 20x 三档核心区别在于「额度归属、积分云盘与是否可拉亲友」：\n"
                "① 共享车位（稳车 / 随机积分）：加入店铺家庭组体验 20x，高性价比之选，适合轻度体验（稳车 0 积分保底，随机款含组内随机 Flow 积分）；\n"
                "② 全额独享席位（Antigravity 专用）：100% 独享整组 20x 额度，不与他人拼额度，专供 Antigravity 高频开发（请勿用于 VEO3/Flow）；\n"
                "③ 独享整组（5 席管理员 · VIP 优先直连）：用您自己的 Gmail 当管理员，除 1 席权益承载外还可自拉 4 位自己人，共享 30TB 云盘 + 25,000 Flow 积分，已升级 VIP 优先直连通道，30 天套餐全保。"
            ),
        },
        {
            "id": "faq_2_warranty_refund",
            "topic": "质保期限、失效修复与退款边界",
            "buyer_share_pct": 28.2,
            "trigger_keywords": ["质保", "售后", "掉线", "失效", "封号", "退款", "保多久", "缺货"],
            "quick_reply_xiaomi": (
                "各品类保障透明：①Ultra/Plus/Business/Adobe/Canva/API 均享 30 天保障（非个人违规失效优先修复，无法修复按余天或未用额度比例退）；"
                "②Pro 100 享 7 天双保；Pro 200/500 享交付起 24 小时套餐订阅与首登保（不含违规封号）；③现配类缺货自动全额退，未核销兑换码不扣费。"
            ),
            "standard_reply_qianniu": (
                "您好，店铺全系保障期限均在商品页清晰写明：\n"
                "• 30 天套餐全保（Google Ultra 各档、ChatGPT Plus/Business、Adobe、Canva、Claude/Codex API）：非个人违规或泄露导致的权益失效优先免费修复/补发，确实无法修复按剩余天数或未用额度比例退款；\n"
                "• ChatGPT Pro 100：享交付起 7 天双保；ChatGPT Pro 200 / 500：享交付起 24 小时套餐订阅与首登保障（保障首登可用与 24h 内套餐正常，不含多人共享、改密或异常环境触发的账号风控）；\n"
                "• 排单现配商品如遇缺货自动全额退款，未核销兑换码不产生扣费，您可放心下单。"
            ),
        },
        {
            "id": "faq_3_quota_models_env",
            "topic": "Antigravity / Claude / Gemini / Codex 额度与使用环境",
            "buyer_share_pct": 27.8,
            "trigger_keywords": ["反重力", "Antigravity", "额度", "模型", "Claude", "Codex", "网络", "节点", "API"],
            "quick_reply_xiaomi": (
                "额度与接口速览：①反重力高频开发推荐 Ultra 全额独享席或独享整组 VIP；"
                "②GPT Pro 100/200/500 对应 10x/20x/50x 推理额度（Pro 500 原生全量 Ultrafast），不含 API Credits；"
                "③Claude API VIP2 地址 api.nghimmo.com，Codex API VIP2 地址 gpt.teamsoclo.site/v1；建议使用稳定常用个人网络环境单人登录。"
            ),
            "standard_reply_qianniu": (
                "您好，核心额度与环境建议如下：\n"
                "• Antigravity / Gemini：Google Ultra 20x 均支持对应高阶功能（实际配额以官方实时为准），高频反重力开发推荐「全额独享席」或「独享整组 VIP」；\n"
                "• ChatGPT Pro 100 / 200 / 500：分别对应 10x / 20x / 50x 个人推理配额，Work 与 Codex 无 5 小时窗口限额（Pro 200 部分支持 Ultrafast，Pro 500 原生全量支持），均不含 API Credits；\n"
                "• 开发者 API：Claude API（VIP2 https://api.nghimmo.com，VIP3 https://redeem.teamsoclo.site）覆盖 Opus/Sonnet/Haiku；Codex API（https://gpt.teamsoclo.site/v1）覆盖 gpt-6.1-sol / gpt-6-sol / gpt-6-luna / gpt-5.6-sol；\n"
                "• 建议使用稳定、干净的常用个人网络环境单人登录，避免频繁跨区切换或多人共用。"
            ),
        },
        {
            "id": "faq_4_google_precheck",
            "topic": "下单前 Google 账号准备（付款资料与 12 个月家庭组冷却）",
            "buyer_share_pct": 18.8,
            "trigger_keywords": ["付款资料", "家庭组", "冷却", "12个月", "删卡", "准备", "进不了组", "管理员怎么操作"],
            "quick_reply_xiaomi": (
                "下单 Google Ultra 前花 10 秒查 2 项：①确认 Gmail 近 12 个月未切换/退出家庭组且无生效订阅；"
                "②购买「独享整组」需在 Google 付款中心仅关闭付款资料（千万不要删除银行卡！），再按提货页 4 步邀请店铺邮箱并提交管理员 Gmail，进入 VIP 优先直连。"
            ),
            "standard_reply_qianniu": (
                "您好，下单 Google Ultra 家庭组前只需核对两项即可一次顺利进组：\n"
                "① 12 个月家庭组冷却检查：确认用于进组（或当管理员）的 Gmail 近 12 个月内未切换或退出过其他家庭组，且当前没有生效中的 Google 付费订阅；\n"
                "② 独享整组管理员必看：请在 Google 付款中心「关闭付款资料」后再建家庭组——特别提醒：只需关闭付款资料，千万不要删除绑定的银行卡；完成后按提货页 4 步邀请店铺会员邮箱并提交管理员 Gmail，即可走 VIP 优先直连通道交付。"
            ),
        },
        {
            "id": "faq_5_pricing_tiers_agent",
            "topic": "各档位价格参考与代理白标对接",
            "buyer_share_pct": 16.9,
            "trigger_keywords": ["多少钱", "价格", "价目表", "Pro 200", "Pro 500", "代理", "白标", "批发", "怎么买"],
            "quick_reply_xiaomi": (
                "主力参考价（以下单页为准）：GPT Plus ¥56.9起｜Business 自己邮箱 ¥106.9起｜Pro 100/200/500 对应 ¥549.99/¥828/¥1488 档｜"
                "Google Ultra 共享 ¥239.9起 / 独享整组 VIP ¥859.9–¥899.9｜Claude & Codex API ¥19.9起现货秒发。支持代理阶梯价与白标对接，回复「代理对接」获取报价。"
            ),
            "standard_reply_qianniu": (
                "您好，店铺热销主力档位参考如下（实时售价以下单页为准）：\n"
                "• ChatGPT 系列：Plus 独享月卡 ¥56.9 起（秒发+内置 2FA）｜Business 自己邮箱 ¥106.9 起（可续费版 ¥149.9 起）｜Pro 100 / 200 / 500 旗舰独享 ¥549.99 / ¥828 / ¥1488 档（24h 现配）；\n"
                "• Google Ultra 20x：共享车位 ¥239.9 起｜独享整组（5 席管理员 · VIP 优先直连 · 30TB + 25K 积分）¥859.9–¥899.9 档；\n"
                "• 开发者 API（现货秒发）：Claude API 10M ¥19.9 起 / 50M ¥39.9 起 / 100M ¥79.9 起｜Codex API VIP2 10M ¥19.9 起 / 100M 热销主推 ¥56.9 起；\n"
                "• 代理与白标合作：全品类支持自助分销阶梯价与自动发卡提货对接，如需合作请直接留言「代理对接」。"
            ),
        },
    ]

    return {
        "schema_version": "2026.12.15-storefront-10x-v1",
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "brand": {
            "display_name": brand_name,
            "short_name": brand_short,
            "redeem_portal_label": "24h 自助提货 · 内置 2FA",
            "brand_unification_note": "已统一主品牌为「瑕蝶 AI 源头直供」（简称「瑕蝶 AI」），提货域名 xiaomaoai.me 保持不变，代理白标页保持纯中性。",
        },
        "store_announcements": store_announcements,
        "sku_count": len(skus),
        "skus": skus,
        "top5_faq_xiaomi": top5_faq_xiaomi,
        "post_purchase_api_guides": {
            "compliance_notice": (
                "外链域名仅限用于提货页、发货卡片、售后接入文档与客服答疑，"
                "严禁直接粘贴到 16688 / 淘宝公开商品主图、详情对比图或首页公告，避免触发跨平台导流判定。"
            ),
            "claude_api_vip2": {
                "skus": ["claude_api_10m", "claude_api_50m"],
                "base_url": "https://api.nghimmo.com",
                "redeem_url": "https://api.nghimmo.com/redeem",
                "check_url": "https://api.nghimmo.com/check",
                "supported_clients": ["Claude Code", "Cursor", "Cline", "Cherry Studio"],
            },
            "claude_api_vip3": {
                "skus": ["claude_api_100m", "claude_api_200m"],
                "base_url": "https://gpt.teamsoclo.site/",
                "redeem_url": "https://redeem.teamsoclo.site/",
                "check_url": "https://gpt.teamsoclo.site/check",
                "supported_clients": ["Claude Code", "Cursor", "Cline", "Cherry Studio"],
            },
            "codex_api_vip2": {
                "skus": ["codex_api_10m", "codex_api_50m", "codex_api_100m", "codex_api_200m", "codex_api_500m"],
                "base_url": "https://gpt.teamsoclo.site/v1",
                "redeem_url": "https://redeem.teamsoclo.site/",
                "check_url": "https://gpt.teamsoclo.site/check",
                "docs_url": "https://docs.teamsoclo.site/",
                "supported_clients": ["Codex CLI", "OpenAI 兼容 SDK", "Cursor", "Windsurf"],
            },
        },
        "category_cleanup_plan": {
            "recommended_categories": [
                "Google Ultra 20x 专区",
                "ChatGPT 旗舰会员专区",
                "开发者 API 专线（Claude / Codex）",
                "效率设计 & 稳定邮箱",
            ],
            "empty_categories_to_remove": {
                "16688": ["谷歌邮箱（0）", "Google Ultra 直充（0）", "未分类（0）"],
                "liandong": ["谷歌 Gmail 独享邮箱（0）", "其余共 0 种商品空分类"],
            },
            "temporarily_hidden_delisted_skus": [
                "capcut_pro_30d",
                "elevenlabs_131k",
                "elevenlabs_300k",
                "elevenlabs_1m",
            ],
        },
        "resolved_decisions": [
            {
                "id": "brand_name_unification",
                "title": "跨平台主品牌名统一",
                "decision": "统一主品牌为「瑕蝶 AI 源头直供」（简称「瑕蝶 AI」），提货域名 xiaomaoai.me 保持不变，代理白标保持纯中性。",
            },
            {
                "id": "gpt_pro_100_price_alignment",
                "title": "ChatGPT Pro 100（G43648209）跨端价差对齐",
                "decision": "全渠道统一标价 ¥549.99。",
            },
        ],
    }


def scan_banned_terms(text: str, label: str) -> list[str]:
    hits = [term for term in BANNED_TERMS if term in text]
    if hits:
        raise ValueError(f"Banned terms detected in {label}: {hits}")
    return hits


def scan_public_image_compliance(visible_text: str, label: str) -> None:
    scan_banned_terms(visible_text, label)
    violations: list[str] = []
    for rule_name, pattern in PUBLIC_IMAGE_FORBIDDEN_PATTERNS:
        matches = sorted(set(re.findall(pattern, visible_text)))
        if matches:
            violations.append(f"{rule_name}={matches}")
    if violations:
        raise ValueError(f"Public image compliance gate failed for {label}: {'; '.join(violations)}")


def scan_copy_ad_law(text: str, label: str) -> None:
    scan_banned_terms(text, label)
    violations: list[str] = []
    for rule_name, pattern in AD_LAW_COPY_FORBIDDEN_PATTERNS:
        matches = sorted(set(re.findall(pattern, text)))
        if matches:
            violations.append(f"{rule_name}={matches}")
    if violations:
        raise ValueError(f"Ad-law copy check failed for {label}: {'; '.join(violations)}")


def _font_uri(filename: str) -> str:
    font_path = Path("C:/Windows/Fonts") / filename
    return font_path.as_uri() if font_path.exists() else ""


def base_css(width: int, height: int) -> str:
    noto_uri = _font_uri("NotoSansSC-VF.ttf")
    consola_uri = _font_uri("consola.ttf")
    consolab_uri = _font_uri("consolab.ttf")
    font_faces = ""
    if noto_uri:
        font_faces += f"""
@font-face {{
  font-family: 'StoreNotoSC';
  src: url('{noto_uri}') format('truetype');
  font-weight: 100 900;
  font-style: normal;
}}
"""
    if consola_uri:
        font_faces += f"""
@font-face {{
  font-family: 'StoreMono';
  src: url('{consola_uri}') format('truetype');
  font-weight: 400;
  font-style: normal;
}}
"""
    if consolab_uri:
        font_faces += f"""
@font-face {{
  font-family: 'StoreMono';
  src: url('{consolab_uri}') format('truetype');
  font-weight: 700;
  font-style: normal;
}}
"""
    return f"""
{font_faces}
:root {{
  --bg-base: #F4EEF9;
  --ink: #1E182B;
  --ink-soft: #4F4563;
  --ink-muted: #766B8A;
  --orchid: #9333EA;
  --violet: #7C3AED;
  --magenta: #EC4899;
  --grad-brand: linear-gradient(135deg, #7C3AED 0%, #9333EA 50%, #EC4899 100%);
  --grad-soft: linear-gradient(135deg, rgba(124,58,237,0.12) 0%, rgba(236,72,153,0.12) 100%);
  --glass: rgba(255, 255, 255, 0.90);
  --glass-strong: rgba(255, 255, 255, 0.96);
  --border-glass: rgba(147, 51, 234, 0.16);
  --border-subtle: rgba(30, 24, 43, 0.08);
  --shadow-card: 0 18px 40px -20px rgba(88, 28, 135, 0.22), 0 4px 14px -4px rgba(30, 24, 43, 0.06);
  --shadow-featured: 0 24px 52px -18px rgba(147, 51, 234, 0.34), 0 8px 20px -6px rgba(236, 72, 153, 0.16);
  --emerald: #047857;
  --emerald-bg: #ECFDF5;
  --emerald-border: rgba(5, 150, 105, 0.24);
  --amber: #B45309;
  --amber-bg: #FFFBEB;
  --amber-border: rgba(217, 119, 6, 0.26);
  --indigo: #4338CA;
  --indigo-bg: #EEF2FF;
  --indigo-border: rgba(79, 70, 229, 0.22);
}}
* {{
  box-sizing: border-box;
  margin: 0;
  padding: 0;
}}
html, body {{
  width: {width}px;
  height: {height}px;
  overflow: hidden;
  background: var(--bg-base);
  color: var(--ink);
  font-family: 'StoreNotoSC', 'Noto Sans SC', 'Microsoft YaHei UI', 'Microsoft YaHei', sans-serif;
  -webkit-font-smoothing: antialiased;
  text-rendering: geometricPrecision;
}}
.canvas {{
  position: relative;
  width: {width}px;
  height: {height}px;
  overflow: hidden;
  background:
    radial-gradient(circle at 12% 10%, rgba(192, 132, 252, 0.32) 0%, rgba(192, 132, 252, 0) 44%),
    radial-gradient(circle at 88% 14%, rgba(244, 114, 182, 0.24) 0%, rgba(244, 114, 182, 0) 42%),
    radial-gradient(circle at 76% 90%, rgba(167, 139, 250, 0.24) 0%, rgba(167, 139, 250, 0) 46%),
    radial-gradient(circle at 16% 88%, rgba(251, 207, 232, 0.30) 0%, rgba(251, 207, 232, 0) 42%),
    linear-gradient(150deg, #FBF8FF 0%, #F4EEF9 54%, #F8EFFA 100%);
}}
.canvas::before {{
  content: '';
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(rgba(124, 58, 237, 0.042) 1px, transparent 1px),
    linear-gradient(90deg, rgba(124, 58, 237, 0.042) 1px, transparent 1px);
  background-size: 40px 40px;
  pointer-events: none;
}}
.content {{
  position: relative;
  z-index: 2;
  width: 100%;
  height: 100%;
}}
.mono {{
  font-family: 'StoreMono', Consolas, monospace;
}}
.grad-text {{
  background: var(--grad-brand);
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
}}
.glass-card {{
  background: var(--glass);
  border: 1.5px solid var(--border-glass);
  border-radius: 24px;
  box-shadow: var(--shadow-card);
}}
.pill {{
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 7px 16px;
  border-radius: 999px;
  font-size: 16px;
  font-weight: 700;
  line-height: 1.2;
  white-space: nowrap;
}}
.pill-brand {{
  background: var(--grad-brand);
  color: #FFFFFF;
  box-shadow: 0 8px 20px -8px rgba(147, 51, 234, 0.55);
}}
.pill-soft {{
  background: rgba(255, 255, 255, 0.90);
  color: #6B21A8;
  border: 1.5px solid rgba(147, 51, 234, 0.22);
}}
.pill-emerald {{
  background: var(--emerald-bg);
  color: var(--emerald);
  border: 1.5px solid var(--emerald-border);
}}
.pill-amber {{
  background: var(--amber-bg);
  color: var(--amber);
  border: 1.5px solid var(--amber-border);
}}
.pill-indigo {{
  background: var(--indigo-bg);
  color: var(--indigo);
  border: 1.5px solid var(--indigo-border);
}}
.brand-mark {{
  display: inline-flex;
  align-items: center;
  gap: 10px;
  padding: 8px 18px 8px 12px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.92);
  border: 1.5px solid rgba(147, 51, 234, 0.18);
  box-shadow: 0 6px 18px -10px rgba(88, 28, 135, 0.25);
  font-size: 18px;
  font-weight: 800;
  color: var(--ink);
}}
.brand-dot {{
  width: 28px;
  height: 28px;
  border-radius: 10px;
  background: var(--grad-brand);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #FFFFFF;
  flex-shrink: 0;
}}
"""


def svg_icon(name: str, size: int = 22, color: str = "currentColor") -> str:
    icons = {
        "spark": (
            '<path d="M12 3l2.2 5.8L20 11l-5.8 2.2L12 19l-2.2-5.8L4 11l5.8-2.2L12 3z" '
            'stroke="currentColor" stroke-width="2" stroke-linejoin="round" fill="none"/>'
        ),
        "bolt": (
            '<path d="M13 2L4 14h7l-1 8 9-12h-7l1-8z" '
            'stroke="currentColor" stroke-width="2" stroke-linejoin="round" fill="none"/>'
        ),
        "shield": (
            '<path d="M12 3l7 3v6c0 4.5-3 7.8-7 9-4-1.2-7-4.5-7-9V6l7-3z" '
            'stroke="currentColor" stroke-width="2" stroke-linejoin="round" fill="none"/>'
            '<path d="M9 12.2l2 2 4.2-4.4" stroke="currentColor" stroke-width="2" '
            'stroke-linecap="round" stroke-linejoin="round" fill="none"/>'
        ),
        "users": (
            '<circle cx="9" cy="8" r="3" stroke="currentColor" stroke-width="2" fill="none"/>'
            '<path d="M3.5 18.5c.6-3 2.8-4.5 5.5-4.5s4.9 1.5 5.5 4.5" stroke="currentColor" stroke-width="2" stroke-linecap="round" fill="none"/>'
            '<circle cx="16.5" cy="9" r="2.3" stroke="currentColor" stroke-width="1.8" fill="none"/>'
            '<path d="M15.8 14.2c2.1.3 3.7 1.6 4.2 4.3" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" fill="none"/>'
        ),
        "cloud": (
            '<path d="M7 18h10a4 4 0 0 0 .8-7.9A5.5 5.5 0 0 0 7.2 8.7 3.8 3.8 0 0 0 7 18z" '
            'stroke="currentColor" stroke-width="2" stroke-linejoin="round" fill="none"/>'
        ),
        "key": (
            '<circle cx="8" cy="14" r="4" stroke="currentColor" stroke-width="2" fill="none"/>'
            '<path d="M11.2 11.2L20 3m-3 3l2.5 2.5M14.5 8.5L17 11" stroke="currentColor" '
            'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" fill="none"/>'
        ),
        "terminal": (
            '<rect x="3" y="4" width="18" height="16" rx="3" stroke="currentColor" stroke-width="2" fill="none"/>'
            '<path d="M7.5 9.5l3 2.5-3 2.5M12.5 14.5h4" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" fill="none"/>'
        ),
        "check": (
            '<circle cx="12" cy="12" r="9" stroke="currentColor" stroke-width="2" fill="none"/>'
            '<path d="M8.5 12.2l2.3 2.3 4.8-5" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" fill="none"/>'
        ),
        "clock": (
            '<circle cx="12" cy="12" r="9" stroke="currentColor" stroke-width="2" fill="none"/>'
            '<path d="M12 7.5V12l3 2" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" fill="none"/>'
        ),
        "layers": (
            '<path d="M12 3l9 4.8-9 4.8-9-4.8L12 3z" stroke="currentColor" stroke-width="2" stroke-linejoin="round" fill="none"/>'
            '<path d="M3 12.5l9 4.8 9-4.8M3 16.7l9 4.8 9-4.8" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" fill="none"/>'
        ),
        "crown": (
            '<path d="M3.5 17.5L5 7.5l4.5 4 2.5-5 2.5 5 4.5-4 1.5 10h-17z" '
            'stroke="currentColor" stroke-width="2" stroke-linejoin="round" fill="none"/>'
        ),
        "cpu": (
            '<rect x="7" y="7" width="10" height="10" rx="2" stroke="currentColor" stroke-width="2" fill="none"/>'
            '<path d="M9.5 3.5V7M14.5 3.5V7M9.5 17v3.5M14.5 17v3.5M3.5 9.5H7M3.5 14.5H7M17 9.5h3.5M17 14.5h3.5" '
            'stroke="currentColor" stroke-width="2" stroke-linecap="round" fill="none"/>'
        ),
        "alert": (
            '<path d="M12 3.5L21 19.5H3L12 3.5z" stroke="currentColor" stroke-width="2" stroke-linejoin="round" fill="none"/>'
            '<path d="M12 9.5v4.5M12 17h.01" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" fill="none"/>'
        ),
    }
    body = icons[name]
    return (
        f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" '
        f'style="color:{color};display:inline-block;vertical-align:middle;flex-shrink:0;" '
        f'xmlns="http://www.w3.org/2000/svg">{body}</svg>'
    )


def wrap_html(title: str, width: int, height: int, extra_css: str, body_html: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>{html.escape(title)}</title>
<style>
{base_css(width, height)}
{extra_css}
</style>
</head>
<body>
<div class="canvas">
  <div class="content">
    {body_html}
  </div>
</div>
</body>
</html>
"""


def render_01_store_banner(data: dict[str, Any]) -> str:
    brand = html.escape(data["brand"]["display_name"])
    extra_css = """
.wrap {
  display: grid;
  grid-template-columns: 1.24fr 1fr;
  gap: 36px;
  padding: 40px 56px;
  height: 100%;
  align-items: center;
}
.left {
  display: flex;
  flex-direction: column;
  gap: 20px;
}
.top-row {
  display: flex;
  align-items: center;
  gap: 14px;
}
.hero-title {
  font-size: 56px;
  font-weight: 900;
  line-height: 1.14;
  letter-spacing: -0.02em;
}
.hero-sub {
  font-size: 22px;
  font-weight: 500;
  color: var(--ink-soft);
  line-height: 1.5;
  max-width: 900px;
}
.trust-row {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-top: 6px;
}
.trust-chip {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 10px 16px;
  border-radius: 14px;
  background: rgba(255, 255, 255, 0.92);
  border: 1.5px solid rgba(147, 51, 234, 0.16);
  font-size: 16px;
  font-weight: 700;
  color: var(--ink);
  box-shadow: 0 8px 18px -12px rgba(88, 28, 135, 0.22);
}
.right-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  grid-template-rows: 1fr 1fr;
  gap: 18px;
  height: 100%;
}
.bento {
  padding: 20px 22px 18px;
  border-radius: 22px;
  background: rgba(255, 255, 255, 0.92);
  border: 1.5px solid rgba(147, 51, 234, 0.16);
  box-shadow: var(--shadow-card);
  display: flex;
  flex-direction: column;
  justify-content: space-between;
}
.bento.featured {
  background: linear-gradient(155deg, rgba(255,255,255,0.98) 0%, rgba(245,232,255,0.95) 100%);
  border: 2px solid rgba(147, 51, 234, 0.42);
  box-shadow: var(--shadow-featured);
}
.bento-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.bento-tag {
  font-size: 13px;
  font-weight: 800;
  padding: 4px 10px;
  border-radius: 999px;
}
.bento-title {
  font-size: 23px;
  font-weight: 900;
  color: var(--ink);
  margin-top: 10px;
  line-height: 1.25;
}
.bento-desc {
  font-size: 15px;
  color: var(--ink-soft);
  line-height: 1.45;
  margin-top: 6px;
}
.bento-foot {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px solid rgba(30, 24, 43, 0.08);
}
.bento-price {
  font-size: 24px;
  font-weight: 900;
  color: var(--violet);
}
.bento-sla {
  font-size: 13px;
  font-weight: 700;
  color: var(--emerald);
}
"""
    body = f"""
<div class="wrap">
  <div class="left" data-check-fit="1">
    <div class="top-row">
      <div class="brand-mark">
        <span class="brand-dot">{svg_icon("layers", 17, "#FFFFFF")}</span>
        <span>{brand}</span>
      </div>
      <span class="pill pill-brand">{svg_icon("bolt", 16, "#FFFFFF")} 全店通道与履约 10x 升级</span>
    </div>
    <h1 class="hero-title">全品类 <span class="grad-text">31 款 AI 正版直供</span><br/>24h 自助秒发 · 透明保障</h1>
    <p class="hero-sub">
      独享整组全面切换 VIP 优先直连通道 · ChatGPT Pro 200 / 500 旗舰现配上线<br/>
      统一提货页实时查进度 + 内置 2FA 一键取码 · 全品类支持代理阶梯供货与白标 API
    </p>
    <div class="trust-row">
      <div class="trust-chip">{svg_icon("bolt", 18, "#9333EA")} 24h 自助秒发 / 进度透明</div>
      <div class="trust-chip">{svg_icon("crown", 18, "#EC4899")} 独享整组 VIP 优先直连</div>
      <div class="trust-chip">{svg_icon("shield", 18, "#059669")} 分档透明质保 / 缺货自动全退</div>
      <div class="trust-chip">{svg_icon("terminal", 18, "#4338CA")} 代理白标 API 对接</div>
    </div>
  </div>
  <div class="right-grid">
    <div class="bento featured" data-check-fit="1">
      <div>
        <div class="bento-head">
          <span class="bento-tag" style="background:var(--grad-brand);color:#fff;">VIP 优先通道</span>
          {svg_icon("crown", 22, "#9333EA")}
        </div>
        <div class="bento-title">Google Ultra 20x</div>
        <div class="bento-desc">共享车位 · 反重力独享 · 5 席独立整组（30TB + 25K 积分）</div>
      </div>
      <div class="bento-foot">
        <span class="bento-price">¥239.9 起</span>
        <span class="bento-sla">30 天套餐全保</span>
      </div>
    </div>
    <div class="bento" data-check-fit="1">
      <div>
        <div class="bento-head">
          <span class="bento-tag" style="background:#FCE7F3;color:#BE185D;">Pro 200 / 500 上新</span>
          {svg_icon("cpu", 22, "#EC4899")}
        </div>
        <div class="bento-title">ChatGPT 全系旗舰</div>
        <div class="bento-desc">Plus 独享月卡 · Business 自己邮箱 · Pro 100 / 200 / 500 高配推理</div>
      </div>
      <div class="bento-foot">
        <span class="bento-price">¥56.9 起</span>
        <span class="bento-sla">内置 2FA 取码</span>
      </div>
    </div>
    <div class="bento" data-check-fit="1">
      <div>
        <div class="bento-head">
          <span class="bento-tag" style="background:var(--indigo-bg);color:var(--indigo);">开发者专线</span>
          {svg_icon("terminal", 22, "#4338CA")}
        </div>
        <div class="bento-title">Claude & Codex API</div>
        <div class="bento-desc">VIP2 / VIP3 高并发直连，适配 Claude Code / Codex CLI / Cursor</div>
      </div>
      <div class="bento-foot">
        <span class="bento-price">¥19.9 起</span>
        <span class="bento-sla">现货秒发 CDK</span>
      </div>
    </div>
    <div class="bento" data-check-fit="1">
      <div>
        <div class="bento-head">
          <span class="bento-tag" style="background:var(--emerald-bg);color:var(--emerald);">创意与稳定邮箱</span>
          {svg_icon("cloud", 22, "#059669")}
        </div>
        <div class="bento-title">设计软件 & Gmail</div>
        <div class="bento-desc">Adobe CC 100GB 全套 · Canva Pro 秒发邀请 · 精养独立 Gmail</div>
      </div>
      <div class="bento-foot">
        <span class="bento-price">¥8.9 起</span>
        <span class="bento-sla">24h 自助交付</span>
      </div>
    </div>
  </div>
</div>
"""
    return wrap_html("Store Banner", 1920, 600, extra_css, body)


def render_02_compare_google_ultra(data: dict[str, Any]) -> str:
    brand = html.escape(data["brand"]["short_name"])
    extra_css = """
.page {
  padding: 40px 44px 36px;
  height: 100%;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 20px;
}
.header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 20px;
}
.h-title {
  font-size: 46px;
  font-weight: 900;
  line-height: 1.15;
  letter-spacing: -0.02em;
}
.h-sub {
  font-size: 20px;
  color: var(--ink-soft);
  margin-top: 8px;
  font-weight: 500;
}
.cols {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 18px;
  flex: 1;
}
.tier {
  background: var(--glass);
  border: 1.5px solid var(--border-glass);
  border-radius: 24px;
  box-shadow: var(--shadow-card);
  padding: 22px 18px 20px;
  display: flex;
  flex-direction: column;
  position: relative;
}
.tier.vip {
  background: linear-gradient(165deg, #FFFFFF 0%, #F7ECFF 58%, #FDF2F8 100%);
  border: 2.5px solid #9333EA;
  box-shadow: var(--shadow-featured);
}
.ribbon {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 12px;
  border-radius: 999px;
  font-size: 13px;
  font-weight: 800;
  margin-bottom: 10px;
  width: fit-content;
}
.t-name {
  font-size: 24px;
  font-weight: 900;
  line-height: 1.2;
  color: var(--ink);
}
.t-code {
  font-size: 13px;
  font-weight: 700;
  color: var(--ink-muted);
  margin-top: 4px;
}
.t-price-box {
  margin: 14px 0 12px;
  padding: 12px 14px;
  border-radius: 16px;
  background: rgba(147, 51, 234, 0.06);
  border: 1px solid rgba(147, 51, 234, 0.12);
}
.tier.vip .t-price-box {
  background: var(--grad-brand);
  color: #FFFFFF;
  border-color: transparent;
}
.t-price {
  font-size: 30px;
  font-weight: 900;
  line-height: 1.1;
  white-space: nowrap;
}
.t-price-note {
  font-size: 13px;
  margin-top: 4px;
  opacity: 0.88;
  font-weight: 600;
}
.spec-list {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 11px;
  flex: 1;
  margin: 4px 0 6px;
}
.spec-row {
  padding-bottom: 11px;
  border-bottom: 1px dashed rgba(30, 24, 43, 0.10);
}
.spec-row:last-child {
  border-bottom: none;
  padding-bottom: 0;
}
.spec-k {
  font-size: 12.5px;
  font-weight: 700;
  color: var(--ink-muted);
  margin-bottom: 3px;
}
.spec-v {
  font-size: 15.8px;
  font-weight: 700;
  color: var(--ink);
  line-height: 1.42;
}
.spec-v.em {
  color: #7E22CE;
  font-weight: 800;
}
.fit-badge {
  margin-top: 14px;
  padding: 12px 13px;
  border-radius: 14px;
  background: rgba(30, 24, 43, 0.045);
  font-size: 14px;
  font-weight: 700;
  color: var(--ink-soft);
  line-height: 1.42;
}
.tier.vip .fit-badge {
  background: rgba(147, 51, 234, 0.11);
  color: #6B21A8;
}
.footer-bar {
  display: grid;
  grid-template-columns: 1.3fr 1fr;
  gap: 16px;
}
.notice-box {
  padding: 16px 20px;
  border-radius: 18px;
  display: flex;
  align-items: center;
  gap: 14px;
  font-size: 15.5px;
  line-height: 1.45;
  font-weight: 600;
}
"""
    body = f"""
<div class="page">
  <div class="header">
    <div>
      <div style="display:flex;align-items:center;gap:12px;margin-bottom:10px;">
        <span class="pill pill-brand">{svg_icon("layers", 15, "#FFFFFF")} 一图看懂 · 4 档核心差异一图选清</span>
        <span class="pill pill-soft">{brand} · 源头直供选档卡</span>
      </div>
      <h1 class="h-title">Google Ultra <span class="grad-text">x20 四档选购对比</span></h1>
      <p class="h-sub">按「额度归属 · 积分云盘 · 席位人数 · 交付通道」一眼选出更适合你的版本</p>
    </div>
    <div class="pill pill-emerald" style="font-size:15px;padding:10px 16px;margin-top:6px;">
      {svg_icon("shield", 17, "#047857")} 自己 Gmail 使用 · 全档 30 天全保
    </div>
  </div>

  <div class="cols">
    <div class="tier" data-check-fit="1">
      <div>
        <span class="ribbon" style="background:#F3E8FF;color:#7E22CE;">高性价比体验</span>
        <div class="t-name">共享稳车位</div>
        <div class="t-code mono">SKU: U20S · 家庭组邀请</div>
        <div class="t-price-box">
          <div class="t-price">¥239.9 起</div>
          <div class="t-price-note">整月席位 · 实时价以下单页为准</div>
        </div>
      </div>
      <div class="spec-list">
        <div class="spec-row"><div class="spec-k">额度归属</div><div class="spec-v">家庭组共享 20x 额度</div></div>
        <div class="spec-row"><div class="spec-k">可用席位</div><div class="spec-v">1 个个人席位（自己邮箱）</div></div>
        <div class="spec-row"><div class="spec-k">Flow 积分 & 云盘</div><div class="spec-v">0 积分保底（稳车优先）</div></div>
        <div class="spec-row"><div class="spec-k">Antigravity / Gemini</div><div class="spec-v">支持日常轻中度使用</div></div>
        <div class="spec-row"><div class="spec-k">交付时效</div><div class="spec-v">3-7 小时邀请，最晚 24h</div></div>
        <div class="spec-row"><div class="spec-k">保障与换绑</div><div class="spec-v">30 天套餐全保 · 异常免费修</div></div>
      </div>
      <div class="fit-badge">适合：想低成本体验 Ultra 20x 的个人日常用户</div>
    </div>

    <div class="tier" data-check-fit="1">
      <div>
        <span class="ribbon" style="background:#FCE7F3;color:#BE185D;">含随机积分</span>
        <div class="t-name">共享随机积分</div>
        <div class="t-code mono">SKU: U20R · 家庭组邀请</div>
        <div class="t-price-box">
          <div class="t-price">¥239.9 起</div>
          <div class="t-price-note">整月席位 · 实时价以下单页为准</div>
        </div>
      </div>
      <div class="spec-list">
        <div class="spec-row"><div class="spec-k">额度归属</div><div class="spec-v">家庭组共享 20x 额度</div></div>
        <div class="spec-row"><div class="spec-k">可用席位</div><div class="spec-v">1 个个人席位（自己邮箱）</div></div>
        <div class="spec-row"><div class="spec-k">Flow 积分 & 云盘</div><div class="spec-v">附带组内随机 Flow 积分</div></div>
        <div class="spec-row"><div class="spec-k">Antigravity / Gemini</div><div class="spec-v">支持日常轻中度使用</div></div>
        <div class="spec-row"><div class="spec-k">交付时效</div><div class="spec-v">3-7 小时邀请，最晚 24h</div></div>
        <div class="spec-row"><div class="spec-k">保障与换绑</div><div class="spec-v">30 天套餐全保 · 异常免费修</div></div>
      </div>
      <div class="fit-badge">适合：希望附带少量随机视频/创意积分的体验用户</div>
    </div>

    <div class="tier" data-check-fit="1">
      <div>
        <span class="ribbon" style="background:var(--indigo-bg);color:var(--indigo);">反重力开发者专席</span>
        <div class="t-name">全额独享席位</div>
        <div class="t-code mono">SKU: U20F · Antigravity专用</div>
        <div class="t-price-box">
          <div class="t-price" style="font-size:26px;">渠道核价</div>
          <div class="t-price-note">下单页实时显示 · 30 天保</div>
        </div>
      </div>
      <div class="spec-list">
        <div class="spec-row"><div class="spec-k">额度归属</div><div class="spec-v em">100% 独享整组 20x 额度</div></div>
        <div class="spec-row"><div class="spec-k">可用席位</div><div class="spec-v">1 席独享（不与他人拼车）</div></div>
        <div class="spec-row"><div class="spec-k">使用边界</div><div class="spec-v">专供 Antigravity（勿用 Flow）</div></div>
        <div class="spec-row"><div class="spec-k">算力稳定性</div><div class="spec-v em">全额独立算力，拒绝拼车波动</div></div>
        <div class="spec-row"><div class="spec-k">交付时效</div><div class="spec-v">3-7 小时邀请，最晚 24h</div></div>
        <div class="spec-row"><div class="spec-k">保障与换绑</div><div class="spec-v">30 天全保 · 换绑 38 元/次</div></div>
      </div>
      <div class="fit-badge">适合：高频写代码、拒绝共享波动的反重力深度开发者</div>
    </div>

    <div class="tier vip" data-check-fit="1">
      <div>
        <span class="ribbon" style="background:var(--grad-brand);color:#fff;">{svg_icon("crown", 13, "#FFFFFF")} 旗舰首选 · VIP 优先直连</span>
        <div class="t-name">独享整组管理员</div>
        <div class="t-code mono">SKU: U20E · 自己邮箱管理员</div>
        <div class="t-price-box">
          <div class="t-price">¥859.9 起</div>
          <div class="t-price-note">整组月付 · 实时价以下单页为准</div>
        </div>
      </div>
      <div class="spec-list">
        <div class="spec-row"><div class="spec-k">额度归属</div><div class="spec-v em">整组 100% 独立归您掌控</div></div>
        <div class="spec-row"><div class="spec-k">可用席位</div><div class="spec-v em">5 席自管（1 承载+拉 4 亲友）</div></div>
        <div class="spec-row"><div class="spec-k">Flow 积分 & 云盘</div><div class="spec-v em">30TB 超大云盘 + 25,000 积分</div></div>
        <div class="spec-row"><div class="spec-k">交付通道</div><div class="spec-v em">VIP 优先直连 · 自己邮箱管理</div></div>
        <div class="spec-row"><div class="spec-k">交付时效</div><div class="spec-v">VIP 优先排单 · 3-7h 极速交付</div></div>
        <div class="spec-row"><div class="spec-k">保障与换绑</div><div class="spec-v">30 天全保 · 无法修按余天退</div></div>
      </div>
      <div class="fit-badge">适合：重度 AI 工作者 / 工作室 / 亲友拼车，一步到位更省心</div>
    </div>
  </div>

  <div class="footer-bar">
    <div class="notice-box" style="background:var(--amber-bg);border:1.5px solid var(--amber-border);color:#78350F;">
      {svg_icon("alert", 26, "#D97706")}
      <div><strong>买前 10 秒必查：</strong>确认进组 Gmail 近 12 个月未切换/退出家庭组，且无生效订阅；<strong>独享整组仅关闭 Google 付款资料，千万不要删除已绑银行卡！</strong></div>
    </div>
    <div class="notice-box" style="background:rgba(255,255,255,0.92);border:1.5px solid var(--border-glass);color:var(--ink);">
      {svg_icon("shield", 26, "#059669")}
      <div><strong>透明售后：</strong>全档享 30 天套餐全保，非个人违规失效优先免费修复，无法修复按剩余天数退款。</div>
    </div>
  </div>
</div>
"""
    return wrap_html("Compare Google Ultra", 1200, 1200, extra_css, body)


def render_03_compare_gpt_flagship(data: dict[str, Any]) -> str:
    brand = html.escape(data["brand"]["short_name"])
    extra_css = """
.page {
  padding: 38px 40px 34px;
  height: 100%;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 18px;
}
.header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
}
.h-title {
  font-size: 45px;
  font-weight: 900;
  line-height: 1.15;
  letter-spacing: -0.02em;
}
.h-sub {
  font-size: 19px;
  color: var(--ink-soft);
  margin-top: 8px;
}
.grid5 {
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 14px;
  flex: 1;
}
.card {
  background: var(--glass);
  border: 1.5px solid var(--border-glass);
  border-radius: 22px;
  box-shadow: var(--shadow-card);
  padding: 18px 15px 16px;
  display: flex;
  flex-direction: column;
}
.card.pro200 {
  background: linear-gradient(165deg, #FFFFFF 0%, #FAF5FF 64%, #FDF2F8 100%);
  border: 2px solid rgba(147, 51, 234, 0.55);
}
.card.pro500 {
  background: linear-gradient(165deg, #FFFFFF 0%, #F3E8FF 54%, #FCE7F3 100%);
  border: 2.5px solid #9333EA;
  box-shadow: var(--shadow-featured);
}
.badge {
  display: inline-block;
  padding: 4px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 800;
  margin-bottom: 8px;
}
.c-title {
  font-size: 22px;
  font-weight: 900;
  line-height: 1.2;
}
.c-sub {
  font-size: 12.5px;
  color: var(--ink-muted);
  font-weight: 700;
  margin-top: 3px;
}
.price-box {
  margin: 12px 0 12px;
  padding: 11px 12px;
  border-radius: 14px;
  background: rgba(124, 58, 237, 0.07);
}
.card.pro500 .price-box {
  background: var(--grad-brand);
  color: #FFFFFF;
}
.p-main {
  font-size: 24px;
  font-weight: 900;
  line-height: 1.12;
  white-space: nowrap;
}
.p-note {
  font-size: 11.5px;
  margin-top: 4px;
  opacity: 0.88;
  font-weight: 600;
}
.rows {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 10px;
  flex: 1;
  margin: 4px 0 6px;
}
.r {
  padding-bottom: 10px;
  border-bottom: 1px dashed rgba(30, 24, 43, 0.10);
}
.r:last-child {
  border-bottom: none;
  padding-bottom: 0;
}
.rk {
  font-size: 12px;
  font-weight: 700;
  color: var(--ink-muted);
  margin-bottom: 3px;
}
.rv {
  font-size: 14.4px;
  font-weight: 700;
  color: var(--ink);
  line-height: 1.4;
}
.rv.hi {
  color: #7E22CE;
  font-weight: 800;
}
.rv.ok {
  color: var(--emerald);
  font-weight: 800;
}
.foot-tag {
  margin-top: 12px;
  padding: 11px 11px;
  border-radius: 12px;
  background: rgba(30, 24, 43, 0.045);
  font-size: 13px;
  font-weight: 700;
  color: var(--ink-soft);
  line-height: 1.4;
}
.card.pro500 .foot-tag {
  background: rgba(147, 51, 234, 0.12);
  color: #6B21A8;
}
.bottom-notes {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
}
.bn {
  padding: 15px 18px;
  border-radius: 18px;
  display: flex;
  align-items: center;
  gap: 12px;
  font-size: 14.5px;
  line-height: 1.45;
  font-weight: 600;
}
"""
    body = f"""
<div class="page">
  <div class="header">
    <div>
      <div style="display:flex;align-items:center;gap:12px;margin-bottom:9px;">
        <span class="pill pill-brand">{svg_icon("cpu", 15, "#FFFFFF")} 全系 5 档对比 · Pro 200 / 500 上新</span>
        <span class="pill pill-soft">{brand} · 自助提货与内置 2FA</span>
      </div>
      <h1 class="h-title">ChatGPT <span class="grad-text">全系旗舰档位对比</span></h1>
      <p class="h-sub">从个人 Plus 到 50x 满血 Pro 500 · 配额、交付方式与售后边界一张图写透</p>
    </div>
    <div class="pill pill-emerald" style="font-size:14.5px;padding:10px 15px;margin-top:6px;">
      {svg_icon("check", 16, "#047857")} 现货秒发 / 现配缺货自动全退
    </div>
  </div>

  <div class="grid5">
    <div class="card" data-check-fit="1">
      <div>
        <span class="badge" style="background:#ECFDF5;color:#047857;">现货秒发</span>
        <div class="c-title">Plus 月卡</div>
        <div class="c-sub">标准版 / 精选版</div>
        <div class="price-box">
          <div class="p-main">¥56.9 起</div>
          <div class="p-note">精选版 ¥62.9 起</div>
        </div>
      </div>
      <div class="rows">
        <div class="r"><div class="rk">账号形态</div><div class="rv">一人独享成品号</div></div>
        <div class="r"><div class="rk">核心额度</div><div class="rv">官方标准 Plus 全功能</div></div>
        <div class="r"><div class="rk">响应通道</div><div class="rv">标准优先响应通道</div></div>
        <div class="r"><div class="rk">交付与 2FA</div><div class="rv ok">24h 秒发 · 内置 2FA</div></div>
        <div class="r"><div class="rk">保障边界</div><div class="rv ok">30 天套餐全保</div></div>
        <div class="r"><div class="rk">使用提醒</div><div class="rv">密码登录 · 勿改密共享</div></div>
      </div>
      <div class="foot-tag">适合：日常问答、写作与轻度编程的个人首选</div>
    </div>

    <div class="card" data-check-fit="1">
      <div>
        <span class="badge" style="background:#EEF2FF;color:#4338CA;">自己邮箱直开</span>
        <div class="c-title">Business</div>
        <div class="c-sub">单月席 / 可续费席</div>
        <div class="price-box">
          <div class="p-main">¥106.9 起</div>
          <div class="p-note">可续费版 ¥149.9 起</div>
        </div>
      </div>
      <div class="rows">
        <div class="r"><div class="rk">账号形态</div><div class="rv hi">自己邮箱收官方邀请</div></div>
        <div class="r"><div class="rk">核心额度</div><div class="rv">团队级高配对话额度</div></div>
        <div class="r"><div class="rk">续费能力</div><div class="rv">可选按月原位续费版</div></div>
        <div class="r"><div class="rk">交付时效</div><div class="rv">数分钟发邀请，最晚 24h</div></div>
        <div class="r"><div class="rk">保障边界</div><div class="rv ok">30 天全保 · 2h 错邮核查</div></div>
        <div class="r"><div class="rk">数据留存</div><div class="rv">勿合并空间 · 自行备份</div></div>
      </div>
      <div class="foot-tag">适合：想用自己主力邮箱、长期稳定办公的用户</div>
    </div>

    <div class="card" data-check-fit="1">
      <div>
        <span class="badge" style="background:#F3E8FF;color:#7E22CE;">10x 进阶独享</span>
        <div class="c-title">Pro 100</div>
        <div class="c-sub">10x 升级版 · 7 天双保</div>
        <div class="price-box">
          <div class="p-main">¥549.99 起</div>
          <div class="p-note">实时价以下单页为准</div>
        </div>
      </div>
      <div class="rows">
        <div class="r"><div class="rk">账号形态</div><div class="rv">单人独享成品号</div></div>
        <div class="r"><div class="rk">推理 & Codex</div><div class="rv hi">10x 配额 · 无 5h 限额</div></div>
        <div class="r"><div class="rk">响应通道</div><div class="rv">官方高优先级响应</div></div>
        <div class="r"><div class="rk">交付时效</div><div class="rv">24h 人工现配 · 内置 2FA</div></div>
        <div class="r"><div class="rk">保障边界</div><div class="rv ok">交付起 7 天双保</div></div>
        <div class="r"><div class="rk">权益说明</div><div class="rv">不含 API Credits · 专享号</div></div>
      </div>
      <div class="foot-tag">适合：高频深度推理、科研与长周期写代码</div>
    </div>

    <div class="card pro200" data-check-fit="1">
      <div>
        <span class="badge" style="background:#FCE7F3;color:#BE185D;">20x 旗舰热销</span>
        <div class="c-title">Pro 200</div>
        <div class="c-sub">20x 旗舰 · 无 5h 限额</div>
        <div class="price-box">
          <div class="p-main">¥828 起</div>
          <div class="p-note">实时价以下单页为准</div>
        </div>
      </div>
      <div class="rows">
        <div class="r"><div class="rk">账号形态</div><div class="rv">单人独享成品号</div></div>
        <div class="r"><div class="rk">推理 & Codex</div><div class="rv hi">20x 配额 · 无 5h 限额</div></div>
        <div class="r"><div class="rk">Ultrafast</div><div class="rv hi">部分支持 Ultrafast 加速</div></div>
        <div class="r"><div class="rk">交付时效</div><div class="rv">24h 人工现配 · 内置 2FA</div></div>
        <div class="r"><div class="rk">保障边界</div><div class="rv">24h 套餐订阅与首登保*</div></div>
        <div class="r"><div class="rk">权益说明</div><div class="rv">不含 API Credits · 单人用</div></div>
      </div>
      <div class="foot-tag">适合：重度 AI 研发、Agent 与高强度工程开发</div>
    </div>

    <div class="card pro500" data-check-fit="1">
      <div>
        <span class="badge" style="background:var(--grad-brand);color:#fff;">50x 满血顶配</span>
        <div class="c-title">Pro 500</div>
        <div class="c-sub">50x 顶配 · 全量极速</div>
        <div class="price-box">
          <div class="p-main">¥1488 起</div>
          <div class="p-note">实时价以下单页为准</div>
        </div>
      </div>
      <div class="rows">
        <div class="r"><div class="rk">账号形态</div><div class="rv">单人独享顶配成品号</div></div>
        <div class="r"><div class="rk">推理 & Codex</div><div class="rv hi">50x 配额 · 无 5h 限额</div></div>
        <div class="r"><div class="rk">Ultrafast</div><div class="rv hi">原生全量支持 Ultrafast</div></div>
        <div class="r"><div class="rk">交付时效</div><div class="rv">24h 人工现配 · 内置 2FA</div></div>
        <div class="r"><div class="rk">保障边界</div><div class="rv">24h 套餐订阅与首登保*</div></div>
        <div class="r"><div class="rk">权益说明</div><div class="rv">不含 API Credits · 单人用</div></div>
      </div>
      <div class="foot-tag">适合：全天候高并发吞吐、高频多任务重度生产力</div>
    </div>
  </div>

  <div class="bottom-notes">
    <div class="bn" style="background:rgba(255,255,255,0.92);border:1.5px solid var(--border-glass);color:var(--ink);">
      {svg_icon("shield", 24, "#9333EA")}
      <div><strong>*Pro 200 / 500 透明保障说明：</strong>交付起 24 小时内保障首登可用与套餐订阅正常（不含多人共享、改密或异常环境触发的风控）；全系 Pro 均不含 API Credits，排单处理中不支持取消、缺货自动全额退。</div>
    </div>
    <div class="bn" style="background:var(--amber-bg);border:1.5px solid var(--amber-border);color:#78350F;">
      {svg_icon("alert", 24, "#D97706")}
      <div><strong>Business 席位贴心提示：</strong>错填邮箱请 2 小时内联系客服加急核查；入组切勿合并个人空间；官方工作区暂不支持一键导出聊天记录，重要对话请及时本地留存。</div>
    </div>
  </div>
</div>
"""
    return wrap_html("Compare ChatGPT Flagship", 1200, 1200, extra_css, body)


def render_04_compare_dev_api(data: dict[str, Any]) -> str:
    brand = html.escape(data["brand"]["short_name"])
    extra_css = """
.page {
  padding: 38px 42px 34px;
  height: 100%;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 18px;
}
.header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
}
.h-title {
  font-size: 46px;
  font-weight: 900;
  line-height: 1.15;
  letter-spacing: -0.02em;
}
.h-sub {
  font-size: 19.5px;
  color: var(--ink-soft);
  margin-top: 8px;
}
.panels {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 22px;
  flex: 1;
}
.panel {
  background: var(--glass);
  border: 1.5px solid var(--border-glass);
  border-radius: 24px;
  box-shadow: var(--shadow-card);
  padding: 24px 24px 20px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 14px;
}
.panel.codex {
  background: linear-gradient(160deg, #FFFFFF 0%, #F7ECFF 65%, #FDF2F8 100%);
  border: 2px solid rgba(147, 51, 234, 0.42);
  box-shadow: var(--shadow-featured);
}
.p-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.p-title {
  font-size: 30px;
  font-weight: 900;
  line-height: 1.2;
}
.p-meta {
  font-size: 14.5px;
  color: var(--ink-soft);
  margin-top: 4px;
  font-weight: 600;
}
.tbl {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0 7px;
}
.tbl th {
  text-align: left;
  font-size: 12.5px;
  color: var(--ink-muted);
  font-weight: 800;
  padding: 0 12px 2px;
}
.tbl td {
  background: rgba(255, 255, 255, 0.92);
  padding: 11px 12px;
  font-size: 15px;
  font-weight: 700;
  border-top: 1px solid rgba(30, 24, 43, 0.06);
  border-bottom: 1px solid rgba(30, 24, 43, 0.06);
}
.tbl td:first-child {
  border-left: 1px solid rgba(30, 24, 43, 0.06);
  border-radius: 12px 0 0 12px;
}
.tbl td:last-child {
  border-right: 1px solid rgba(30, 24, 43, 0.06);
  border-radius: 0 12px 12px 0;
  text-align: right;
}
.tbl tr.hot td {
  background: linear-gradient(90deg, rgba(147,51,234,0.12) 0%, rgba(236,72,153,0.10) 100%);
  border-color: rgba(147, 51, 234, 0.28);
}
.price-val {
  color: #7C3AED;
  font-size: 18px;
  font-weight: 900;
  white-space: nowrap;
}
.hot-tag {
  display: inline-block;
  margin-left: 6px;
  padding: 2px 7px;
  border-radius: 999px;
  background: var(--grad-brand);
  color: #fff;
  font-size: 11px;
  font-weight: 800;
  vertical-align: middle;
}
.endpoint-box {
  padding: 13px 15px;
  border-radius: 16px;
  background: #231C33;
  color: #F5F3FF;
  font-size: 13px;
  line-height: 1.65;
}
.endpoint-box .ek {
  color: #C4B5FD;
  font-weight: 700;
}
.endpoint-box .ev {
  color: #FFFFFF;
  font-weight: 700;
}
.chip-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.chip {
  padding: 6px 11px;
  border-radius: 10px;
  background: rgba(124, 58, 237, 0.08);
  color: #5B21B6;
  font-size: 13px;
  font-weight: 800;
}
.feat-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}
.feat-item {
  padding: 12px 13px;
  border-radius: 14px;
  background: rgba(255, 255, 255, 0.88);
  border: 1px solid rgba(147, 51, 234, 0.13);
}
.feat-t {
  font-size: 14px;
  font-weight: 800;
  color: var(--ink);
  margin-bottom: 4px;
}
.feat-d {
  font-size: 12.5px;
  color: var(--ink-soft);
  line-height: 1.42;
  font-weight: 600;
}
.flow-bar {
  display: grid;
  grid-template-columns: 1fr 1fr 1fr 1.15fr;
  gap: 14px;
}
.step-mini {
  padding: 14px 16px;
  border-radius: 18px;
  background: rgba(255, 255, 255, 0.92);
  border: 1.5px solid var(--border-glass);
  display: flex;
  align-items: center;
  gap: 12px;
}
.step-num {
  width: 34px;
  height: 34px;
  border-radius: 11px;
  background: var(--grad-brand);
  color: #fff;
  font-size: 16px;
  font-weight: 900;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.step-t {
  font-size: 15px;
  font-weight: 800;
  color: var(--ink);
}
.step-d {
  font-size: 12.5px;
  color: var(--ink-soft);
  margin-top: 2px;
}
"""
    body = f"""
<div class="page">
  <div class="header">
    <div>
      <div style="display:flex;align-items:center;gap:12px;margin-bottom:9px;">
        <span class="pill pill-brand">{svg_icon("terminal", 15, "#FFFFFF")} 开发者 API 专场 · 现货秒发 CDK</span>
        <span class="pill pill-soft">{brand} · 在线自助兑换与查额</span>
      </div>
      <h1 class="h-title">Claude & Codex <span class="grad-text">API 开发者对比</span></h1>
      <p class="h-sub">CLI / IDE 一键接入 · 提货页附完整 Base URL 与查额指引 · 30 天按未用额度保障</p>
    </div>
    <div class="pill pill-emerald" style="font-size:14.5px;padding:10px 15px;margin-top:6px;">
      {svg_icon("bolt", 16, "#047857")} 24h 秒发 CDK · 零等待
    </div>
  </div>

  <div class="panels">
    <div class="panel" data-check-fit="1">
      <div>
        <div class="p-head">
          <div>
            <div class="p-title">Claude API 专线</div>
            <div class="p-meta">覆盖 Opus / Sonnet / Haiku 全系推理与编程模型</div>
          </div>
          <span class="pill pill-indigo" style="font-size:13.5px;padding:6px 12px;">VIP2 / VIP3</span>
        </div>
        <table class="tbl" style="margin-top:12px;">
          <thead>
            <tr><th>额度档位</th><th>通道级别</th><th>适用场景</th><th style="text-align:right;">参考价</th></tr>
          </thead>
          <tbody>
            <tr><td><strong>10M</strong> Token</td><td>VIP2 秒发</td><td>尝鲜 / 轻度调优</td><td><span class="price-val">¥19.9 起</span></td></tr>
            <tr class="hot"><td><strong>50M</strong> Token<span class="hot-tag">性价比</span></td><td>VIP2 秒发</td><td>日常代码重构</td><td><span class="price-val">¥39.9 起</span></td></tr>
            <tr><td><strong>100M</strong> Token</td><td>VIP3 高阶</td><td>高频 Agent 开发</td><td><span class="price-val">¥79.9 起</span></td></tr>
            <tr><td><strong>200M</strong> Token</td><td>VIP3 高阶</td><td>长上下文重度工程</td><td><span class="price-val">¥109 起</span></td></tr>
          </tbody>
        </table>
      </div>
      <div class="feat-grid">
        <div class="feat-item">
          <div class="feat-t">原生 Anthropic 协议</div>
          <div class="feat-d">适配 Claude Code / Cursor / Cline</div>
        </div>
        <div class="feat-item">
          <div class="feat-t">VIP2 + VIP3 双轨可选</div>
          <div class="feat-d">10M/50M 尝鲜 · 100M/200M 稳跑</div>
        </div>
        <div class="feat-item">
          <div class="feat-t">在线兑换与实时查余</div>
          <div class="feat-d">输入 CDK 立即出 Key，余额透明可查</div>
        </div>
        <div class="feat-item">
          <div class="feat-t">30 天未用额度保障</div>
          <div class="feat-d">非个人泄露导致的异常按剩余比例售后</div>
        </div>
      </div>
      <div style="display:flex;flex-direction:column;gap:12px;">
        <div class="chip-row">
          <span class="chip">Claude Code CLI</span>
          <span class="chip">Cursor / Cline</span>
          <span class="chip">Anthropic 协议直连</span>
        </div>
        <div class="endpoint-box">
          <div><span class="ek">VIP2 接入指引：</span> <span class="ev">原生 Anthropic 协议 · 提货页附 Base URL / 兑换 / 查额</span></div>
          <div><span class="ek">VIP3 接入指引：</span> <span class="ev">高阶独立通道 · 提货页自助兑换 Key 与在线查余</span></div>
          <div><span class="ek">提货即看配置：</span> <span class="ev">完整接口地址与配置示例均在下单提货页展示</span></div>
        </div>
      </div>
    </div>

    <div class="panel codex" data-check-fit="1">
      <div>
        <div class="p-head">
          <div>
            <div class="p-title">Codex API 专线</div>
            <div class="p-meta">覆盖 gpt-6.1-sol / gpt-6-sol / gpt-6-luna / gpt-5.6-sol</div>
          </div>
          <span class="pill pill-brand" style="font-size:13.5px;padding:6px 12px;">VIP2 主推</span>
        </div>
        <table class="tbl" style="margin-top:12px;">
          <thead>
            <tr><th>额度档位</th><th>规格代码</th><th>适用场景</th><th style="text-align:right;">参考价</th></tr>
          </thead>
          <tbody>
            <tr><td><strong>10M</strong> Token</td><td class="mono" style="font-size:12.5px;white-space:nowrap;">CX10/VIP2</td><td>入门快速接入</td><td><span class="price-val">¥19.9 起</span></td></tr>
            <tr><td><strong>50M</strong> Token</td><td class="mono" style="font-size:12.5px;white-space:nowrap;">CX50/VIP2</td><td>个人日常编码</td><td><span class="price-val">¥35.9 起</span></td></tr>
            <tr class="hot"><td><strong>100M</strong> Token<span class="hot-tag">热销</span></td><td class="mono" style="font-size:12.5px;white-space:nowrap;">CX1H/VIP2</td><td>高频项目主力</td><td><span class="price-val">¥56.9 起</span></td></tr>
            <tr><td><strong>200M</strong> Token</td><td class="mono" style="font-size:12.5px;white-space:nowrap;">CX2H/VIP2</td><td>大型仓库工程</td><td><span class="price-val">¥98.9 起</span></td></tr>
            <tr><td><strong>500M</strong> Token</td><td class="mono" style="font-size:12.5px;white-space:nowrap;">CX5H/VIP2</td><td>团队重度常备</td><td><span class="price-val">¥159.9 起</span></td></tr>
          </tbody>
        </table>
      </div>
      <div class="feat-grid">
        <div class="feat-item">
          <div class="feat-t">高并发稳定直连</div>
          <div class="feat-d">VIP2 全档秒发 · 大额/VIP3 可定制</div>
        </div>
        <div class="feat-item">
          <div class="feat-t">配套中文文档与查额</div>
          <div class="feat-d">OpenAI 兼容格式，1 分钟完成配置</div>
        </div>
        <div class="feat-item">
          <div class="feat-t">100M 黄金高频档</div>
          <div class="feat-d">单价亲民，满足个人重度编码项目</div>
        </div>
        <div class="feat-item">
          <div class="feat-t">30 天未用额度保障</div>
          <div class="feat-d">支持代理阶梯拿货，按剩余额度保障</div>
        </div>
      </div>
      <div style="display:flex;flex-direction:column;gap:12px;">
        <div class="chip-row">
          <span class="chip">Codex CLI</span>
          <span class="chip">OpenAI 兼容 SDK</span>
          <span class="chip">Cursor / Windsurf</span>
        </div>
        <div class="endpoint-box">
          <div><span class="ek">协议兼容标准：</span> <span class="ev">OpenAI 兼容 /v1 接口 · 支持 Codex CLI / IDE / SDK</span></div>
          <div><span class="ek">自助兑换查额：</span> <span class="ev">提货页领 CDK 自助生成 Key，支持实时查余</span></div>
          <div><span class="ek">配套接入文档：</span> <span class="ev">提货后附官方 Base URL 与中文配置指南，1 分钟上手</span></div>
        </div>
      </div>
    </div>
  </div>

  <div class="flow-bar">
    <div class="step-mini">
      <div class="step-num">1</div>
      <div><div class="step-t">下单秒领 CDK</div><div class="step-d">24h 自动发码无需等待</div></div>
    </div>
    <div class="step-mini">
      <div class="step-num">2</div>
      <div><div class="step-t">网页自助兑换</div><div class="step-d">输入 CDK 即刻生成 Key</div></div>
    </div>
    <div class="step-mini">
      <div class="step-num">3</div>
      <div><div class="step-t">填 Base URL 即用</div><div class="step-d">支持实时查余与中文文档</div></div>
    </div>
    <div class="step-mini" style="background:var(--emerald-bg);border-color:var(--emerald-border);">
      {svg_icon("shield", 28, "#047857")}
      <div><div class="step-t" style="color:#065F46;">30 天按余保障</div><div class="step-d" style="color:#047857;">未用额度透明按比例售后</div></div>
    </div>
  </div>
</div>
"""
    return wrap_html("Compare Dev API", 1200, 1200, extra_css, body)


def render_05_buyer_30s_guide(data: dict[str, Any]) -> str:
    brand = html.escape(data["brand"]["short_name"])
    extra_css = """
.page {
  padding: 40px 44px 36px;
  height: 100%;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 20px;
}
.header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
}
.h-title {
  font-size: 46px;
  font-weight: 900;
  line-height: 1.15;
  letter-spacing: -0.02em;
}
.h-sub {
  font-size: 20px;
  color: var(--ink-soft);
  margin-top: 8px;
}
.steps {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 20px;
}
.step-card {
  background: var(--glass-strong);
  border: 1.5px solid var(--border-glass);
  border-radius: 24px;
  box-shadow: var(--shadow-card);
  padding: 22px 22px 20px;
  display: flex;
  flex-direction: column;
  gap: 13px;
}
.step-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.step-badge {
  padding: 6px 14px;
  border-radius: 999px;
  background: var(--grad-brand);
  color: #fff;
  font-size: 14px;
  font-weight: 900;
  letter-spacing: 0.04em;
}
.step-icon {
  width: 44px;
  height: 44px;
  border-radius: 14px;
  background: rgba(147, 51, 234, 0.10);
  display: flex;
  align-items: center;
  justify-content: center;
}
.step-title {
  font-size: 24px;
  font-weight: 900;
  line-height: 1.25;
}
.step-ul {
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.step-ul li {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  font-size: 15.5px;
  line-height: 1.46;
  color: var(--ink-soft);
  font-weight: 600;
}
.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--orchid);
  margin-top: 8px;
  flex-shrink: 0;
}
.bottom-grid {
  display: grid;
  grid-template-columns: 1.05fr 1fr;
  gap: 20px;
  flex: 1;
}
.info-card {
  background: var(--glass);
  border: 1.5px solid var(--border-glass);
  border-radius: 24px;
  box-shadow: var(--shadow-card);
  padding: 22px 24px 20px;
  display: flex;
  flex-direction: column;
  justify-content: flex-start;
  gap: 12px;
}
.info-card.highlight {
  background: linear-gradient(155deg, #FFFFFF 0%, #FFFBEB 100%);
  border: 2px solid var(--amber-border);
}
.ic-title {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 22px;
  font-weight: 900;
  margin-bottom: 2px;
}
.step-tag {
  width: 24px;
  height: 24px;
  border-radius: 8px;
  background: #D97706;
  color: #FFFFFF;
  font-size: 13px;
  font-weight: 900;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  margin-top: 2px;
}
.check-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 13px 16px;
  border-radius: 14px;
  background: rgba(255, 255, 255, 0.88);
  border: 1px solid rgba(30, 24, 43, 0.07);
  font-size: 15.5px;
  line-height: 1.48;
  font-weight: 600;
  color: var(--ink);
  flex: 1;
}
.strip {
  padding: 15px 22px;
  border-radius: 18px;
  background: linear-gradient(135deg, #2B1E42 0%, #4C1D95 100%);
  color: #FFFFFF;
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 16px;
  font-weight: 700;
}
"""
    body = f"""
<div class="page">
  <div class="header">
    <div>
      <div style="display:flex;align-items:center;gap:12px;margin-bottom:9px;">
        <span class="pill pill-brand">{svg_icon("clock", 15, "#FFFFFF")} 买前 30 秒必看 · 一次顺利交付</span>
        <span class="pill pill-soft">{brand} · 自助提货指南</span>
      </div>
      <h1 class="h-title">3 步极速提货与<span class="grad-text">买前避坑卡</span></h1>
      <p class="h-sub">核对账号状态 → 兑换码自助提货 → 成品号内置 2FA / 席位实时查进度，全程清晰透明</p>
    </div>
    <div class="pill pill-emerald" style="font-size:15px;padding:10px 16px;margin-top:6px;">
      {svg_icon("shield", 17, "#047857")} 未核销不扣费 · 缺货全退
    </div>
  </div>

  <div class="steps">
    <div class="step-card" data-check-fit="1">
      <div class="step-top">
        <span class="step-badge">STEP 01</span>
        <div class="step-icon">{svg_icon("check", 24, "#9333EA")}</div>
      </div>
      <div class="step-title">10 秒账号自检</div>
      <ul class="step-ul">
        <li><span class="dot"></span><span><strong>Google 家庭组：</strong>确认 Gmail 近 12 个月未切换/退出家庭组，且无生效付费订阅</span></li>
        <li><span class="dot"></span><span><strong>Business 席位：</strong>核对本人邮箱拼写，不慎填错请 2 小时内联系客服加急核查</span></li>
        <li><span class="dot"></span><span><strong>网络环境：</strong>使用稳定常用个人网络，单人独立登录</span></li>
      </ul>
    </div>

    <div class="step-card" data-check-fit="1">
      <div class="step-top">
        <span class="step-badge">STEP 02</span>
        <div class="step-icon">{svg_icon("bolt", 24, "#EC4899")}</div>
      </div>
      <div class="step-title">兑换码 24h 自助秒提</div>
      <ul class="step-ul">
        <li><span class="dot"></span><span>下单后自动获发专属兑换码，打开提货页即可核销</span></li>
        <li><span class="dot"></span><span><strong>现货类（Plus/API/邮箱）：</strong>数秒自动出账密或 CDK</span></li>
        <li><span class="dot"></span><span><strong>现配/拉组类（Ultra/Pro）：</strong>网页实时查排单进度，缺货自动全额退款</span></li>
      </ul>
    </div>

    <div class="step-card" data-check-fit="1">
      <div class="step-top">
        <span class="step-badge">STEP 03</span>
        <div class="step-icon">{svg_icon("key", 24, "#4338CA")}</div>
      </div>
      <div class="step-title">取码登录 & 进度追踪</div>
      <ul class="step-ul">
        <li><span class="dot"></span><span>成品号提货页自带 <strong>2FA 实时验证码</strong>，无需额外下载验证器即可登录</span></li>
        <li><span class="dot"></span><span>家庭组 / 席位类（Ultra / Business）在提货页<strong>实时追踪进组与邀请状态</strong></span></li>
        <li><span class="dot"></span><span>API 兑换后支持在线查剩余 Token，请收藏提货链接方便查单与售后</span></li>
      </ul>
    </div>
  </div>

  <div class="bottom-grid">
    <div class="info-card highlight" data-check-fit="1">
      <div class="ic-title" style="color:#92400E;">
        {svg_icon("alert", 25, "#D97706")} Google Ultra 独享整组 · 4 步关键提醒
      </div>
      <div class="check-item">
        <span class="step-tag">1</span>
        <div><strong>只关闭付款资料，千万勿删卡：</strong>进入 Google 付款中心仅关闭付款资料，不要删除已绑银行卡。</div>
      </div>
      <div class="check-item">
        <span class="step-tag">2</span>
        <div><strong>确认冷却并新建家庭组：</strong>确认管理员 Gmail 近 12 个月未切换/退出家庭组且无生效订阅后建组。</div>
      </div>
      <div class="check-item">
        <span class="step-tag">3</span>
        <div><strong>邀请店铺邮箱并提交管理员 Gmail：</strong>提货页复制店铺邮箱发家庭组邀请，核对 4 项后提交管理员邮箱。</div>
      </div>
      <div class="check-item">
        <span class="step-tag">4</span>
        <div><strong>VIP 优先直连与 5 席自管：</strong>直入 VIP 优先队列（<strong>3-7h 极速交付，最晚 24h</strong>），1 席承载 + 拉 4 位亲友享 30TB + 25K 积分。</div>
      </div>
    </div>

    <div class="info-card" data-check-fit="1">
      <div class="ic-title" style="color:var(--ink);">
        {svg_icon("shield", 25, "#059669")} 全店透明质保与使用边界速查
      </div>
      <div class="check-item">
        {svg_icon("shield", 20, "#059669")}
        <div><strong>30 天全保品类：</strong>Ultra / Plus / Business / Adobe / Canva / API，非违规失效优先修复，无法修复按余天或余量退。</div>
      </div>
      <div class="check-item">
        {svg_icon("shield", 20, "#7C3AED")}
        <div><strong>ChatGPT Pro 系列：</strong>Pro 100 享 7 天双保；Pro 200 / 500 享交付起 24h 套餐与首登保（不含共享/违规风控）。</div>
      </div>
      <div class="check-item">
        {svg_icon("shield", 20, "#4338CA")}
        <div><strong>数据留存提醒：</strong>Business 席位入组请勿合并个人空间；工作区不支持一键导出聊天记录，重要资料建议本地备份。</div>
      </div>
      <div class="check-item">
        {svg_icon("check", 20, "#EC4899")}
        <div><strong>稳定使用建议：</strong>请使用稳定常用个人网络单人登录，避免多人共享、随意改密或异常脚本触发官方风控。</div>
      </div>
    </div>
  </div>

  <div class="strip">
    <span>{svg_icon("spark", 20, "#F472B6")} 有任何选档、提货或代理对接问题，随时联系客服极速响应</span>
    <span style="color:#E9D5FF;">稳定常用网络 · 单人安心使用</span>
  </div>
</div>
"""
    return wrap_html("Buyer 30s Guide", 1200, 1200, extra_css, body)


def render_hero_card(
    *,
    title: str,
    brand_short: str,
    top_badge: str,
    kicker: str,
    headline_top: str,
    headline_accent: str,
    subtitle: str,
    metrics: list[tuple[str, str, str]],
    bullets: list[str],
    price_main: str,
    price_sub: str,
    footer_badge: str,
    accent_theme: str = "orchid",
) -> str:
    theme_map = {
        "orchid": ("#7C3AED", "#9333EA", "#EC4899", "rgba(147,51,234,0.12)"),
        "magenta": ("#9333EA", "#C026D3", "#EC4899", "rgba(236,72,153,0.12)"),
        "royal": ("#4338CA", "#7C3AED", "#EC4899", "rgba(79,70,229,0.12)"),
    }
    c1, c2, c3, soft_tint = theme_map[accent_theme]
    extra_css = f"""
.hero {{
  padding: 44px 48px 42px;
  height: 100%;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 22px;
}}
.top {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
}}
.top-pill {{
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 10px 20px;
  border-radius: 999px;
  background: linear-gradient(135deg, {c1} 0%, {c2} 52%, {c3} 100%);
  color: #FFFFFF;
  font-size: 20px;
  font-weight: 800;
  box-shadow: 0 12px 26px -10px rgba(124, 58, 237, 0.55);
}}
.hero-head {{
  display: flex;
  flex-direction: column;
  gap: 11px;
}}
.kicker {{
  font-size: 21px;
  font-weight: 800;
  color: {c2};
  letter-spacing: 0.04em;
}}
.big-title {{
  font-size: 80px;
  font-weight: 900;
  line-height: 1.07;
  letter-spacing: -0.03em;
  color: var(--ink);
}}
.big-accent {{
  background: linear-gradient(135deg, {c1} 0%, {c2} 48%, {c3} 100%);
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
}}
.big-sub {{
  font-size: 26px;
  font-weight: 700;
  color: var(--ink-soft);
  line-height: 1.38;
}}
.metrics {{
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 18px;
}}
.m-card {{
  background: rgba(255, 255, 255, 0.94);
  border: 2px solid rgba(147, 51, 234, 0.18);
  border-radius: 24px;
  padding: 22px 20px 20px;
  box-shadow: var(--shadow-card);
  display: flex;
  flex-direction: column;
  gap: 7px;
}}
.m-val {{
  font-size: 40px;
  font-weight: 900;
  line-height: 1.1;
  white-space: nowrap;
  background: linear-gradient(135deg, {c1} 0%, {c3} 100%);
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
}}
.m-lbl {{
  font-size: 20px;
  font-weight: 800;
  color: var(--ink);
}}
.m-sub {{
  font-size: 15px;
  font-weight: 600;
  color: var(--ink-muted);
  line-height: 1.35;
}}
.points {{
  background: rgba(255, 255, 255, 0.88);
  border: 1.5px solid var(--border-glass);
  border-radius: 22px;
  padding: 20px 24px;
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px 22px;
}}
.pt {{
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 19px;
  font-weight: 700;
  color: var(--ink);
  line-height: 1.3;
}}
.pt-icon {{
  width: 30px;
  height: 30px;
  border-radius: 10px;
  background: {soft_tint};
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}}
.bottom-bar {{
  padding: 22px 28px;
  border-radius: 24px;
  background: linear-gradient(135deg, #211734 0%, #3B1C6E 58%, #581C87 100%);
  color: #FFFFFF;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  box-shadow: 0 20px 42px -18px rgba(49, 17, 99, 0.55);
}}
.pr-main {{
  font-size: 50px;
  font-weight: 900;
  line-height: 1;
  letter-spacing: -0.02em;
}}
.pr-sub {{
  font-size: 16px;
  color: #E9D5FF;
  margin-top: 7px;
  font-weight: 600;
}}
.cta-badge {{
  padding: 13px 22px;
  border-radius: 16px;
  background: rgba(255, 255, 255, 0.14);
  border: 1.5px solid rgba(255, 255, 255, 0.28);
  font-size: 19px;
  font-weight: 800;
  color: #FFFFFF;
  text-align: right;
  line-height: 1.38;
  flex-shrink: 0;
}}
"""
    metrics_html = "".join(
        f"""
        <div class="m-card" data-check-fit="1">
          <div class="m-val">{html.escape(val)}</div>
          <div class="m-lbl">{html.escape(lbl)}</div>
          <div class="m-sub">{html.escape(sub)}</div>
        </div>
        """
        for val, lbl, sub in metrics
    )
    bullets_html = "".join(
        f"""
        <div class="pt">
          <span class="pt-icon">{svg_icon("check", 18, c2)}</span>
          <span>{html.escape(b)}</span>
        </div>
        """
        for b in bullets
    )
    body = f"""
<div class="hero">
  <div class="top">
    <div class="brand-mark" style="font-size:20px;padding:10px 20px 10px 14px;">
      <span class="brand-dot" style="width:32px;height:32px;">{svg_icon("layers", 18, "#FFFFFF")}</span>
      <span>{html.escape(brand_short)}</span>
    </div>
    <div class="top-pill">{svg_icon("crown", 20, "#FFFFFF")} {html.escape(top_badge)}</div>
  </div>

  <div class="hero-head" data-check-fit="1">
    <div class="kicker">{html.escape(kicker)}</div>
    <h1 class="big-title">{html.escape(headline_top)}<br/><span class="big-accent">{html.escape(headline_accent)}</span></h1>
    <div class="big-sub">{html.escape(subtitle)}</div>
  </div>

  <div class="metrics">
    {metrics_html}
  </div>

  <div class="points" data-check-fit="1">
    {bullets_html}
  </div>

  <div class="bottom-bar" data-check-fit="1">
    <div>
      <div class="pr-main">{html.escape(price_main)}</div>
      <div class="pr-sub">{html.escape(price_sub)}</div>
    </div>
    <div class="cta-badge">{footer_badge}</div>
  </div>
</div>
"""
    return wrap_html(title, 1080, 1080, extra_css, body)


def render_06_hero_ultra_admin(data: dict[str, Any]) -> str:
    return render_hero_card(
        title="Hero Google Ultra Admin",
        brand_short=data["brand"]["short_name"],
        top_badge="VIP 优先直连 · 30 天全保",
        kicker="GOOGLE AI ULTRA x20 · EXCLUSIVE FAMILY ADMIN",
        headline_top="Google Ultra",
        headline_accent="独享整组 5 席",
        subtitle="自己 Gmail 做独立管理员 · VIP 优先直连通道极速进组",
        metrics=[
            ("5 席", "独立管理员", "1 权益承载 + 拉 4 位亲友"),
            ("30 TB", "超大共享云盘", "全组共享官方高速空间"),
            ("25,000", "Flow 创意积分", "Antigravity + Gemini 满血"),
        ],
        bullets=[
            "VIP 优先通道直连 · 告别慢中转",
            "自己 Gmail 独立管理 · 提货页 4 步直通",
            "30 天套餐全保 · 3-7h 极速交付",
            "建组只关付款资料 · 切勿删卡",
        ],
        price_main="¥859.9 起",
        price_sub="SKU U20E · 5 席独立整组月付 · 实时价以下单页为准",
        footer_badge="24h 自助提货<br/>全程透明查进度",
        accent_theme="orchid",
    )


def render_07_hero_gpt_pro_200(data: dict[str, Any]) -> str:
    return render_hero_card(
        title="Hero ChatGPT Pro 200",
        brand_short=data["brand"]["short_name"],
        top_badge="20x 进阶旗舰 · 独享成品号",
        kicker="CHATGPT PRO 200 · 20X FLAGSHIP EDITION",
        headline_top="ChatGPT",
        headline_accent="Pro 200 独享",
        subtitle="20x 高配推理与编程权益 · Work & Codex 无 5 小时限额",
        metrics=[
            ("20x", "高阶推理配额", "重度科研与工程开发主力"),
            ("无 5h 限额", "Work & Codex", "长程深度任务流畅不中断"),
            ("Ultrafast", "部分极速加速", "24h 人工现配 · 缺货全退"),
        ],
        bullets=[
            "一人独享成品号 · 拒绝拼车波动",
            "提货页内置 2FA · 一键取 6 位码",
            "交付起 24h 套餐与首登保障",
            "24h 自助提货 · 缺货自动全退",
        ],
        price_main="¥828 起",
        price_sub="SKU GP2H · 单人独享月卡 · 不含 API Credits · 实时价以下单页为准",
        footer_badge="24h 自助提货<br/>人工现配 · 内置 2FA",
        accent_theme="magenta",
    )


def render_08_hero_gpt_pro_500(data: dict[str, Any]) -> str:
    return render_hero_card(
        title="Hero ChatGPT Pro 500",
        brand_short=data["brand"]["short_name"],
        top_badge="50x 满血顶配 · 原生全量极速",
        kicker="CHATGPT PRO 500 · 50X ULTIMATE EDITION",
        headline_top="ChatGPT",
        headline_accent="Pro 500 顶配",
        subtitle="50x 高配生产力独享 · 原生全量支持 Ultrafast 极速模式",
        metrics=[
            ("50x", "满血推理配额", "全系顶配吞吐个人旗舰"),
            ("全量极速", "原生 Ultrafast", "高并发高频响应快人一步"),
            ("无 5h 限额", "Work & Codex", "24h 人工现配 · 缺货全退"),
        ],
        bullets=[
            "重度 AI 工程与科研顶配首选",
            "一人独享成品号 · 内置 2FA 取码",
            "交付起 24h 套餐与首登保障",
            "24h 自助提货 · 缺货自动全退",
        ],
        price_main="¥1488 起",
        price_sub="SKU GP5H · 单人独享月卡 · 不含 API Credits · 实时价以下单页为准",
        footer_badge="24h 自助提货<br/>顶配现配 · 内置 2FA",
        accent_theme="orchid",
    )


def render_09_hero_codex_vip2(data: dict[str, Any]) -> str:
    return render_hero_card(
        title="Hero Codex API VIP2",
        brand_short=data["brand"]["short_name"],
        top_badge="开发者直连 · 现货秒发 CDK",
        kicker="CODEX API VIP2 · HIGH-CONCURRENCY DEVELOPER RELAY",
        headline_top="Codex API",
        headline_accent="VIP2 开发者专线",
        subtitle="高并发稳定直连通道 · 10M 至 500M 全档现货秒发领 Key",
        metrics=[
            ("100M", "高频热销主推", "高性价比主力档 · 实时价看下单页"),
            ("VIP2", "高并发稳定通道", "OpenAI 兼容 / Codex CLI 直连"),
            ("30 天", "按未用额度保", "网页自助兑换 · 在线实时查额"),
        ],
        bullets=[
            "覆盖 gpt-6.1-sol / 6-sol / 6-luna",
            "支持 Codex CLI / Cursor / SDK",
            "24h 现货秒发 CDK · 零等待激活",
            "配套在线查额页与中文配置文档",
        ],
        price_main="¥19.9 起",
        price_sub="10M / 50M / 100M / 200M / 500M 全档现货 · 实时价以当前下单页为准",
        footer_badge="现货秒发 CDK<br/>自助兑换领 Key",
        accent_theme="royal",
    )


ASSET_SPECS: list[tuple[str, int, int, Callable[[dict[str, Any]], str], str]] = [
    ("01_store_banner_1920x600", 1920, 600, render_01_store_banner, "全品类店铺升级横幅"),
    ("02_compare_google_ultra_1200x1200", 1200, 1200, render_02_compare_google_ultra, "Google Ultra x20 四档选购对比图"),
    ("03_compare_gpt_flagship_1200x1200", 1200, 1200, render_03_compare_gpt_flagship, "ChatGPT 全系旗舰对比图"),
    ("04_compare_dev_api_1200x1200", 1200, 1200, render_04_compare_dev_api, "开发者 API 专场对比图"),
    ("05_buyer_30s_guide_1200x1200", 1200, 1200, render_05_buyer_30s_guide, "买前 30 秒必看极速提货与避坑卡"),
    ("06_hero_ultra_admin_1080x1080", 1080, 1080, render_06_hero_ultra_admin, "爆款主图：Google Ultra x20 独享整组"),
    ("07_hero_gpt_pro_200_1080x1080", 1080, 1080, render_07_hero_gpt_pro_200, "爆款主图：ChatGPT Pro 200 旗舰独享"),
    ("08_hero_gpt_pro_500_1080x1080", 1080, 1080, render_08_hero_gpt_pro_500, "爆款主图：ChatGPT Pro 500 顶配独享"),
    ("09_hero_codex_vip2_1080x1080", 1080, 1080, render_09_hero_codex_vip2, "爆款主图：Codex API VIP2 开发者直连"),
]


def launch_browser(playwright: Any) -> Any:
    attempts: list[dict[str, Any]] = [
        {"headless": True, "channel": "msedge"},
        {"headless": True, "channel": "chrome"},
    ]
    pw_cache = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "D:/UserData/whaib/Cache/Playwright"))
    if pw_cache.exists():
        for exe in sorted(pw_cache.glob("chromium-*/chrome-win/chrome.exe"), reverse=True):
            attempts.append({"headless": True, "executable_path": str(exe)})
    attempts.append({"headless": True})

    last_err: Exception | None = None
    for kwargs in attempts:
        try:
            return playwright.chromium.launch(**kwargs)
        except Exception as exc:
            last_err = exc
    raise RuntimeError(f"Failed to launch Chromium browser: {last_err}")


def render_images(
    data: dict[str, Any],
    out_dir: Path,
    only_slugs: set[str] | None = None,
) -> list[dict[str, Any]]:
    images_dir = out_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    manifest: list[dict[str, Any]] = []
    overflow_warnings: list[str] = []

    targets = [
        spec for spec in ASSET_SPECS if not only_slugs or spec[0] in only_slugs
    ]
    if not targets:
        raise ValueError(f"No matching asset slugs for --only: {sorted(only_slugs or [])}")

    with tempfile.TemporaryDirectory(prefix="storefront_10x_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        with sync_playwright() as pw:
            browser = launch_browser(pw)
            try:
                for slug, width, height, renderer, purpose in targets:
                    html_str = renderer(data)
                    scan_banned_terms(html_str, slug)
                    html_file = tmp_dir / f"{slug}.html"
                    html_file.write_text(html_str, encoding="utf-8")

                    context = browser.new_context(
                        viewport={"width": width, "height": height},
                        device_scale_factor=2,
                    )
                    page = context.new_page()
                    page.goto(html_file.as_uri(), wait_until="load")
                    page.evaluate("() => document.fonts.ready")

                    metrics = page.evaluate(
                        """([w, h]) => {
                          const doc = document.documentElement;
                          const overflows = [];
                          if (doc.scrollWidth > w + 1 || doc.scrollHeight > h + 1) {
                            overflows.push(`root:${doc.scrollWidth}x${doc.scrollHeight}>${w}x${h}`);
                          }
                          document.querySelectorAll('[data-check-fit]').forEach((el, idx) => {
                            if (el.scrollHeight > el.clientHeight + 2) {
                              overflows.push(`box#${idx}:h=${el.scrollHeight}>${el.clientHeight}`);
                            }
                            if (el.scrollWidth > el.clientWidth + 2) {
                              overflows.push(`box#${idx}:w=${el.scrollWidth}>${el.clientWidth}`);
                            }
                          });
                          const loadedFonts = Array.from(document.fonts)
                            .filter(f => f.status === 'loaded')
                            .map(f => `${f.family}:${f.weight}`);
                          const visibleText = (document.body && document.body.innerText) ? document.body.innerText : '';
                          return { overflows, loadedFonts: [...new Set(loadedFonts)], visibleText };
                        }""",
                        [width, height],
                    )
                    scan_public_image_compliance(metrics["visibleText"], slug)

                    raw_png = tmp_dir / f"{slug}_2x.png"
                    out_png = images_dir / f"{slug}.png"
                    page.screenshot(path=str(raw_png), type="png")
                    context.close()

                    with Image.open(raw_png) as img:
                        resized = img.resize((width, height), Image.Resampling.LANCZOS)
                        resized.save(out_png, format="PNG", optimize=True)

                    with Image.open(out_png) as check_img:
                        actual_w, actual_h = check_img.size
                    if (actual_w, actual_h) != (width, height):
                        raise RuntimeError(
                            f"Resolution mismatch for {out_png}: got {actual_w}x{actual_h}, expected {width}x{height}"
                        )

                    size_kb = round(out_png.stat().st_size / 1024, 1)
                    if metrics["overflows"]:
                        overflow_warnings.append(f"{slug}: {', '.join(metrics['overflows'])}")
                    print(
                        f"[OK] {out_png.name} ({actual_w}x{actual_h}, {size_kb} KB) "
                        f"fonts={metrics['loadedFonts']} overflows={metrics['overflows']}"
                    )
                    manifest.append(
                        {
                            "slug": slug,
                            "filename": out_png.name,
                            "relative_path": str(out_png.relative_to(REPO_ROOT)).replace("\\", "/"),
                            "width": actual_w,
                            "height": actual_h,
                            "size_kb": size_kb,
                            "purpose": purpose,
                            "usage_scope": "public_storefront_channel_neutral",
                        }
                    )
            finally:
                browser.close()

    if overflow_warnings:
        print("[WARN] Layout overflow checks flagged:")
        for warn in overflow_warnings:
            print(f"  - {warn}")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate 10x storefront visuals & copy pack.")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--brand", type=str, default="瑕蝶 AI 源头直供")
    parser.add_argument("--brand-short", type=str, default="瑕蝶 AI")
    parser.add_argument("--only", type=str, default="", help="Comma-separated asset slugs to re-render")
    parser.add_argument("--skip-images", action="store_true")
    parser.add_argument("--skip-json", action="store_true")
    args = parser.parse_args()

    out_dir: Path = args.out_dir if args.out_dir.is_absolute() else (REPO_ROOT / args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    data = build_storefront_data(args.brand.strip(), args.brand_short.strip())
    only_slugs = {s.strip() for s in args.only.split(",") if s.strip()} if args.only else None

    visual_manifest: list[dict[str, Any]] = []
    if not args.skip_images:
        visual_manifest = render_images(data, out_dir, only_slugs=only_slugs)
    else:
        for slug, width, height, _, purpose in ASSET_SPECS:
            out_png = out_dir / "images" / f"{slug}.png"
            size_kb = round(out_png.stat().st_size / 1024, 1) if out_png.exists() else 0.0
            visual_manifest.append(
                {
                    "slug": slug,
                    "filename": out_png.name,
                    "relative_path": str(out_png.relative_to(REPO_ROOT)).replace("\\", "/"),
                    "width": width,
                    "height": height,
                    "size_kb": size_kb,
                    "purpose": purpose,
                    "usage_scope": "public_storefront_channel_neutral",
                }
            )

    if not args.skip_json:
        if only_slugs:
            full_manifest = []
            rendered_map = {item["slug"]: item for item in visual_manifest}
            for slug, width, height, _, purpose in ASSET_SPECS:
                if slug in rendered_map:
                    full_manifest.append(rendered_map[slug])
                else:
                    out_png = out_dir / "images" / f"{slug}.png"
                    size_kb = round(out_png.stat().st_size / 1024, 1) if out_png.exists() else 0.0
                    full_manifest.append(
                        {
                            "slug": slug,
                            "filename": out_png.name,
                            "relative_path": str(out_png.relative_to(REPO_ROOT)).replace("\\", "/"),
                            "width": width,
                            "height": height,
                            "size_kb": size_kb,
                            "purpose": purpose,
                            "usage_scope": "public_storefront_channel_neutral",
                        }
                    )
            data["visual_assets"] = full_manifest
        else:
            data["visual_assets"] = visual_manifest

        json_text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        scan_copy_ad_law(json_text, "storefront_copy_pack.json")
        json_path = out_dir / "storefront_copy_pack.json"
        json_path.write_text(json_text, encoding="utf-8")
        print(
            f"[OK] {json_path.name} ({round(json_path.stat().st_size / 1024, 1)} KB, "
            f"skus={data['sku_count']}, faqs={len(data['top5_faq_xiaomi'])}, banned_hits=0, ad_law_hits=0)"
        )

    if SPEC_PATH.exists():
        scan_banned_terms(SPEC_PATH.read_text(encoding="utf-8"), str(SPEC_PATH.name))
        print(f"[OK] {SPEC_PATH.name} banned_hits=0")


if __name__ == "__main__":
    main()
