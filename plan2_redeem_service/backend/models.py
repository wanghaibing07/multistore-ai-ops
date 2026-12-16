from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RedeemRequest(BaseModel):
    buyer_email: Optional[str] = None
    buyer_email_confirm: Optional[str] = None
    preflight_confirmed: bool = False


class BuyerRecheckRequest(BaseModel):
    confirmed: bool = False
    note: str = Field(default="", max_length=200)


class WarrantyForm(BaseModel):
    admin_email: str
    admin_email_confirm: Optional[str] = None
    note: Optional[str] = ""


class IssueRequest(BaseModel):
    sku_key: str
    channel: str = "taobao"
    external_order_id: str = ""
    remark: str = ""
    goods_no: Optional[str] = None
    exclusive_tier: Optional[str] = None


class BatchRequest(BaseModel):
    sku_key: str
    channel: str
    count: int = Field(ge=1, le=500)
    goods_no: Optional[str] = None
    batch_label: str = ""
    skip_channel_push: bool = False
    exclusive_tier: Optional[str] = None


class RevokeRequest(BaseModel):
    reason: str = "商家手动作废"
    force: bool = False


class ResetUnusedRequest(BaseModel):
    note: str = Field(default="", max_length=200)


class RetryRequest(BaseModel):
    override_price_limit: bool = False
    note: str = ""
    merchant_verified_order_no: str = Field(default="", max_length=100)
    merchant_verified_recipient_email: str = Field(default="", max_length=254)
    force_new_order: bool = False
    new_buyer_email: str = Field(default="", max_length=254)
    force_provider: Optional[Literal["canboso", "dot_email"]] = None
    tier_override: Optional[Literal["vip", "standard", "vip_pro"]] = None


class UpstreamRefundRequest(BaseModel):
    upstream_refund_usd: float = Field(ge=0, allow_inf_nan=False)
    note: str = Field(default="", max_length=300)


class ManualDeliveryRequest(BaseModel):
    delivery_text: str = Field(min_length=1, max_length=4000)
    note: str = Field(default="", max_length=200)


class WarrantyAckRequest(BaseModel):
    note: str = ""


class ExclusiveActivatedRequest(BaseModel):
    activated: bool = True
    note: str = Field(default="", max_length=200)


class SkuPatchRequest(BaseModel):
    max_cost_usd: float = Field(ge=0, allow_inf_nan=False)
    goods_no: Optional[str] = None


class AgisoSkuMappingRequest(BaseModel):
    sku_key: str
    num_iid: str = ""
    sku_id: str = ""
    outer_iid: str = ""
    outer_sku_id: str = ""
    sku_props_contains: str = ""
    enabled: bool = True
    note: str = ""


class AgisoSyncOrdersRequest(BaseModel):
    lookback_minutes: int = Field(default=60, ge=1, le=10080)
    page_size: int = Field(default=50, ge=1, le=100)
    max_pages: int = Field(default=5, ge=1, le=20)


class AgisoOrderRetryRequest(BaseModel):
    fetch_from_agiso: bool = True


class AgisoPushCardsRequest(BaseModel):
    sku_key: str
    cpc_id: int = Field(ge=1)
    count: int = Field(ge=1, le=500)
    batch_label: str = ""
    is_use_first: bool = False
    allow_replace: bool = False


class AgisoRestockRequest(BaseModel):
    dry_check: bool = False
    sku_keys: Optional[list[str]] = None


class Channel16688RestockRequest(BaseModel):
    dry_check: bool = False
    sku_keys: Optional[list[str]] = None
    sync_sold: bool = True


class Channel16688ReclaimCodesRequest(BaseModel):
    codes: list[str] = Field(min_length=1, max_length=500)
    goods_no: Optional[str] = None
    reason: str = Field(default="16688智能收卡同步作废", max_length=200)


