from __future__ import annotations

from contextlib import closing
from pathlib import Path
import re

from fastapi.routing import APIRoute

from backend.agent_service import DEFAULT_AGENT_CATALOG
from backend.agiso import (
    AGISO_GUIDE_TEMPLATES,
    format_delivery_message,
)
from backend.app import create_app
from backend.config import Settings
from backend.db import Ledger
from backend.gateways import DryRunCanboso
from backend.service import (
    CLAUDE_API_NGHIMMO_BASE_URL,
    CLAUDE_API_NGHIMMO_CHECK_URL,
    CLAUDE_API_NGHIMMO_REDEEM_URL,
    SKUS,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
PLAN2_ROOT = Path(__file__).resolve().parents[1]


def test_31_sku_alignment_and_updated_product_ids() -> None:
    assert len(SKUS) == 53
    assert "gpt_pro_200" in SKUS
    assert "gpt_pro_500" in SKUS
    assert "ultra_exclusive_admin_2m" not in SKUS

    expected_drifted_ids = {
        "capcut_pro_30d": "6b202306c3fc8a99a25ed103",
        "gmail_multi_trial": "6b1711233c147a05e8ec67b3",
        "ultra_shared_slot_random": "6b20106bc3fc8a99a255b9e7",
        "elevenlabs_131k": "6b1cbe27160111bfb64cde78",
        "elevenlabs_300k": "6b1cbde0160111bfb64cc517",
        "elevenlabs_1m": "6b1cbf7d160111bfb64d4a64",
    }
    for sku_key, expected_pid in expected_drifted_ids.items():
        assert SKUS[sku_key]["product_id"] == expected_pid

    dry_products = DryRunCanboso().products
    for sku_key, sku_meta in SKUS.items():
        pid = sku_meta["product_id"]
        assert pid in dry_products, f"DryRunCanboso missing product_id {pid} for {sku_key}"

    agent_sku_keys = set(DEFAULT_AGENT_CATALOG.keys())
    assert len(DEFAULT_AGENT_CATALOG) == 53
    assert agent_sku_keys == set(SKUS.keys())

    sku_spec_doc = (REPO_ROOT / "docs" / "sku-and-copy-spec.md").read_text(encoding="utf-8")
    missing_in_doc = [key for key in SKUS if key not in sku_spec_doc]
    assert missing_in_doc == [], f"Missing SKU keys in docs/sku-and-copy-spec.md: {missing_in_doc}"

    sku_profiles_ts = (PLAN2_ROOT / "frontend" / "src" / "utils" / "skuProfiles.ts").read_text(encoding="utf-8")
    missing_in_ui = [key for key in SKUS if key not in sku_profiles_ts]
    assert missing_in_ui == [], f"Missing SKU keys in skuProfiles.ts: {missing_in_ui}"


def test_exclusive_admin_canboso_tier_defaults_present() -> None:
    settings = Settings()
    assert settings.exclusive_admin_fulfillment_provider == "canboso"
    assert settings.exclusive_admin_tier_strategy == "vip_first"
    assert settings.exclusive_admin_standard_product_id == "6b1698e604feb2c14e743f59"
    assert settings.exclusive_admin_standard_max_cost_usd == 74.0
    assert settings.exclusive_admin_vip_product_id == "6b1b706772c369a98dd224b9"
    assert settings.exclusive_admin_vip_max_cost_usd == 85.0
    assert settings.exclusive_admin_vip_pro_product_id == "6b1d4081160111bfb675e511"
    assert settings.exclusive_admin_vip_pro_max_cost_usd == 102.0

    dry_products = DryRunCanboso().products
    for pid in (
        settings.exclusive_admin_standard_product_id,
        settings.exclusive_admin_vip_product_id,
        settings.exclusive_admin_vip_pro_product_id,
    ):
        assert pid in dry_products
        assert dry_products[pid]["availability"]["available"] > 0


def test_claude_api_nghimmo_urls_and_no_grey_market_slang() -> None:
    assert CLAUDE_API_NGHIMMO_BASE_URL == "https://api.nghimmo.com"
    assert CLAUDE_API_NGHIMMO_REDEEM_URL == "https://api.nghimmo.com/redeem"
    assert CLAUDE_API_NGHIMMO_CHECK_URL == "https://api.nghimmo.com/check"

    for sku_key in ("claude_api_10m", "claude_api_50m"):
        msg = format_delivery_message(
            sku_title=SKUS[sku_key]["title"],
            product_type=SKUS[sku_key]["product_type"],
            code="CLAU-TEST-0001",
            redeem_url="https://redeem.example.com/r/CLAU-TEST-0001",
            sku_key=sku_key,
            channel="taobao",
        )
        assert "https://api.nghimmo.com" in msg
        assert "https://api.nghimmo.com/redeem" in msg
        assert "https://api.nghimmo.com/check" in msg

    agiso_source = (PLAN2_ROOT / "backend" / "agiso.py").read_text(encoding="utf-8")
    forbidden_phrases = ("死亡（DIE）", "死亡(DIE)", "9Router", "印度正规", "UPI")
    for phrase in forbidden_phrases:
        assert phrase not in agiso_source, f"Forbidden slang {phrase!r} found in agiso.py"
    for tpl in AGISO_GUIDE_TEMPLATES.values():
        for phrase in forbidden_phrases:
            assert phrase not in tpl["guide"]


def test_all_api_v1_routes_documented_in_api_contract(tmp_path: Path) -> None:
    app = create_app(
        Settings(
            db_path=tmp_path / "contract.sqlite3",
            storage_dir=tmp_path / "private",
            execution_mode="dry_run",
        )
    )
    contract_text = (PLAN2_ROOT / "API_CONTRACT.md").read_text(encoding="utf-8")
    live_pairs = {
        (method, route.path)
        for route in app.routes
        if isinstance(route, APIRoute) and route.path.startswith("/api/v1/")
        for method in (route.methods or set())
        if method not in {"HEAD", "OPTIONS"}
    }
    doc_pairs = {
        (method, path.rstrip(".,:;`"))
        for method, path in re.findall(
            r"\b(GET|POST|PUT|PATCH|DELETE)\s+(/api/v1/[A-Za-z0-9_{}/-]+)",
            contract_text,
        )
        if "*" not in path
    }
    assert len(live_pairs) >= 85
    missing = sorted(live_pairs - doc_pairs)
    extra = sorted(doc_pairs - live_pairs)
    assert missing == [], f"Undocumented (METHOD, path) routes in API_CONTRACT.md: {missing}"
    assert extra == [], f"Ghost (METHOD, path) routes in API_CONTRACT.md: {extra}"
    assert "46 SKU" not in contract_text, "Stale '46 SKU' reference found in API_CONTRACT.md"
    assert "reference_no" not in contract_text, "Stale 'reference_no' field found in API_CONTRACT.md"


def test_five_composite_indexes_created_on_codes(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "indexes.sqlite3")
    with closing(ledger.connect()) as conn:
        index_rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='codes'"
        ).fetchall()
        indexed_cols: set[tuple[str, ...]] = set()
        for row in index_rows:
            idx_name = row["name"]
            info = conn.execute(f"PRAGMA index_info('{idx_name}')").fetchall()
            cols = tuple(item["name"] for item in sorted(info, key=lambda r: r["seqno"]))
            indexed_cols.add(cols)

    expected_composite_indexes = {
        ("status", "sku_key"),
        ("channel", "status", "created_at"),
        ("sku_key", "created_at"),
        ("status", "updated_at"),
        ("status", "last_polled_at"),
    }
    for expected in expected_composite_indexes:
        assert expected in indexed_cols, f"Missing composite index {expected}; got {sorted(indexed_cols)}"


