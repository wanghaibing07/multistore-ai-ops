// Lightweight, zero-dependency QR Code generator (Byte mode, ECC Level M, Versions 1-12)
// Produces crisp SVG path data for otpauth:// 2FA URIs without relying on external services.

interface VersionSpec {
  version: number;
  size: number;
  totalDataCodewords: number;
  eccPerBlock: number;
  group1Blocks: number;
  group1Data: number;
  group2Blocks: number;
  group2Data: number;
  alignment: number[];
}

const VERSION_SPECS_M: VersionSpec[] = [
  { version: 1, size: 21, totalDataCodewords: 16, eccPerBlock: 10, group1Blocks: 1, group1Data: 16, group2Blocks: 0, group2Data: 0, alignment: [] },
  { version: 2, size: 25, totalDataCodewords: 28, eccPerBlock: 16, group1Blocks: 1, group1Data: 28, group2Blocks: 0, group2Data: 0, alignment: [6, 18] },
  { version: 3, size: 29, totalDataCodewords: 44, eccPerBlock: 26, group1Blocks: 1, group1Data: 44, group2Blocks: 0, group2Data: 0, alignment: [6, 22] },
  { version: 4, size: 33, totalDataCodewords: 64, eccPerBlock: 18, group1Blocks: 2, group1Data: 32, group2Blocks: 0, group2Data: 0, alignment: [6, 26] },
  { version: 5, size: 37, totalDataCodewords: 86, eccPerBlock: 24, group1Blocks: 2, group1Data: 43, group2Blocks: 0, group2Data: 0, alignment: [6, 30] },
  { version: 6, size: 41, totalDataCodewords: 108, eccPerBlock: 16, group1Blocks: 4, group1Data: 27, group2Blocks: 0, group2Data: 0, alignment: [6, 34] },
  { version: 7, size: 45, totalDataCodewords: 124, eccPerBlock: 18, group1Blocks: 4, group1Data: 31, group2Blocks: 0, group2Data: 0, alignment: [6, 22, 38] },
  { version: 8, size: 49, totalDataCodewords: 154, eccPerBlock: 22, group1Blocks: 2, group1Data: 38, group2Blocks: 2, group2Data: 39, alignment: [6, 24, 42] },
  { version: 9, size: 53, totalDataCodewords: 182, eccPerBlock: 22, group1Blocks: 3, group1Data: 36, group2Blocks: 2, group2Data: 37, alignment: [6, 26, 46] },
  { version: 10, size: 57, totalDataCodewords: 216, eccPerBlock: 26, group1Blocks: 4, group1Data: 43, group2Blocks: 1, group2Data: 44, alignment: [6, 28, 50] },
  { version: 11, size: 61, totalDataCodewords: 254, eccPerBlock: 30, group1Blocks: 1, group1Data: 50, group2Blocks: 4, group2Data: 51, alignment: [6, 30, 54] },
  { version: 12, size: 65, totalDataCodewords: 290, eccPerBlock: 22, group1Blocks: 6, group1Data: 36, group2Blocks: 2, group2Data: 37, alignment: [6, 32, 58] },
];

const GF_EXP = new Uint8Array(512);
const GF_LOG = new Uint8Array(256);

(function initGaloisField() {
  let value = 1;
  for (let exp = 0; exp < 255; exp += 1) {
    GF_EXP[exp] = value;
    GF_LOG[value] = exp;
    value <<= 1;
    if (value & 0x100) {
      value ^= 0x11d;
    }
  }
  for (let exp = 255; exp < 512; exp += 1) {
    GF_EXP[exp] = GF_EXP[exp - 255];
  }
})();

function gfMul(left: number, right: number): number {
  if (left === 0 || right === 0) return 0;
  return GF_EXP[GF_LOG[left] + GF_LOG[right]];
}

function buildRsGenerator(degree: number): Uint8Array {
  let poly = new Uint8Array([1]);
  for (let idx = 0; idx < degree; idx += 1) {
    const next = new Uint8Array(poly.length + 1);
    const root = GF_EXP[idx];
    for (let pos = 0; pos < poly.length; pos += 1) {
      next[pos] ^= poly[pos];
      next[pos + 1] ^= gfMul(poly[pos], root);
    }
    poly = next;
  }
  return poly;
}

