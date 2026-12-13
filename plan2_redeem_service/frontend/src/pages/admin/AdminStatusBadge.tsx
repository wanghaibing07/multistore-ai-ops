import type { CodeStatus, FulfillmentFlow, ProductType, SkuKey, WarrantyStatus } from "../../types/api";
import { ToneBadge } from "../../components/StatusBadge";
import {
  getCodeStatusMeta,
  getOrderDisplayStatusMeta,
  getWarrantyStatusMeta,
} from "../../utils/adminFormat";

export function CodeStatusBadge({ status }: { status: CodeStatus }) {
  const meta = getCodeStatusMeta(status);
  const pulse =
    status === "waiting_fulfillment" || status === "validating" || status === "purchasing";
  return <ToneBadge label={meta.label} tone={meta.tone} pulse={pulse} />;
}

export function WarrantyStatusBadge({ status }: { status: WarrantyStatus | null }) {
  const meta = getWarrantyStatusMeta(status);
  return <ToneBadge label={meta.label} tone={meta.tone} />;
}

export function OrderDisplayStatusBadge({
  skuKey,
  productType,
  fulfillmentFlow,
  status,
  warrantyStatus,
  externalOrderId,
  isDispatched,
}: {
  skuKey: SkuKey;
  productType?: ProductType | null;
  fulfillmentFlow?: FulfillmentFlow | null;
  status: CodeStatus;
  warrantyStatus?: WarrantyStatus | null;
  externalOrderId?: string | null;
  isDispatched?: boolean;
}) {
  const meta = getOrderDisplayStatusMeta({
    sku_key: skuKey,
    product_type: productType,
    fulfillment_flow: fulfillmentFlow,
    status,
    warranty_status: warrantyStatus,
    external_order_id: externalOrderId,
    is_dispatched: isDispatched,
  });
  const pulse = status === "waiting_fulfillment" || status === "validating" || status === "purchasing";
  return <ToneBadge label={meta.label} tone={meta.tone} pulse={pulse} />;
}
