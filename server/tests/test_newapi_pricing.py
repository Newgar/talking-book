"""new-api 牌价成本：billing_expr 求值与旧字段兜底。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.billing.newapi_pricing import evaluate_cost_yuan
from app.providers import newapi_admin


def _expr(value: str) -> dict:
    return {"model_name": "test-model", "billing_expr": value}


def test_fixed_one_yuan_per_request() -> None:
    cost = evaluate_cost_yuan(_expr('tier("request", fixed(1))'))
    assert cost == pytest.approx(1.0)


def test_fixed_fraction_yuan_per_request() -> None:
    cost = evaluate_cost_yuan(_expr('tier("request", fixed(0.04))'))
    assert cost == pytest.approx(0.04)


def test_token_prices_are_per_million() -> None:
    cost = evaluate_cost_yuan(
        _expr('tier("base", p * 2 + c * 8)'),
        prompt_tokens=1000,
        completion_tokens=500,
    )
    assert cost == pytest.approx(0.006)


def test_cache_tokens_are_split_out_of_prompt() -> None:
    cost = evaluate_cost_yuan(
        _expr('tier("base", p * 2 + c * 8 + cr * 0.04)'),
        prompt_tokens=1000,
        completion_tokens=500,
        cache_tokens=200,
    )
    expected = (800 * 2 + 500 * 8 + 200 * 0.04) / 1_000_000
    assert cost == pytest.approx(expected)


def test_prompt_keeps_cache_tokens_when_expr_has_no_cr() -> None:
    # 表达式没有引用 cr，p 必须是完整 prompt，cache 不得减少输入成本。
    cost = evaluate_cost_yuan(
        _expr('tier("base", p * 2 + c * 8)'),
        prompt_tokens=1000,
        completion_tokens=500,
        cache_tokens=200,
    )
    expected = (1000 * 2 + 500 * 8) / 1_000_000
    assert cost == pytest.approx(expected)
    assert cost == pytest.approx(0.006)


def test_prompt_excludes_cache_tokens_when_expr_references_cr() -> None:
    cost = evaluate_cost_yuan(
        _expr('tier("base", p * 2 + c * 8 + cr * 0.04)'),
        prompt_tokens=1000,
        completion_tokens=500,
        cache_tokens=200,
    )
    expected = (800 * 2 + 500 * 8 + 200 * 0.04) / 1_000_000
    assert cost == pytest.approx(expected)
    assert cost == pytest.approx(0.005608)


def test_fixed_cost_is_per_request_regardless_of_usage() -> None:
    assert evaluate_cost_yuan(_expr('tier("image", fixed(1))')) == pytest.approx(1.0)
    assert evaluate_cost_yuan(
        _expr('tier("image", fixed(1))'), image_count=5
    ) == pytest.approx(1.0)
    assert evaluate_cost_yuan(
        _expr('tier("image", fixed(0.23))')
    ) == pytest.approx(0.23)


def test_image_count_only_multiplies_when_expression_references_it() -> None:
    cost = evaluate_cost_yuan(
        _expr('tier("image", fixed(1)) * image_count'),
        image_count=2,
    )
    assert cost == pytest.approx(2.0)


def test_task_usage_fact_billed_as_request_cost() -> None:
    cost = evaluate_cost_yuan(
        _expr('tier("base", u("images_up_to_1_5k") * 0.12)'),
        usage_facts={"images_up_to_1_5k": 1},
    )
    assert cost == pytest.approx(0.12)


def test_task_usage_with_explicit_zero_unit_price() -> None:
    cost = evaluate_cost_yuan(
        _expr(
            'tier("base", u("images_above_1_5k") * 0.12'
            ' + u("input_images") * 0)'
        ),
        usage_facts={"images_above_1_5k": 1, "input_images": 1},
    )
    assert cost == pytest.approx(0.12)


def test_legacy_model_price_is_per_request() -> None:
    assert evaluate_cost_yuan({"model_price": 0.25}) == pytest.approx(0.25)
    # 按次字段是单次调用成本，不随 image_count 放大。
    assert evaluate_cost_yuan(
        {"model_price": 0.25}, image_count=3
    ) == pytest.approx(0.25)


def test_legacy_model_ratio_uses_quota_per_unit() -> None:
    cost = evaluate_cost_yuan(
        {"model_ratio": 37.5, "completion_ratio": 2},
        prompt_tokens=1000,
        completion_tokens=500,
        quota_per_unit=500000,
    )
    # input_per_m = 37.5 * 1e6 / 500000 = 75；output_per_m = 150
    assert cost == pytest.approx(1000 / 1_000_000 * 75 + 500 / 1_000_000 * 150)
    assert cost == pytest.approx(0.15)


def test_legacy_model_ratio_keeps_full_prompt_without_cache_split() -> None:
    # 旧字段没有 cache 概念，prompt 用完整值，不扣 cache。
    cost = evaluate_cost_yuan(
        {"model_ratio": 37.5, "completion_ratio": 2},
        prompt_tokens=1000,
        completion_tokens=500,
        cache_tokens=200,
        quota_per_unit=500000,
    )
    assert cost == pytest.approx(0.15)


def test_missing_pricing_returns_none() -> None:
    assert evaluate_cost_yuan({}) is None
    assert evaluate_cost_yuan({"model_name": "test-model"}) is None
    assert evaluate_cost_yuan({"billing_expr": ""}) is None
    assert evaluate_cost_yuan({"billing_expr": "   "}) is None


def test_invalid_or_negative_expression_returns_none() -> None:
    assert evaluate_cost_yuan(_expr("1 / 0")) is None
    assert evaluate_cost_yuan(_expr('tier("base", p * -2)'), prompt_tokens=10) is None
    assert evaluate_cost_yuan(_expr("tier(")) is None


def test_zero_cost_is_legal() -> None:
    assert evaluate_cost_yuan(_expr('tier("base", fixed(0))')) == 0.0


def test_version_prefix_and_request_rules_are_stripped() -> None:
    cost = evaluate_cost_yuan(
        _expr('v1:tier("base", p * 2)|||(header("x-tier") == "fast" ? 2 : 1)'),
        prompt_tokens=1_000_000,
    )
    assert cost == pytest.approx(2.0)


def test_get_pricing_items_caches_for_sixty_seconds(monkeypatch) -> None:
    calls: list[str] = []

    def fake_public(path, *, base_url=None):
        calls.append(path)
        return {"data": [{"model_name": "gpt-4o-mini"}, "not-a-dict"]}

    monkeypatch.setattr(newapi_admin, "_get_public", fake_public)
    monkeypatch.setattr(
        newapi_admin, "settings", SimpleNamespace(mock_providers=False)
    )
    newapi_admin.clear_pricing_cache()

    first = newapi_admin.get_pricing_items()
    second = newapi_admin.get_pricing_items()

    assert first == [{"model_name": "gpt-4o-mini"}]
    assert second == first
    assert calls == ["/api/pricing"]


def test_get_pricing_items_empty_in_mock_mode(monkeypatch) -> None:
    monkeypatch.setattr(
        newapi_admin, "settings", SimpleNamespace(mock_providers=True)
    )
    newapi_admin.clear_pricing_cache()

    assert newapi_admin.get_pricing_items() == []


def test_get_pricing_items_rejects_bad_structure(monkeypatch) -> None:
    monkeypatch.setattr(
        newapi_admin,
        "_get_public",
        lambda path, *, base_url=None: {"auto_groups": ["default"]},
    )
    monkeypatch.setattr(
        newapi_admin, "settings", SimpleNamespace(mock_providers=False)
    )
    newapi_admin.clear_pricing_cache()

    with pytest.raises(newapi_admin.NewAPIError):
        newapi_admin.get_pricing_items()