function computeRsRemainder(data: Uint8Array, eccLength: number): Uint8Array {
  const generator = buildRsGenerator(eccLength);
  const remainder = new Uint8Array(eccLength);
  for (let idx = 0; idx < data.length; idx += 1) {
    const factor = data[idx] ^ remainder[0];
    remainder.copyWithin(0, 1);
    remainder[eccLength - 1] = 0;
    if (factor !== 0) {
      for (let pos = 0; pos < eccLength; pos += 1) {
        remainder[pos] ^= gfMul(generator[pos + 1], factor);
      }
    }
  }
  return remainder;
}

function selectVersion(byteLength: number): VersionSpec | null {
  for (const spec of VERSION_SPECS_M) {
    const countBits = spec.version >= 10 ? 16 : 8;
    const requiredBits = 4 + countBits + byteLength * 8;
    if (requiredBits <= spec.totalDataCodewords * 8) {
      return spec;
    }
  }
  return null;
}

function encodeCodewords(payload: Uint8Array, spec: VersionSpec): Uint8Array {
  const bits: number[] = [];
  const pushBits = (value: number, bitCount: number) => {
    for (let shift = bitCount - 1; shift >= 0; shift -= 1) {
      bits.push((value >>> shift) & 1);
    }
  };

  pushBits(0b0100, 4);
  pushBits(payload.length, spec.version >= 10 ? 16 : 8);
  for (let idx = 0; idx < payload.length; idx += 1) {
    pushBits(payload[idx], 8);
  }

  const maxBits = spec.totalDataCodewords * 8;
  const terminatorLen = Math.min(4, maxBits - bits.length);
  for (let idx = 0; idx < terminatorLen; idx += 1) {
    bits.push(0);
  }
  while (bits.length % 8 !== 0) {
    bits.push(0);
  }

  const dataBytes = new Uint8Array(spec.totalDataCodewords);
  let byteIndex = 0;
  for (let bitIdx = 0; bitIdx < bits.length; bitIdx += 8) {
    let current = 0;
    for (let offset = 0; offset < 8; offset += 1) {
      current = (current << 1) | bits[bitIdx + offset];
    }
    dataBytes[byteIndex] = current;
    byteIndex += 1;
  }

  const padCycle = [0xec, 0x11];
  let padIdx = 0;
  while (byteIndex < spec.totalDataCodewords) {
    dataBytes[byteIndex] = padCycle[padIdx % 2];
    byteIndex += 1;
    padIdx += 1;
  }

  const dataBlocks: Uint8Array[] = [];
  const eccBlocks: Uint8Array[] = [];
  let cursor = 0;

  for (let blockIdx = 0; blockIdx < spec.group1Blocks; blockIdx += 1) {
    const slice = dataBytes.subarray(cursor, cursor + spec.group1Data);
    cursor += spec.group1Data;
    dataBlocks.push(slice);
    eccBlocks.push(computeRsRemainder(slice, spec.eccPerBlock));
  }
  for (let blockIdx = 0; blockIdx < spec.group2Blocks; blockIdx += 1) {
    const slice = dataBytes.subarray(cursor, cursor + spec.group2Data);
    cursor += spec.group2Data;
    dataBlocks.push(slice);
    eccBlocks.push(computeRsRemainder(slice, spec.eccPerBlock));
  }

  const totalBlocks = spec.group1Blocks + spec.group2Blocks;
  const interleaved: number[] = [];
  const maxDataBlockLen = Math.max(spec.group1Data, spec.group2Data);
  for (let pos = 0; pos < maxDataBlockLen; pos += 1) {
    for (let blockIdx = 0; blockIdx < totalBlocks; blockIdx += 1) {
      if (pos < dataBlocks[blockIdx].length) {
        interleaved.push(dataBlocks[blockIdx][pos]);
      }
    }
  }
  for (let pos = 0; pos < spec.eccPerBlock; pos += 1) {
    for (let blockIdx = 0; blockIdx < totalBlocks; blockIdx += 1) {
      interleaved.push(eccBlocks[blockIdx][pos]);
    }
  }

  return new Uint8Array(interleaved);
}

