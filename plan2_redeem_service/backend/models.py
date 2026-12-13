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


class BatchRequest(BaseModel):
    sku_key: str
    channel: str
    count: int = Field(ge=1, le=500)
    goods_no: Optional[str] = None
    batch_label: str = ""
    skip_channel_push: bool = False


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


class UpstreamRefundRequest(BaseModel):
    upstream_refund_usd: float = Field(ge=0, allow_inf_nan=False)
    note: str = Field(default="", max_length=300)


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
    dot_trigger_email: Optional[str] = Field(default=None, max_length=254)
    dot_reply_allowed_senders: Optional[str] = Field(default=None, max_length=1000)
    dot_imap_enabled: Optional[bool] = None
    dot_reply_timeout_minutes: Optional[int] = Field(default=None, ge=5, le=1440)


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

