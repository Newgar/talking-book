"""按 new-api ``/api/pricing`` 的 ``billing_expr`` 牌价计算单次上游成本（元）。

对齐 new-api ``pkg/billingexpr``（见上游 ``expr.md``）的 v1 语义：

- 表达式里的 token 单价是「美元/百万 token」，``fixed(amount)`` 是「美元/次」；
- ``fixed(amount)`` 内部返回 ``amount * 1_000_000``，与 new-api 的 quota 口径一致；
- 含 ``u("key")`` 的任务用量表达式直接返回本次美元成本，不再除以 1e6；
- new-api 牌价虽以美元标价，但本项目**直接当人民币用**，不做汇率换算；
- cache 归一化：仅当表达式显式引用 ``cr`` 时，才把 cache token 从 ``p`` 扣除；
- 旧字段兜底：``model_price``（按次，单次调用）/ ``model_ratio + quota_per_unit``
  （按 token，输入用完整 prompt，不拆 cache）。

只做安全求值：不 ``eval``，不依赖外部包，失败一律返回 ``None``。
"""

from __future__ import annotations

import logging
import math
import re
from decimal import Decimal, InvalidOperation
from typing import Any

logger = logging.getLogger("diandushu.billing.newapi_pricing")

__all__ = ["evaluate_cost_yuan"]

_NUM_RE = re.compile(r"[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")
_TASK_USAGE_RE = re.compile(r"\bu\s*\(", re.I)
_CR_RE = re.compile(r"\bcr\b", re.I)

#: billing_expr 中的 token / 数量变量，未显式赋值时按 0 处理。
_TOKEN_VARS = (
    "p",
    "c",
    "len",
    "cr",
    "cc",
    "cc1h",
    "img",
    "img_o",
    "img_cr",
    "ai",
    "ao",
    "image_count",
)

_KEYWORDS = {
    "tier",
    "fixed",
    "u",
    "max",
    "min",
    "abs",
    "ceil",
    "floor",
    "has",
    "param",
    "header",
    "hour",
    "minute",
    "weekday",
    "month",
    "day",
    "true",
    "false",
}

_ONE_MILLION = Decimal(1_000_000)


# ---------- 表达式预处理 ----------


def _strip_version_and_rules(expr: str) -> str:
    """去掉 ``v1:`` 版本前缀与 ``|||`` 之后的请求倍率段。"""
    text = expr.strip()
    if text.lower().startswith("v1:"):
        text = text[3:].strip()
    if "|||" in text:
        text = text.split("|||", 1)[0].strip()
    return text


# ---------- 安全求值（billingexpr 子集） ----------


class _EvalError(Exception):
    pass


def _tokenize_expr(text: str) -> list[tuple[str, Any]]:
    s = text
    i = 0
    n = len(s)
    out: list[tuple[str, Any]] = []
    while i < n:
        ch = s[i]
        if ch.isspace():
            i += 1
            continue
        if ch in "(){},?:":
            out.append((ch, ch))
            i += 1
            continue
        if ch in "+-*/":
            out.append(("op", ch))
            i += 1
            continue
        if ch in "=!<>":
            if i + 1 < n and s[i : i + 2] in ("==", "!=", "<=", ">="):
                out.append(("cmp", s[i : i + 2]))
                i += 2
            elif ch in "<>":
                out.append(("cmp", ch))
                i += 1
            else:
                raise _EvalError(f"意外符号：{ch}")
            continue
        if ch == "&" and i + 1 < n and s[i + 1] == "&":
            out.append(("logic", "&&"))
            i += 2
            continue
        if ch == "|" and i + 1 < n and s[i + 1] == "|":
            out.append(("logic", "||"))
            i += 2
            continue
        if ch in "\"'":
            quote = ch
            j = i + 1
            buf: list[str] = []
            while j < n and s[j] != quote:
                if s[j] == "\\" and j + 1 < n:
                    buf.append(s[j + 1])
                    j += 2
                    continue
                buf.append(s[j])
                j += 1
            if j >= n:
                raise _EvalError("未闭合字符串")
            out.append(("str", "".join(buf)))
            i = j + 1
            continue
        if ch.isdigit() or (ch == "." and i + 1 < n and s[i + 1].isdigit()):
            m = _NUM_RE.match(s, i)
            if not m:
                raise _EvalError(f"非法数字：{s[i:]!r}")
            out.append(("num", Decimal(m.group(0))))
            i = m.end()
            continue
        if ch.isalpha() or ch == "_":
            j = i + 1
            while j < n and (s[j].isalnum() or s[j] == "_"):
                j += 1
            word = s[i:j]
            low = word.lower()
            if low in _KEYWORDS:
                out.append(("kw", low))
            else:
                out.append(("id", word))
            i = j
            continue
        raise _EvalError(f"无法识别的字符：{ch!r}")
    return out