class RetentionSendReminderRequest(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    kind: Literal["renewal", "upgrade"]
    force: bool = False


class DotWebhookRequest(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    status: str = Field(min_length=1, max_length=64)
    upstream_order_code: Optional[str] = Field(default=None, max_length=100)
    cost_usd: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False)
    pm_sent: Optional[bool] = None
    note: Optional[str] = Field(default=None, max_length=1000)
    buyer_hint: Optional[str] = Field(default=None, max_length=500)
    error_code: Optional[str] = Field(default=None, max_length=64)
    event_id: Optional[str] = Field(default=None, max_length=200)


class ExclusiveSettingsPatchRequest(BaseModel):
    exclusive_admin_invite_email: Optional[str] = Field(default=None, max_length=254)
    exclusive_admin_fulfillment_provider: Optional[str] = Field(default=None, max_length=32)
    exclusive_admin_tier_strategy: Optional[str] = Field(default=None, max_length=32)
    exclusive_admin_standard_product_id: Optional[str] = Field(default=None, max_length=64)
    exclusive_admin_standard_max_cost_usd: Optional[float] = Field(default=None, ge=0, le=500, allow_inf_nan=False)
    exclusive_admin_vip_product_id: Optional[str] = Field(default=None, max_length=64)
    exclusive_admin_vip_max_cost_usd: Optional[float] = Field(default=None, ge=0, le=500, allow_inf_nan=False)
    exclusive_admin_vip_pro_product_id: Optional[str] = Field(default=None, max_length=64)
    exclusive_admin_vip_pro_max_cost_usd: Optional[float] = Field(default=None, ge=0, le=500, allow_inf_nan=False)
    dot_trigger_email: Optional[str] = Field(default=None, max_length=254)
    dot_reply_allowed_senders: Optional[str] = Field(default=None, max_length=1000)
    dot_imap_enabled: Optional[bool] = None
    dot_reply_timeout_minutes: Optional[int] = Field(default=None, ge=5, le=1440)


class UpstreamRebindSkuRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    sku_key: str = Field(min_length=1, max_length=64)
    product_id: Optional[str] = Field(default=None, max_length=64)
    canboso_product_id: Optional[str] = Field(default=None, max_length=64)
    max_cost_usd: Optional[float] = Field(default=None, ge=0, le=500, allow_inf_nan=False)

    def resolved_product_id(self) -> str:
        return str(self.product_id or self.canboso_product_id or "").strip()


class AdminBatchCodeActionRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    codes: list[str] = Field(min_length=1, max_length=200)
    action: Literal["retry", "recheck", "revoke", "switch_to_canboso"]
    tier_override: Optional[Literal["vip", "standard", "vip_pro"]] = None
    reason: str = Field(default="", max_length=300)


class DotDispatchRequest(BaseModel):
    force: bool = False


class DotManualUpdateRequest(BaseModel):
    status: str = Field(min_length=1, max_length=64)
    upstream_order_code: Optional[str] = Field(default=None, max_length=100)
    cost_usd: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False)
    pm_sent: Optional[bool] = None
    note: Optional[str] = Field(default=None, max_length=1000)
    buyer_hint: Optional[str] = Field(default=None, max_length=500)
    error_code: Optional[str] = Field(default=None, max_length=64)
    poll_now: bool = True


class PublicCodeResponse(BaseModel):
    model_config = ConfigDict(extra="allow")
    code: str
    sku_key: str
    sku_title: str
    product_type: str
    channel: str
    status: str
    buyer_email_masked: Optional[str]
    delivery: Optional[dict[str, Any]]
    warranty: Optional[dict[str, Any]]
    fulfillment: dict[str, Any]
    buyer_notice: Optional[str]
    support_hint: str
    support_wechat: str = ""
    created_at: str
    updated_at: str


class AdminCreateAgentRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    username: str = Field(min_length=2, max_length=64)
    display_name: Optional[str] = Field(default=None, max_length=120)
    name: Optional[str] = Field(default=None, max_length=120)
    password: Optional[str] = Field(default=None, max_length=128)
    tier: str = Field(default="silver", max_length=32)
    discount_bps: int = Field(default=10000, ge=5000, le=15000)
    allow_self_refund_unused: bool = True
    require_api_signature: bool = False
    api_enabled: bool = True
    ip_whitelist: str = Field(default="", max_length=1000)
    rate_limit_rpm: int = Field(default=120, ge=1, le=6000)
    contact: str = Field(default="", max_length=200)
    custom_aftersales_tip: Optional[str] = Field(default=None, max_length=300)
    custom_aftersale_hint: Optional[str] = Field(default=None, max_length=300)
    note: str = Field(default="", max_length=500)


class AdminUpdateAgentRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    display_name: Optional[str] = Field(default=None, max_length=120)
    name: Optional[str] = Field(default=None, max_length=120)
    tier: Optional[str] = Field(default=None, max_length=32)
    status: Optional[str] = Field(default=None, max_length=32)
    discount_bps: Optional[int] = Field(default=None, ge=5000, le=15000)
    allow_self_refund_unused: Optional[bool] = None
    require_api_signature: Optional[bool] = None
    api_enabled: Optional[bool] = None
    ip_whitelist: Optional[str] = Field(default=None, max_length=1000)
    rate_limit_rpm: Optional[int] = Field(default=None, ge=1, le=6000)
    contact: Optional[str] = Field(default=None, max_length=200)
    custom_aftersales_tip: Optional[str] = Field(default=None, max_length=300)
    custom_aftersale_hint: Optional[str] = Field(default=None, max_length=300)
    note: Optional[str] = Field(default=None, max_length=500)


class AdminResetAgentCredentialsRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    reset_password: bool = True
    new_password: Optional[str] = Field(default=None, max_length=128)
    reset_api_keys: bool = True


MAX_AGENT_AMOUNT_YUAN = 1_000_000.0
MAX_AGENT_AMOUNT_FEN = 100_000_000


class AdminWalletAdjustRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    entry_type: str = Field(default="recharge", max_length=32)
    amount_yuan: Optional[float] = Field(default=None, gt=0, le=MAX_AGENT_AMOUNT_YUAN, allow_inf_nan=False)
    amount_fen: Optional[int] = Field(default=None, gt=0, le=MAX_AGENT_AMOUNT_FEN)
    ref_no: str = Field(min_length=1, max_length=128)
    payment_method: str = Field(default="alipay", max_length=32)
    note: str = Field(default="", max_length=300)


class AdminAgentPricingItemUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    sku_key: str = Field(min_length=1, max_length=64)
    default_price_fen: Optional[int] = Field(default=None, ge=0, le=MAX_AGENT_AMOUNT_FEN)
    price_fen: Optional[int] = Field(default=None, ge=0, le=MAX_AGENT_AMOUNT_FEN)
    suggested_retail_fen: Optional[int] = Field(default=None, ge=0, le=MAX_AGENT_AMOUNT_FEN)
    agent_enabled: Optional[bool] = None
    enabled: Optional[bool] = None
    max_qty_per_order: Optional[int] = Field(default=None, ge=1, le=100)
    min_upstream_reserve: Optional[int] = Field(default=None, ge=0, le=1000)
    upstream_reserve_min: Optional[int] = Field(default=None, ge=0, le=1000)


class AdminUpdateAgentPricingRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    fx_rate: Optional[float] = Field(default=None, gt=0, le=50, allow_inf_nan=False)
    recharge_guide: Optional[str] = Field(default=None, max_length=2000)
    items: Optional[list[AdminAgentPricingItemUpdate]] = None


class AdminAgentOverrideItemUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    sku_key: str = Field(min_length=1, max_length=64)
    override_price_fen: Optional[int] = Field(default=None, ge=0, le=MAX_AGENT_AMOUNT_FEN)
    override_enabled: Optional[bool] = None


class AdminUpdateAgentOverridesRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    discount_bps: Optional[int] = Field(default=None, ge=5000, le=15000)
    items: list[AdminAgentOverrideItemUpdate] = Field(default_factory=list)


class AgentRefundUnusedRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    codes: Optional[list[str]] = None
    note: str = Field(default="", max_length=300)


class AgentLoginRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class AgentSelfSettingsPatchRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    current_password: Optional[str] = Field(default=None, max_length=128)
    new_password: Optional[str] = Field(default=None, max_length=128)
    require_api_signature: Optional[bool] = None
    ip_whitelist: Optional[str] = Field(default=None, max_length=1000)
    custom_aftersales_tip: Optional[str] = Field(default=None, max_length=300)
    custom_aftersale_hint: Optional[str] = Field(default=None, max_length=300)
    contact: Optional[str] = Field(default=None, max_length=200)


class AgentCreateOrderRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    sku_key: str = Field(min_length=1, max_length=64)
    quantity: Optional[int] = Field(default=None, ge=1, le=100)
    qty: Optional[int] = Field(default=None, ge=1, le=100)
    external_order_id: Optional[str] = Field(default=None, max_length=128)
    out_trade_no: Optional[str] = Field(default=None, max_length=128)
    remark: Optional[str] = Field(default=None, max_length=300)
    note: Optional[str] = Field(default=None, max_length=300)


class AgentSandboxDeliverRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    mode: str = Field(default="agiso_custom", max_length=32)
    sku_key: str = Field(min_length=1, max_length=64)
    quantity: Optional[int] = Field(default=None, ge=1, le=100)
    qty: Optional[int] = Field(default=None, ge=1, le=100)
    external_order_id: Optional[str] = Field(default=None, max_length=128)
    out_trade_no: Optional[str] = Field(default=None, max_length=128)

