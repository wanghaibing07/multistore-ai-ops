import { describe, expect, it } from "vitest";
import { parseRedeemInput } from "./validation";

const code = "U20E-T3ST-8888";
const another = "U20E-T3ST-9999";

describe("buyer redemption clipboard", () => {
  it.each([
    code.toLowerCase(),
    "　【ｕ２０ｅ－ｔ３ｓｔ－８８８８】　",
    "U20E - T3ST - 8888",
    "https://example.invalid/r/U20E-T3ST-8888?source=mock",
    "提货链接：https://example.invalid/r/U20E-T3ST-8888\n兑换码：U20E-T3ST-8888",
    "这次提货用 U20E-T3ST-8888，其他内容仅作说明。",
  ])("recognizes one code from %s", (text) => {
    expect(parseRedeemInput(text)).toEqual({ kind: "single", code });
  });

  it("preserves standalone and explicitly labeled legacy formats", () => {
    for (const text of ["abc_9", "【卡密：ABC_9】", "(https://example.invalid/r/abc_9)"]) {
      expect(parseRedeemInput(text)).toEqual({ kind: "single", code: "ABC_9" });
    }
  });

  it.each(["\n", " "])("keeps distinct codes separate across %j", (separator) => {
    const spaced = "U20E - T3ST - 8888";
    expect(parseRedeemInput([spaced, another].join(separator))).toEqual({ kind: "multiple" });
    expect(parseRedeemInput([spaced, code].join(separator))).toEqual({ kind: "single", code });
  });

  it("deduplicates a labeled spaced code and its link", () => {
    expect(parseRedeemInput("兑换码：U20E - T3ST - 8888\nhttps://example.invalid/r/" + code))
      .toEqual({ kind: "single", code });
  });

  it.each([
    [code, another].join("\n"),
    [code, another].join(" "),
    "提货链接：https://example.invalid/r/U20E-T3ST-8888\n兑换码：U20E-T3ST-9999",
    "兑换码：MOCK_11\n兑换码：MOCK_22",
  ])("does not choose a code on behalf of the buyer: %s", (text) => {
    expect(parseRedeemInput(text)).toEqual({ kind: "multiple" });
  });

  it.each(["", "这不是兑换码", "2026-12-17", "----", "words not a code", "bad?token"])(
    "rejects invalid clipboard text without a lookup: %s",
    (text) => expect(parseRedeemInput(text)).toEqual({ kind: "invalid" })
  );
});