function computeFormatBits(mask: number): number {
  const data = (0b00 << 3) | (mask & 0b111);
  let rem = data << 10;
  for (let bit = 14; bit >= 10; bit -= 1) {
    if ((rem >>> bit) & 1) {
      rem ^= 0x537 << (bit - 10);
    }
  }
  return ((data << 10) | rem) ^ 0x5412;
}

function computeVersionBits(version: number): number {
  let rem = version << 12;
  for (let bit = 17; bit >= 12; bit -= 1) {
    if ((rem >>> bit) & 1) {
      rem ^= 0x1f25 << (bit - 12);
    }
  }
  return (version << 12) | rem;
}

function applyMaskCondition(mask: number, row: number, col: number): boolean {
  switch (mask) {
    case 0:
      return (row + col) % 2 === 0;
    case 1:
      return row % 2 === 0;
    case 2:
      return col % 3 === 0;
    case 3:
      return (row + col) % 3 === 0;
    case 4:
      return (Math.floor(row / 2) + Math.floor(col / 3)) % 2 === 0;
    case 5:
      return ((row * col) % 2) + ((row * col) % 3) === 0;
    case 6:
      return (((row * col) % 2) + ((row * col) % 3)) % 2 === 0;
    default:
      return (((row + col) % 2) + ((row * col) % 3)) % 2 === 0;
  }
}

function buildBaseMatrix(spec: VersionSpec): {
  modules: Uint8Array;
  isFunction: Uint8Array;
} {
  const size = spec.size;
  const modules = new Uint8Array(size * size);
  const isFunction = new Uint8Array(size * size);

  const setFn = (row: number, col: number, dark: boolean) => {
    if (row < 0 || col < 0 || row >= size || col >= size) return;
    const idx = row * size + col;
    modules[idx] = dark ? 1 : 0;
    isFunction[idx] = 1;
  };

  const drawFinder = (originRow: number, originCol: number) => {
    for (let dy = -1; dy <= 7; dy += 1) {
      for (let dx = -1; dx <= 7; dx += 1) {
        const row = originRow + dy;
        const col = originCol + dx;
        if (row < 0 || col < 0 || row >= size || col >= size) continue;
        const inOuter = dy >= 0 && dy <= 6 && dx >= 0 && dx <= 6;
        const onBorder = dy === 0 || dy === 6 || dx === 0 || dx === 6;
        const inCore = dy >= 2 && dy <= 4 && dx >= 2 && dx <= 4;
        setFn(row, col, inOuter && (onBorder || inCore));
      }
    }
  };

  drawFinder(0, 0);
  drawFinder(0, size - 7);
  drawFinder(size - 7, 0);

  for (let pos = 8; pos < size - 8; pos += 1) {
    setFn(6, pos, pos % 2 === 0);
    setFn(pos, 6, pos % 2 === 0);
  }

  const centers = spec.alignment;
  for (const centerRow of centers) {
    for (const centerCol of centers) {
      const overlapsFinder =
        (centerRow <= 8 && centerCol <= 8) ||
        (centerRow <= 8 && centerCol >= size - 9) ||
        (centerRow >= size - 9 && centerCol <= 8);
      if (overlapsFinder) continue;
      for (let dy = -2; dy <= 2; dy += 1) {
        for (let dx = -2; dx <= 2; dx += 1) {
          const dist = Math.max(Math.abs(dy), Math.abs(dx));
          setFn(centerRow + dy, centerCol + dx, dist !== 1);
        }
      }
    }
  }

  for (let idx = 0; idx < 9; idx += 1) {
    if (idx !== 6) {
      setFn(8, idx, false);
      setFn(idx, 8, false);
    }
  }
  for (let idx = 0; idx < 8; idx += 1) {
    setFn(8, size - 1 - idx, false);
    setFn(size - 1 - idx, 8, false);
  }
  setFn(size - 8, 8, true);

  if (spec.version >= 7) {
    const versionBits = computeVersionBits(spec.version);
    for (let bitIdx = 0; bitIdx < 18; bitIdx += 1) {
      const dark = Boolean((versionBits >>> bitIdx) & 1);
      const row = Math.floor(bitIdx / 3);
      const col = size - 11 + (bitIdx % 3);
      setFn(row, col, dark);
      setFn(col, row, dark);
    }
  }

  return { modules, isFunction };
}