def test_ops_guardrails_pre_commit_cloud_rollback_and_smart_ops() -> None:
    pre_commit = (REPO_ROOT / ".githooks" / "pre-commit").read_text(encoding="utf-8")
    assert ".codex-attachments/" in pre_commit or ".codex-attachments/*" in pre_commit

    cloud_ps1 = (REPO_ROOT / "scripts" / "plan2-cloud.ps1").read_text(encoding="utf-8")
    assert "app-snapshot.tar.gz" in cloud_ps1
    assert "自动回滚" in cloud_ps1 or "auto-rollback" in cloud_ps1.lower() or "rollback" in cloud_ps1.lower()

    smart_ops = (REPO_ROOT / "scripts" / "smart_16688_ops.py").read_text(encoding="utf-8")
    assert "PLAN2_EGO_BASE_DIR" in smart_ops
    assert "julianday(submitted_at) >= julianday(?)" in smart_ops
    assert "julianday(updated_at) >= julianday(?)" in smart_ops


def _parse_sku_table(md_text: str) -> dict[str, list[str]]:
    rows: dict[str, list[str]] = {}
    for line in md_text.splitlines():
        if not line.startswith("|"):
            continue
        parts = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(parts) < 10:
            continue
        key = parts[0].strip("`")
        if key in SKUS and key not in rows:
            rows[key] = parts
    return rows