class _Parser:
    def __init__(self, tokens: list[tuple[str, Any]], env: dict[str, Any]) -> None:
        self.tokens = tokens
        self.i = 0
        self.env = env

    def _peek(self) -> tuple[str, Any] | None:
        if self.i >= len(self.tokens):
            return None
        return self.tokens[self.i]

    def _eat(self, kind: str | None = None, value: Any = None) -> tuple[str, Any]:
        tok = self._peek()
        if tok is None:
            raise _EvalError("表达式意外结束")
        if kind is not None and tok[0] != kind:
            raise _EvalError(f"期望 {kind}，得到 {tok}")
        if value is not None and tok[1] != value:
            raise _EvalError(f"期望 {value!r}，得到 {tok}")
        self.i += 1
        return tok

    def parse(self) -> Decimal:
        value = self._ternary()
        if self._peek() is not None:
            raise _EvalError(f"多余 token：{self._peek()}")
        if not isinstance(value, Decimal):
            value = Decimal(str(value))
        if not value.is_finite():
            raise _EvalError("非有限结果")
        return value

    def _ternary(self) -> Any:
        cond = self._logic_or()
        if self._peek() == ("?", "?"):
            self._eat("?", "?")
            a = self._ternary()
            self._eat(":", ":")
            b = self._ternary()
            return a if self._truthy(cond) else b
        return cond

    def _logic_or(self) -> Any:
        left = self._logic_and()
        while self._peek() == ("logic", "||"):
            self._eat()
            right = self._logic_and()
            left = self._truthy(left) or self._truthy(right)
        return left

    def _logic_and(self) -> Any:
        left = self._compare()
        while self._peek() == ("logic", "&&"):
            self._eat()
            right = self._compare()
            left = self._truthy(left) and self._truthy(right)
        return left

    def _compare(self) -> Any:
        left = self._add()
        tok = self._peek()
        if tok and tok[0] == "cmp":
            op = self._eat()[1]
            right = self._add()
            if op == "==":
                return left == right
            if op == "!=":
                return left != right
            lf, rf = Decimal(str(left)), Decimal(str(right))
            if op == "<":
                return lf < rf
            if op == "<=":
                return lf <= rf
            if op == ">":
                return lf > rf
            if op == ">=":
                return lf >= rf
        return left

    def _add(self) -> Any:
        left = self._mul()
        while self._peek() and self._peek()[0] == "op" and self._peek()[1] in "+-":
            op = self._eat()[1]
            right = self._mul()
            lf, rf = Decimal(str(left)), Decimal(str(right))
            left = lf + rf if op == "+" else lf - rf
        return left

    def _mul(self) -> Any:
        left = self._unary()
        while self._peek() and self._peek()[0] == "op" and self._peek()[1] in "*/":
            op = self._eat()[1]
            right = self._unary()
            lf, rf = Decimal(str(left)), Decimal(str(right))
            if op == "*":
                left = lf * rf
            else:
                if rf == 0:
                    raise _EvalError("除零")
                left = lf / rf
        return left

    def _unary(self) -> Any:
        if self._peek() == ("op", "-"):
            self._eat()
            return -Decimal(str(self._unary()))
        if self._peek() == ("op", "+"):
            self._eat()
            return Decimal(str(self._unary()))
        return self._primary()

    def _primary(self) -> Any:
        tok = self._peek()
        if tok is None:
            raise _EvalError("缺少操作数")
        if tok[0] == "num":
            self._eat()
            return tok[1]
        if tok[0] == "str":
            self._eat()
            return tok[1]
        if tok == ("kw", "true"):
            self._eat()
            return True
        if tok == ("kw", "false"):
            self._eat()
            return False
        if tok[0] == "kw" and tok[1] in {
            "tier",
            "fixed",
            "u",
            "max",
            "min",
            "abs",
            "ceil",
            "floor",
            "has",
            "param",
            "header",
            "hour",
            "minute",
            "weekday",
            "month",
            "day",
        }:
            return self._call(tok[1])
        if tok[0] == "id":
            name = self._eat()[1]
            if name in self.env:
                return self.env[name]
            low = name.lower()
            if low in self.env:
                return self.env[low]
            if low in _TOKEN_VARS:
                return Decimal(0)
            raise _EvalError(f"未知标识：{name}")
        if tok == ("(", "("):
            self._eat()
            value = self._ternary()
            self._eat(")", ")")
            return value
        raise _EvalError(f"意外 token：{tok}")

    def _call(self, name: str) -> Any:
        self._eat("kw", name)
        self._eat("(", "(")
        if name == "tier":
            # tier("标签", 成本) 只记录档位，取值即成本。
            self._eat("str")
            self._eat(",", ",")
            value = self._ternary()
            self._eat(")", ")")
            return value
        if name == "fixed":
            value = self._ternary()
            self._eat(")", ")")
            # 对齐 new-api：fixed(amount) 内部返回 amount * 1_000_000。
            return Decimal(str(value)) * _ONE_MILLION
        if name == "u":
            key_tok = self._eat("str")
            self._eat(")", ")")
            key = str(key_tok[1])
            if key in self.env:
                return Decimal(str(self.env[key]))
            return Decimal(0)
        if name in {"max", "min"}:
            args = [Decimal(str(self._ternary()))]
            while self._peek() == (",", ","):
                self._eat()
                args.append(Decimal(str(self._ternary())))
            self._eat(")", ")")
            return max(args) if name == "max" else min(args)
        if name in {"abs", "ceil", "floor"}:
            value = Decimal(str(self._ternary()))
            self._eat(")", ")")
            if name == "abs":
                return abs(value)
            if name == "ceil":
                return Decimal(math.ceil(value))
            return Decimal(math.floor(value))
        if name == "has":
            a = self._ternary()
            self._eat(",", ",")
            b = self._ternary()
            self._eat(")", ")")
            return str(b) in str(a)
        if name in {"param", "header"}:
            key = self._eat("str")[1]
            self._eat(")", ")")
            return self.env.get(f"{name}:{key}", "" if name == "header" else 0)
        if name in {"hour", "minute", "weekday", "month", "day"}:
            # 时区参数可选；缺省用环境值，未提供时为 0。
            if self._peek() and self._peek()[0] == "str":
                self._eat("str")
            self._eat(")", ")")
            return Decimal(str(self.env.get(name, 0)))
        raise _EvalError(f"未知函数：{name}")

    @staticmethod
    def _truthy(value: Any) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, Decimal):
            return value != 0
        if isinstance(value, str):
            return bool(value)
        return bool(value)