function writeFormatBits(modules: Uint8Array, size: number, mask: number): void {
  const formatBits = computeFormatBits(mask);
  const setMod = (row: number, col: number, dark: boolean) => {
    modules[row * size + col] = dark ? 1 : 0;
  };

  for (let idx = 0; idx <= 5; idx += 1) {
    setMod(8, idx, Boolean((formatBits >>> (14 - idx)) & 1));
  }
  setMod(8, 7, Boolean((formatBits >>> 8) & 1));
  setMod(8, 8, Boolean((formatBits >>> 7) & 1));
  setMod(7, 8, Boolean((formatBits >>> 6) & 1));
  for (let idx = 9; idx < 15; idx += 1) {
    setMod(14 - idx, 8, Boolean((formatBits >>> (14 - idx)) & 1));
  }

  for (let idx = 0; idx < 8; idx += 1) {
    setMod(8, size - 1 - idx, Boolean((formatBits >>> idx) & 1));
  }
  for (let idx = 8; idx < 15; idx += 1) {
    setMod(size - 15 + idx, 8, Boolean((formatBits >>> idx) & 1));
  }
}

function evaluatePenalty(modules: Uint8Array, size: number): number {
  let penalty = 0;
  for (let row = 0; row < size; row += 1) {
    let runVal = modules[row * size];
    let runLen = 1;
    for (let col = 1; col < size; col += 1) {
      const val = modules[row * size + col];
      if (val === runVal) {
        runLen += 1;
      } else {
        if (runLen >= 5) penalty += 3 + (runLen - 5);
        runVal = val;
        runLen = 1;
      }
    }
    if (runLen >= 5) penalty += 3 + (runLen - 5);
  }
  for (let col = 0; col < size; col += 1) {
    let runVal = modules[col];
    let runLen = 1;
    for (let row = 1; row < size; row += 1) {
      const val = modules[row * size + col];
      if (val === runVal) {
        runLen += 1;
      } else {
        if (runLen >= 5) penalty += 3 + (runLen - 5);
        runVal = val;
        runLen = 1;
      }
    }
    if (runLen >= 5) penalty += 3 + (runLen - 5);
  }

  for (let row = 0; row < size - 1; row += 1) {
    for (let col = 0; col < size - 1; col += 1) {
      const top = modules[row * size + col];
      if (
        top === modules[row * size + col + 1] &&
        top === modules[(row + 1) * size + col] &&
        top === modules[(row + 1) * size + col + 1]
      ) {
        penalty += 3;
      }
    }
  }

  let darkCount = 0;
  for (let idx = 0; idx < modules.length; idx += 1) {
    darkCount += modules[idx];
  }
  const darkPercent = (darkCount * 100) / modules.length;
  penalty += Math.floor(Math.abs(darkPercent - 50) / 5) * 10;

  return penalty;
}

export interface QrMatrixResult {
  version: number;
  size: number;
  quietZone: number;
  viewBoxSize: number;
  pathData: string;
}