def test_31_sku_zero_drift_across_service_spec_and_api_contract() -> None:
    spec_path = REPO_ROOT / "docs" / "sku-and-copy-spec.md"
    contract_path = PLAN2_ROOT / "API_CONTRACT.md"
    service_path = PLAN2_ROOT / "backend" / "service.py"

    spec_text = spec_path.read_text(encoding="utf-8")
    contract_text = contract_path.read_text(encoding="utf-8")
    service_text = service_path.read_text(encoding="utf-8")

    spec_rows = _parse_sku_table(spec_text)
    contract_rows = _parse_sku_table(contract_text)
    assert set(spec_rows.keys()) == set(SKUS.keys())
    assert set(contract_rows.keys()) == set(SKUS.keys())

    for sku_key, sku in SKUS.items():
        ref_str = f"${sku['reference_price_usd']:.2f}"
        max_str = f"${sku['max_cost_usd']:.2f}"
        expected_goods_no = str(sku.get("goods_no") or "").strip()

        sp = spec_rows[sku_key]
        assert sp[1].strip("`") == sku["code_prefix"], f"spec prefix mismatch: {sku_key}"
        assert sp[2] == sku["title"], f"spec title mismatch: {sku_key}"
        assert sp[3].strip("`") == sku["fulfillment_flow"], f"spec flow mismatch: {sku_key}"
        assert sp[4].strip("`") == sku["delivery_format"], f"spec format mismatch: {sku_key}"
        assert sp[5].strip("`") == sku["product_type"], f"spec product_type mismatch: {sku_key}"
        assert sp[6].strip("`") == sku["product_id"], f"spec product_id mismatch: {sku_key}"
        spec_goods_no = sp[7].strip("`")
        if expected_goods_no:
            assert spec_goods_no == expected_goods_no, f"spec goods_no mismatch: {sku_key}"
        else:
            assert spec_goods_no in {"后台配置", "—", ""}, f"spec unexpected goods_no: {sku_key}={spec_goods_no}"
        assert sp[8].strip("`") == ref_str, f"spec reference_price_usd mismatch: {sku_key}"
        assert sp[9].strip("`") == max_str, f"spec max_cost_usd mismatch: {sku_key}"

        ct = contract_rows[sku_key]
        assert ct[1].strip("`") == sku["code_prefix"], f"contract prefix mismatch: {sku_key}"
        assert ct[2] == sku["title"], f"contract title mismatch: {sku_key}"
        assert ct[3].strip("`") == sku["product_type"], f"contract product_type mismatch: {sku_key}"
        assert ct[4].strip("`") == sku["fulfillment_flow"], f"contract flow mismatch: {sku_key}"
        assert ct[5].strip("`") == sku["delivery_format"], f"contract format mismatch: {sku_key}"
        assert ct[6].strip("`") == sku["product_id"], f"contract product_id mismatch: {sku_key}"
        contract_goods_no = ct[7].strip("`")
        if expected_goods_no:
            assert contract_goods_no == expected_goods_no, f"contract goods_no mismatch: {sku_key}"
        else:
            assert contract_goods_no in {"—", ""}, f"contract unexpected goods_no: {sku_key}={contract_goods_no}"
        assert ct[8].strip("`") == ref_str, f"contract reference_price_usd mismatch: {sku_key}"
        assert ct[9].strip("`") == max_str, f"contract max_cost_usd mismatch: {sku_key}"

    agiso_text = (PLAN2_ROOT / "backend" / "agiso.py").read_text(encoding="utf-8")
    sku_profiles_text = (PLAN2_ROOT / "frontend" / "src" / "utils" / "skuProfiles.ts").read_text(encoding="utf-8")
    redeem_page_text = (PLAN2_ROOT / "frontend" / "src" / "pages" / "RedeemPage.tsx").read_text(encoding="utf-8")
    admin_sku_meta_text = (PLAN2_ROOT / "frontend" / "src" / "utils" / "adminSkuMeta.ts").read_text(encoding="utf-8")

    for label, text in (
        ("service.py", service_text),
        ("agiso.py", agiso_text),
        ("docs/sku-and-copy-spec.md", spec_text),
        ("plan2_redeem_service/API_CONTRACT.md", contract_text),
        ("frontend/src/utils/skuProfiles.ts", sku_profiles_text),
        ("frontend/src/pages/RedeemPage.tsx", redeem_page_text),
        ("frontend/src/utils/adminSkuMeta.ts", admin_sku_meta_text),
    ):
        for banned in ("永不过期", "永久不过期", "掉包"):
            assert banned not in text, f"Forbidden wording {banned!r} found in {label}"

    for label, text in (
        ("agiso.py", agiso_text),
        ("frontend/src/utils/skuProfiles.ts", sku_profiles_text),
        ("frontend/src/pages/RedeemPage.tsx", redeem_page_text),
    ):
        for banned in ("顶级", "最省心"):
            assert banned not in text, f"Buyer-facing ad redline wording {banned!r} found in {label}"


