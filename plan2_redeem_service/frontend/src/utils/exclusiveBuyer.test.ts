import { describe, expect, it } from "vitest";
import { EXCLUSIVE_QUEUE_ACCEPTED_MESSAGE, getExclusiveInviteKey } from "./exclusiveBuyer";

describe("buyer invite confirmation identity", () => {
  const admin = "buyer-a@example.invalid";
  const otherAdmin = "buyer-b@example.invalid";
  const store = "store-a@example.invalid";
  const otherStore = "store-b@example.invalid";

  it("targets this exact admin and store, ignoring display case and outer whitespace", () => {
    const confirmed = getExclusiveInviteKey(admin, store);
    expect(confirmed).not.toBeNull();
    expect(getExclusiveInviteKey("  BUYER-A@example.invalid", store)).toBe(confirmed);
    expect(getExclusiveInviteKey(otherAdmin, store)).not.toBe(confirmed);
    expect(getExclusiveInviteKey(admin, otherStore)).not.toBe(confirmed);
  });

  it("rejects a blank sender, missing recipient or the store's email as sender", () => {
    expect(getExclusiveInviteKey("", store)).toBeNull();
    expect(getExclusiveInviteKey(admin, null)).toBeNull();
    expect(getExclusiveInviteKey(store, store)).toBeNull();
  });

  it("offers a neutral success message until a product tier is verified", () => {
    expect(EXCLUSIVE_QUEUE_ACCEPTED_MESSAGE).toContain("无需重复提交");
    expect(EXCLUSIVE_QUEUE_ACCEPTED_MESSAGE).not.toMatch(/极速|VIP|优先/);
  });
});