export function generateQrSvgData(text: string, quietZone = 4): QrMatrixResult | null {
  const trimmed = text.trim();
  if (!trimmed) return null;

  const bytes = new TextEncoder().encode(trimmed);
  const spec = selectVersion(bytes.length);
  if (!spec) return null;

  const codewords = encodeCodewords(bytes, spec);
  const { modules: baseModules, isFunction } = buildBaseMatrix(spec);
  const size = spec.size;

  let bitCursor = 0;
  const totalBits = codewords.length * 8;
  let upward = true;
  for (let rightCol = size - 1; rightCol >= 1; rightCol -= 2) {
    if (rightCol === 6) rightCol = 5;
    for (let step = 0; step < size; step += 1) {
      const row = upward ? size - 1 - step : step;
      for (let colOffset = 0; colOffset < 2; colOffset += 1) {
        const col = rightCol - colOffset;
        const idx = row * size + col;
        if (isFunction[idx]) continue;
        let bit = 0;
        if (bitCursor < totalBits) {
          bit = (codewords[bitCursor >>> 3] >>> (7 - (bitCursor & 7))) & 1;
          bitCursor += 1;
        }
        baseModules[idx] = bit;
      }
    }
    upward = !upward;
  }

  let bestModules = baseModules;
  let bestPenalty = Number.POSITIVE_INFINITY;
  for (let mask = 0; mask < 8; mask += 1) {
    const candidate = new Uint8Array(baseModules);
    for (let row = 0; row < size; row += 1) {
      for (let col = 0; col < size; col += 1) {
        const idx = row * size + col;
        if (!isFunction[idx] && applyMaskCondition(mask, row, col)) {
          candidate[idx] ^= 1;
        }
      }
    }
    writeFormatBits(candidate, size, mask);
    const penalty = evaluatePenalty(candidate, size);
    if (penalty < bestPenalty) {
      bestPenalty = penalty;
      bestModules = candidate;
    }
  }

  const commands: string[] = [];
  for (let row = 0; row < size; row += 1) {
    let col = 0;
    while (col < size) {
      if (!bestModules[row * size + col]) {
        col += 1;
        continue;
      }
      const startCol = col;
      while (col < size && bestModules[row * size + col]) {
        col += 1;
      }
      const runWidth = col - startCol;
      commands.push(`M${startCol + quietZone} ${row + quietZone}h${runWidth}v1h-${runWidth}z`);
    }
  }

  return {
    version: spec.version,
    size,
    quietZone,
    viewBoxSize: size + quietZone * 2,
    pathData: commands.join(""),
  };
}

export function resolveTotpIssuer(skuKey?: string | null, fallback?: string | null): string {
  const normalized = (skuKey || "").trim().toLowerCase();
  if (normalized.startsWith("gpt_") || normalized.includes("chatgpt")) return "ChatGPT";
  if (normalized.startsWith("ultra_") || normalized.includes("gemini")) return "Google AI";
  if (normalized.startsWith("gmail_")) return "Gmail";
  if (normalized.startsWith("claude_")) return "Claude";
  if (normalized.startsWith("grok_")) return "Grok";
  if (normalized.startsWith("cursor_")) return "Cursor";
  if (normalized.startsWith("github_")) return "GitHub";
  if (normalized.startsWith("canva_")) return "Canva";
  if (normalized.startsWith("adobe_")) return "Adobe";
  if (normalized.startsWith("capcut_")) return "CapCut";
  const asciiFallback = (fallback || "")
    .replace(/[^\x20-\x7E]+/g, " ")
    .replace(/[:/\\?#&=%]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 24);
  return asciiFallback || "AI Account";
}

export function buildOtpAuthUri(options: {
  secret: string;
  accountName: string;
  issuer: string;
  periodSeconds?: number;
  digits?: number;
}): string {
  const cleanSecret = options.secret.replace(/[\s-]+/g, "").replace(/=+$/g, "").toUpperCase();
  const cleanIssuer =
    options.issuer
      .replace(/[:/\\?#&=%]+/g, " ")
      .replace(/\s+/g, " ")
      .trim()
      .slice(0, 28) || "AI Account";
  const rawAccount = options.accountName.trim();
  const emailMatch = rawAccount.match(/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/);
  const cleanAccount = (emailMatch ? emailMatch[0] : rawAccount.replace(/\s+/g, "")).slice(0, 64) || "account";
  const label = `${encodeURIComponent(cleanIssuer)}:${encodeURIComponent(cleanAccount)}`;
  const paramsObj: Record<string, string> = {
    secret: cleanSecret,
    issuer: cleanIssuer,
  };
  const digits = options.digits ?? 6;
  const period = options.periodSeconds ?? 30;
  if (digits !== 6) {
    paramsObj.digits = String(digits);
  }
  if (period !== 30) {
    paramsObj.period = String(period);
  }
  const query = Object.entries(paramsObj)
    .map(([paramKey, paramValue]) => `${encodeURIComponent(paramKey)}=${encodeURIComponent(paramValue)}`)
    .join("&");
  return `otpauth://totp/${label}?${query}`;
}