def test_group_b_new_skus_and_elevenlabs_cap(tmp_path: Path) -> None:
    from backend.agiso import resolve_agiso_guide_key
    from backend.service import _TWO_FACTOR_ACCOUNT_SKUS

    app = create_app(
        Settings(
            db_path=tmp_path / "group_b.sqlite3",
            storage_dir=tmp_path / "private",
            execution_mode="dry_run",
        )
    )
    svc = app.state.service

    assert SKUS["elevenlabs_1m"]["reference_price_usd"] == 15.12
    assert SKUS["elevenlabs_1m"]["max_cost_usd"] == 17.50
    assert DEFAULT_AGENT_CATALOG["elevenlabs_1m"]["default_price_fen"] == 12499
    assert DEFAULT_AGENT_CATALOG["elevenlabs_1m"]["suggested_retail_fen"] == 13999

    for key in (
        "gmail_vip_2fa",
        "gmail_kr_aged_2fa",
        "gmail_aged_2010_2022",
        "gmail_clean_aged_2fa",
    ):
        assert key in _TWO_FACTOR_ACCOUNT_SKUS
    for key in (
        "gmail_old_ytb_trial",
        "gmail_vip_2fa",
        "gmail_kr_aged_2fa",
        "gmail_aged_2010_2022",
        "gmail_clean_aged_2fa",
    ):
        parsed = svc._safe_delivery(
            {"accounts": ["demo@gmail.com|pass123|JBSWY3DPEHPK3PXP"]},
            sku_key=key,
        )
        assert any(c["label"] == "2FA 密钥" and c["value"] == "JBSWY3DPEHPK3PXP" for c in parsed["credentials"])
        parsed_four = svc._safe_delivery(
            {"accounts": ["demo@gmail.com|pass123|recovery@example.com|JBSWY3DPEHPK3PXP"]},
            sku_key=key,
        )
        assert any(c["label"] == "辅助邮箱" and c["value"] == "recovery@example.com" for c in parsed_four["credentials"])
        assert any(c["label"] == "2FA 密钥" and c["value"] == "JBSWY3DPEHPK3PXP" for c in parsed_four["credentials"])
        parsed_rec_only = svc._safe_delivery(
            {"accounts": ["demo@gmail.com|pass123|recovery@example.com"]},
            sku_key=key,
        )
        assert any(c["label"] == "辅助邮箱" and c["value"] == "recovery@example.com" for c in parsed_rec_only["credentials"])
        assert not any(c["label"] == "2FA 密钥" for c in parsed_rec_only["credentials"])

    for slot_key in ("gemini_pro_1m_slot_5tb", "gemini_pro_3m_slot"):
        assert SKUS[slot_key]["product_type"] == "slot"
        assert SKUS[slot_key]["fulfillment_flow"] == "generic_slot"
        assert SKUS[slot_key]["retention_upgrade_eligible"] is False

    assert SKUS["gemini_pro_1m_slot_5tb"]["product_id"] == "6af815664d43348b7c851c12"
    assert SKUS["gemini_pro_1m_slot_5tb"]["reference_price_usd"] == 3.77
    assert SKUS["gemini_pro_1m_slot_5tb"]["max_cost_usd"] == 4.50
    gp1m_msg = format_delivery_message(
        sku_title=SKUS["gemini_pro_1m_slot_5tb"]["title"],
        product_type=SKUS["gemini_pro_1m_slot_5tb"]["product_type"],
        code="GP1M-TEST-0001",
        redeem_url="https://redeem.example.com/r/GP1M-TEST-0001",
        sku_key="gemini_pro_1m_slot_5tb",
        channel="taobao",
    )
    assert "共享每周反重力" in gp1m_msg
    assert "50%" in gp1m_msg

    assert SKUS["gemini_plus_12m_link"]["delivery_format"] == "invite_link"
    assert SKUS["deepseek_api_30"]["delivery_format"] == "voucher"
    assert SKUS["gemini_api_vibi_10"]["delivery_format"] == "voucher"
    assert SKUS["minimax_300k"]["delivery_format"] == "voucher"

    link_parsed = svc._safe_delivery(
        {"accounts": ["https://one.google.com/ai-student?token=DRYRUN"]},
        sku_key="gemini_plus_12m_link",
    )
    assert any("https://one.google.com/ai-student" in c["value"] for c in link_parsed["credentials"])

    ds_parsed = svc._safe_delivery(
        {"accounts": ["https://vibi.top|VIBI-DS30-DRYRUN-01"]},
        sku_key="deepseek_api_30",
    )
    assert any("VIBI-DS30-DRYRUN-01" in c["value"] for c in ds_parsed["credentials"])

    assert SKUS["gpt_plus_apple"]["reference_price_usd"] == 7.69
    assert SKUS["gpt_plus_apple"]["max_cost_usd"] == 9.50
    assert SKUS["gpt_plus_apple_new"]["product_id"] == "6ac74ac2247ad165e50456de"
    assert SKUS["gpt_plus_apple_new"]["reference_price_usd"] == 7.69
    assert SKUS["gpt_plus_apple_new"]["max_cost_usd"] == 9.50
    assert SKUS["gpt_plus_24h"]["code_prefix"] == "GP24"
    assert SKUS["gpt_plus_24h"]["product_id"] == "6b0828113eee0b05f329a979"
    assert SKUS["gpt_plus_24h"]["reference_price_usd"] == 3.66
    assert SKUS["gpt_plus_24h"]["max_cost_usd"] == 4.60
    assert DEFAULT_AGENT_CATALOG["gpt_plus_24h"]["agent_enabled"] == 0

    gp24_parsed = svc._safe_delivery(
        {"accounts": ["u@example.com|Pass!24|JBSWY3DPEHPK3PXP|rec@example.com"]},
        sku_key="gpt_plus_24h",
    )
    creds = {c["label"]: c["value"] for c in gp24_parsed["credentials"]}
    assert creds["2FA 密钥"] == "JBSWY3DPEHPK3PXP"
    assert creds["辅助邮箱"] == "rec@example.com"

    assert resolve_agiso_guide_key("gpt_plus_24h") == "gpt_plus_24h_direct"
    assert "24 小时首登质保" in AGISO_GUIDE_TEMPLATES["gpt_plus_24h_direct"]["guide"]
    assert "不符合免费试用条件" in AGISO_GUIDE_TEMPLATES["gemini_plus_link"]["guide"]

    assert SKUS["gpt_plus_king_30d"]["code_prefix"] == "GPK3"
    assert SKUS["gpt_plus_king_30d"]["product_id"] == "6b2975548e937af9c58c4a98"
    assert SKUS["gpt_plus_king_30d"]["reference_price_usd"] == 9.47
    assert SKUS["gpt_plus_king_30d"]["max_cost_usd"] == 11.00
    assert DEFAULT_AGENT_CATALOG["gpt_plus_king_30d"]["agent_enabled"] == 0
    assert resolve_agiso_guide_key("gpt_plus_king_30d") == "gpt_plus_king_direct"
    assert "严禁使用 Codex" in AGISO_GUIDE_TEMPLATES["gpt_plus_king_direct"]["guide"]

    assert SKUS["gpt_plus_student_4m"]["code_prefix"] == "GPS4"
    assert SKUS["gpt_plus_student_4m"]["product_id"] == "6acaf57afac01298227a1117"
    assert SKUS["gpt_plus_student_4m"]["reference_price_usd"] == 30.38
    assert SKUS["gpt_plus_student_4m"]["max_cost_usd"] == 34.00
    assert DEFAULT_AGENT_CATALOG["gpt_plus_student_4m"]["agent_enabled"] == 0
    assert resolve_agiso_guide_key("gpt_plus_student_4m") == "gpt_plus_student_4m_direct"
    assert "4 个月" in AGISO_GUIDE_TEMPLATES["gpt_plus_student_4m_direct"]["guide"]

    assert SKUS["gpt_go_1m"]["code_prefix"] == "GPGO"
    assert SKUS["gpt_go_1m"]["product_id"] == "6ad4cac8c548a1744baaf7fb"
    assert SKUS["gpt_go_1m"]["reference_price_usd"] == 2.86
    assert SKUS["gpt_go_1m"]["max_cost_usd"] == 3.80
    assert DEFAULT_AGENT_CATALOG["gpt_go_1m"]["agent_enabled"] == 0
    assert resolve_agiso_guide_key("gpt_go_1m") == "gpt_go_direct"
    gpgo_parsed = svc._safe_delivery(
        {"accounts": ["go@example.com|Pass!Go|JBSWY3DPEHPK3PXP|go-rec@example.com"]},
        sku_key="gpt_go_1m",
    )
    gpgo_creds = {c["label"]: c["value"] for c in gpgo_parsed["credentials"]}
    assert gpgo_creds["2FA 密钥"] == "JBSWY3DPEHPK3PXP"
    assert gpgo_creds["辅助邮箱"] == "go-rec@example.com"