def _evaluate(expr: str, env: dict[str, Any]) -> Decimal | None:
    """对已去掉版本/倍率段的表达式求值；失败返回 None。"""
    try:
        tokens = _tokenize_expr(expr)
        return _Parser(tokens, dict(env)).parse()
    except (_EvalError, InvalidOperation, ValueError, ArithmeticError) as exc:
        logger.debug("billing_expr 求值失败：%s | expr=%r", exc, expr)
        return None


# ---------- 求值环境与成本换算 ----------


def _as_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError, OverflowError):
        return 0


def _as_decimal(value: Any) -> Decimal | None:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not result.is_finite():
        return None
    return result


def _as_cost(value: Decimal) -> float | None:
    """Decimal → 非负有限 float；负数或非有限返回 None。"""
    if not value.is_finite() or value < 0:
        return None
    try:
        cost = float(value)
    except (OverflowError, ValueError):
        return None
    if not math.isfinite(cost) or cost < 0:
        return None
    return cost


def _build_env(
    *,
    prompt_tokens: int,
    completion_tokens: int,
    cache_tokens: int,
    image_count: int,
    usage_facts: dict[str, float] | None,
    uses_cache: bool,
) -> dict[str, Any]:
    prompt = max(_as_int(prompt_tokens), 0)
    cache = max(_as_int(cache_tokens), 0)
    completion = max(_as_int(completion_tokens), 0)
    count = max(1, _as_int(image_count))

    env: dict[str, Any] = {name: Decimal(0) for name in _TOKEN_VARS}
    # 对齐 new-api：只有表达式显式引用 cr 时才把 cache 从 prompt 中拆出；
    # 否则 p 保持完整 prompt，cache 不参与输入成本。
    if uses_cache:
        env["p"] = Decimal(max(prompt - cache, 0))
        env["cr"] = Decimal(cache)
    else:
        env["p"] = Decimal(prompt)
        env["cr"] = Decimal(0)
    env["c"] = Decimal(completion)
    env["len"] = Decimal(prompt)
    env["image_count"] = Decimal(count)

    for key, raw in (usage_facts or {}).items():
        if isinstance(raw, bool):
            env[str(key)] = Decimal(1 if raw else 0)
            continue
        value = _as_decimal(raw)
        if value is not None:
            env[str(key)] = value
    return env


