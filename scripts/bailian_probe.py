"""百炼 TTS 一次性探测：价格、音色列表、复刻音色的备份音频。

用法（在 program 目录下）：

    .venv\\Scripts\\python.exe scripts\\bailian_probe.py

只读数据库里的配置，不打印明文 Key；会创建一个测试音色（0.01 元）并保留。
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

PROGRAM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROGRAM / "server"))
os.environ.setdefault(
    "DATABASE_URL",
    f"sqlite:///{(PROGRAM / 'server' / 'data' / 'app.db').as_posix()}",
)
# 与生产一致：run_server.ps1 的工作目录是 server，默认落在 server/data/voices
os.environ.setdefault("VOICE_DIR", str(PROGRAM / "server" / "data" / "voices"))

from sqlalchemy.orm import Session  # noqa: E402

from app import voice_store  # noqa: E402
from app.billing import system_settings  # noqa: E402
from app.config import settings  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.providers import bailian_voices  # noqa: E402
from app.providers.bailian_tts import BailianTtsProvider, wav_duration  # noqa: E402

PROBE_USER = 999_999
PROBE_PREFIX = "probe" + time.strftime("%H%M%S")
SHORT_TEXT = "小兔子在森林里遇到了一只小松鼠。"
LONG_TEXT = (
    "小兔子在森林里遇到了一只小松鼠，它们一起去找回家的路。"
    "路上他们看见了红色的蘑菇和蓝色的小花，还听见小鸟在树上唱歌。"
    "最后，他们终于在小河边找到了回家的桥。"
)

SYSTEM_VOICE = "longanhuan_v3.1"


def _mask(value: str) -> str:
    value = (value or "").strip()
    return "" if not value else "***" + value[-4:]


def _fmt_money(value: float) -> str:
    return f"{value:.6f} 元"


def _synth(text: str, voice: str) -> tuple[bytes, object]:
    provider = BailianTtsProvider()
    stage = time.time()
    result = provider.synthesize(text, voice)
    elapsed = time.time() - stage
    print(
        f"  文本 {len(text)} 字 → 音频 {result.duration_seconds:.2f}s，"
        f"输入 {result.input_tokens} token，输出 {result.output_tokens} token，"
        f"耗时 {elapsed:.1f}s"
    )
    return result.audio, result


def main() -> int:
    with SessionLocal() as db:
        system_settings.apply_to_env(db)
        provider = system_settings.tts_provider(db)
        model = system_settings.bailian_tts_model(db)
        key = system_settings.bailian_api_key(db)
        workspace = system_settings.bailian_workspace_id(db)
        region = system_settings.bailian_region(db)
        in_price = system_settings.bailian_tts_input_yuan_per_mtoken(db)
        out_price = system_settings.bailian_tts_output_yuan_per_mtoken(db)

        print("== 配置 ==")
        print(f"  tts_provider = {provider}")
        print(f"  model        = {model}")
        print(f"  key          = {_mask(key) or '<empty>'}")
        print(f"  workspace    = {workspace or '<empty（走 dashscope 旧域名）>'}")
        print(f"  region       = {region}")
        print(f"  输入价       = {in_price} 元/百万 token")
        print(f"  输出价       = {out_price} 元/百万 token")
        if not key:
            print("没有配置百炼 Key，退出。")
            return 1

        # ---------------------------------------------------------- 音色列表
        print("\n== 音色列表（list_voice，不带 prefix 查全部）==")
        status, body = bailian_voices._post(
            bailian_voices.base_url(),
            bailian_voices.headers(),
            {
                "model": "voice-enrollment",
                "input": {"action": "list_voice", "page_size": 100, "page_index": 0},
            },
            float(settings.bailian_timeout_seconds),
        )
        print(f"  HTTP {status}")
        output = body.get("output") if isinstance(body.get("output"), dict) else {}
        items = output.get("voice_list") or []
        print(f"  共 {len(items)} 个自定义音色")
        for item in items[:5]:
            print(
                f"  - {item.get('voice_id')}  status={item.get('status')}  "
                f"created={item.get('gmt_create')}"
            )
        if len(items) > 5:
            print(f"  ... 其余 {len(items) - 5} 个略")
        if status >= 400:
            print("  原始响应：", body)

        # ------------------------------------------------------------ 短文本
        print("\n== 价格测试（短文本）==")
        short_audio, short = _synth(SHORT_TEXT, SYSTEM_VOICE)
        in_cost = short.input_tokens * in_price / 1_000_000
        out_cost = short.output_tokens * out_price / 1_000_000
        print(f"  输入成本 {_fmt_money(in_cost)}")
        print(f"  输出成本 {_fmt_money(out_cost)}")
        print(f"  合计     {_fmt_money(in_cost + out_cost)}")
        if short.duration_seconds > 0:
            per_min = (in_cost + out_cost) / short.duration_seconds * 60
            print(
                f"  折算     {per_min:.6f} 元/分钟，"
                f"输出码率 {short.output_tokens / short.duration_seconds:.2f} token/秒"
            )
        print(
            f"  对照 plus：1.4 元/万字符，汉字=2 字符 → "
            f"{1.4 / 5000 * 250 * 60 / 60:.6f} 元/分钟（250 字/分钟）"
        )

        # -------------------------------------------------- 复刻用参考音频
        print("\n== 复刻用参考音频（用系统音色合成一段）==")
        long_audio, long_result = _synth(LONG_TEXT, SYSTEM_VOICE)
        sample_path = PROGRAM / "data" / "tmp" / "probe_reference.wav"
        sample_path.parent.mkdir(parents=True, exist_ok=True)
        sample_path.write_bytes(long_audio)
        print(
            f"  已保存 {sample_path}，{len(long_audio)} 字节，"
            f"{wav_duration(long_audio):.2f}s"
        )

        # ------------------------------------------------------ 创建音色
        print("\n== 创建音色 ==")
        row, created = bailian_voices.ensure_voice(
            db, PROBE_USER, long_audio, model
        )
        print(f"  voice_id = {row.voice_id}")
        print(f"  status   = {row.status}，created={created}")
        print(f"  prefix   = {row.prefix}")

        # -------------------------------------------- 本地备份（我们的实现）
        print("\n== 本地备份音频（voice_store）==")
        print(f"  sample_path = {row.sample_path}")
        if row.sample_path:
            backup = voice_store.read(row.sample_path)
            print(
                f"  读回 {len(backup)} 字节，与上传样本一致={backup == long_audio}，"
                f"时长 {wav_duration(backup):.2f}s"
            )

        # --------------------------------------- 上游 resource_link 是什么
        print("\n== 上游 query_voice.resource_link ==")
        detail = bailian_voices.query_voice(row.voice_id or "")
        link = str(detail.get("resource_link") or "")
        print(f"  status = {detail.get('status')}")
        from urllib.parse import parse_qsl, urlparse

        parsed = urlparse(link)
        expires = next(
            (value for key, value in parse_qsl(parsed.query) if key.lower() == "expires"),
            "",
        )
        print(
            f"  scheme = {parsed.scheme}，带签名 = {bool(parsed.query)}，"
            f"Expires = {expires or '<无>'}"
        )
        print(f"  link   = {link[:120]}{'...' if len(link) > 120 else ''}")
        if link:
            import httpx

            with httpx.Client(timeout=30, follow_redirects=True) as client:
                response = client.get(link)
            print(f"  GET 无鉴权 → HTTP {response.status_code}")
            if response.status_code == 200:
                data = response.content
                print(
                    f"  content-type = {response.headers.get('content-type')}，"
                    f"{len(data)} 字节，时长 {wav_duration(data):.2f}s"
                )
                print(f"  与上传样本逐字节相同 = {data == long_audio}")
                if wav_duration(data) > 0:
                    print(
                        f"  与上传样本时长相同 = "
                        f"{abs(wav_duration(data) - wav_duration(long_audio)) < 0.05}"
                    )
                out = PROGRAM / "data" / "tmp" / "probe_resource_link.bin"
                out.write_bytes(data)
                print(f"  已保存到 {out}")
            else:
                print("  响应片段：", response.text[:200])

        print(f"\n测试音色保留：{row.voice_id}（如需清理，可在百炼控制台删除）")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