def test_doc_sku_and_plan2_table_counts_match_runtime(tmp_path: Path) -> None:
    contract_text = (PLAN2_ROOT / "API_CONTRACT.md").read_text(encoding="utf-8")
    contract_count = re.search(r"### 2\.1 SKU 定义 \(`sku_key`，共\s*(\d+)\s*个\)", contract_text)
    assert contract_count is not None
    assert int(contract_count.group(1)) == len(SKUS)

    spec_text = (REPO_ROOT / "docs" / "sku-and-copy-spec.md").read_text(encoding="utf-8")
    spec_count = re.search(r"以下\s*(\d+)\s*个 SKU 与", spec_text)
    assert spec_count is not None
    assert int(spec_count.group(1)) == len(SKUS)

    generic_slot_count = sum(1 for item in SKUS.values() if item["fulfillment_flow"] == "generic_slot")
    direct_account_count = sum(1 for item in SKUS.values() if item["fulfillment_flow"] == "direct_account")
    assert f"generic_slot`（共 {generic_slot_count} 款" in contract_text
    assert f"direct_account`（其余 {direct_account_count} 个" in contract_text
    assert f"通用邮箱邀请席位，{generic_slot_count} 款" in spec_text
    assert f"直发成品/链接/API/兑换券，{direct_account_count} 款" in spec_text

    ledger = Ledger(tmp_path / "table-count.sqlite3")
    with closing(ledger.connect()) as conn:
        runtime_tables = [
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        ]
    arch_text = (REPO_ROOT / "docs" / "architecture.md").read_text(encoding="utf-8")
    arch_plan2_tables = re.search(r"backend/db\.py`，共\s*(\d+)\s*张表", arch_text)
    assert arch_plan2_tables is not None
    assert int(arch_plan2_tables.group(1)) == len(runtime_tables)