def _cost_from_expr(
    expr: str,
    *,
    prompt_tokens: int,
    completion_tokens: int,
    cache_tokens: int,
    image_count: int,
    usage_facts: dict[str, float] | None,
) -> float | None:
    text = _strip_version_and_rules(expr)
    if not text:
        return None
    env = _build_env(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cache_tokens=cache_tokens,
        image_count=image_count,
        usage_facts=usage_facts,
        uses_cache=bool(_CR_RE.search(text)),
    )
    value = _evaluate(text, env)
    if value is None:
        return None
    if _TASK_USAGE_RE.search(text):
        # 任务用量表达式直接返回本次美元成本。
        cost = value
    else:
        # token 单价是「美元/百万 token」，fixed 已放大 1e6，因此统一除以 1e6。
        cost = value / _ONE_MILLION
    return _as_cost(cost)


def _cost_from_legacy(
    item: dict,
    *,
    prompt_tokens: int,
    completion_tokens: int,
    cache_tokens: int,
    image_count: int,
    quota_per_unit: float | None,
) -> float | None:
    price = _as_decimal(item.get("model_price"))
    if price is not None and price > 0:
        # 按次牌价：单次 evaluate 即一次请求，不随 image_count 放大。
        return _as_cost(price)

    ratio = _as_decimal(item.get("model_ratio"))
    if ratio is None or ratio <= 0:
        return None

    per_unit = _as_decimal(quota_per_unit)
    if per_unit is None or per_unit <= 0:
        return None

    completion_ratio = _as_decimal(item.get("completion_ratio"))
    if completion_ratio is None or completion_ratio < 0:
        completion_ratio = Decimal(1)

    input_per_m = ratio * _ONE_MILLION / per_unit
    output_per_m = input_per_m * completion_ratio

    # 旧字段没有 cache 概念，输入按完整 prompt 计，不扣 cache。
    prompt = max(_as_int(prompt_tokens), 0)
    completion = max(_as_int(completion_tokens), 0)
    cost = (
        Decimal(prompt) / _ONE_MILLION * input_per_m
        + Decimal(completion) / _ONE_MILLION * output_per_m
    )
    return _as_cost(cost)


def evaluate_cost_yuan(
    item: dict,
    *,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    cache_tokens: int = 0,
    image_count: int = 1,
    usage_facts: dict[str, float] | None = None,
    quota_per_unit: float | None = None,
) -> float | None:
    """按牌价计算单次上游成本（元）。

    有 ``billing_expr`` 时优先用表达式；否则回退旧字段
    （``model_price`` 按次，或 ``model_ratio + quota_per_unit`` 按 token）。
    求值失败、非有限或负数返回 ``None``；合法 0 返回 ``0.0``。
    本函数不抛异常给调用方。
    """
    if not isinstance(item, dict):
        return None
    try:
        expr = item.get("billing_expr")
        if isinstance(expr, str) and expr.strip():
            return _cost_from_expr(
                expr,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cache_tokens=cache_tokens,
                image_count=image_count,
                usage_facts=usage_facts,
            )
        return _cost_from_legacy(
            item,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cache_tokens=cache_tokens,
            image_count=image_count,
            quota_per_unit=quota_per_unit,
        )
    except Exception as exc:  # noqa: BLE001 - 成本计算绝不能影响主流程
        logger.warning("牌价成本计算异常：%s", exc)
        return None