def test_brand_spelling_unified_to_xiadie() -> None:
    brand_ts = (PLAN2_ROOT / "frontend" / "src" / "utils" / "brand.ts").read_text(encoding="utf-8")
    wallpaper_tsx = (
        PLAN2_ROOT / "frontend" / "src" / "components" / "BuyerWallpaper.tsx"
    ).read_text(encoding="utf-8")
    assert 'SELF_BRAND_NAME = "瑕蝶 AI 自助提货"' in brand_ts
    assert 'SELF_BRAND_SHORT = "瑕蝶 AI"' in brand_ts
    assert 'WALLPAPER_VIDEO_URL = "/media/%E7%91%95%E8%9D%B6.mp4"' in wallpaper_tsx

    public_media = PLAN2_ROOT / "frontend" / "public" / "media"
    dist_media = PLAN2_ROOT / "frontend" / "dist" / "media"
    assert (public_media / "瑕蝶.mp4").is_file()
    assert not (public_media / "遐蝶.mp4").exists()
    assert (dist_media / "瑕蝶.mp4").is_file()
    assert not (dist_media / "遐蝶.mp4").exists()

    checked_paths = (
        REPO_ROOT / "docs" / "index.md",
        REPO_ROOT / "docs" / "adr" / "0003-plan2-cloud-prod-and-copy-redlines.md",
        REPO_ROOT / "docs" / "sku-and-copy-spec.md",
        REPO_ROOT / "scripts" / "generate_storefront_pack.py",
        PLAN2_ROOT / "API_CONTRACT.md",
        PLAN2_ROOT / "frontend" / "DESIGN_REFERENCE.md",
        PLAN2_ROOT / "frontend" / "assets-manifest.json",
        PLAN2_ROOT / "frontend" / "src" / "utils" / "brand.ts",
        PLAN2_ROOT / "frontend" / "src" / "components" / "BuyerWallpaper.tsx",
        PLAN2_ROOT / "frontend" / "src" / "components" / "uiPrimitives.test.tsx",
        PLAN2_ROOT / "backend" / "agiso.py",
        PLAN2_ROOT / "backend" / "service.py",
    )
    for path in checked_paths:
        text = path.read_text(encoding="utf-8")
        rel = path.relative_to(REPO_ROOT).as_posix()
        assert "遐蝶" not in text, f"Deprecated brand spelling '遐蝶' found in {rel}"
        assert "%e9%81%90" not in text.lower(), f"Deprecated brand media URL found in {rel}"
