#!/usr/bin/env python3
"""Claude 사용량 수집기 — Plasma 위젯이 주기적으로 실행해 JSON을 stdout으로 출력한다.

1) 로컬: ~/.claude/projects/**/*.jsonl 의 토큰 사용량 집계 (항상)
2) 원격(선택): 구독 한도 사용률(5시간/7일). --api 플래그가 있을 때만 호출.
"""
import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

CLAUDE_DIR = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "claude-usage-widget.json"
API_URL = "https://api.anthropic.com/api/oauth/usage"
API_MIN_INTERVAL = 55  # 초. 너무 자주 호출하지 않도록 캐시


def parse_ts(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


def local_usage():
    now = datetime.now(timezone.utc)
    week_ago = now - timedelta(days=7)
    today_start = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)

    seen = set()
    entries = []  # (ts, model, in, out, cache_w, cache_r)
    for f in (CLAUDE_DIR / "projects").glob("**/*.jsonl"):
        try:
            if f.stat().st_mtime < week_ago.timestamp():
                continue
            with f.open(encoding="utf-8", errors="ignore") as fh:
                for line in fh:
                    if '"usage"' not in line:
                        continue
                    try:
                        d = json.loads(line)
                    except Exception:
                        continue
                    msg = d.get("message") or {}
                    u = msg.get("usage")
                    ts = parse_ts(d.get("timestamp", ""))
                    if not u or not ts or ts < week_ago:
                        continue
                    key = (msg.get("id"), d.get("requestId"))
                    if key[0] and key in seen:
                        continue
                    seen.add(key)
                    entries.append((
                        ts, msg.get("model") or "unknown",
                        u.get("input_tokens", 0) or 0,
                        u.get("output_tokens", 0) or 0,
                        u.get("cache_creation_input_tokens", 0) or 0,
                        u.get("cache_read_input_tokens", 0) or 0,
                    ))
        except OSError:
            continue

    entries.sort(key=lambda e: e[0])

    # ccusage 방식의 5시간 블록: 블록 시작 = 첫 메시지 시각(정시 내림), 5시간 지속
    block_start = None
    for e in entries:
        if block_start is None or e[0] >= block_start + timedelta(hours=5):
            block_start = e[0].replace(minute=0, second=0, microsecond=0)
    active_block = block_start is not None and now < block_start + timedelta(hours=5)

    def summarize(items):
        s = {"input": 0, "output": 0, "cache_write": 0, "cache_read": 0, "messages": 0}
        for _, _, i, o, cw, cr in items:
            s["input"] += i
            s["output"] += o
            s["cache_write"] += cw
            s["cache_read"] += cr
            s["messages"] += 1
        s["total"] = s["input"] + s["output"] + s["cache_write"] + s["cache_read"]
        return s

    models = {}
    for e in entries:
        models[e[1]] = models.get(e[1], 0) + e[3]  # 모델별 출력 토큰

    block_items = [e for e in entries if active_block and e[0] >= block_start]
    return {
        "block": dict(summarize(block_items),
                      active=active_block,
                      start=block_start.isoformat() if active_block else None,
                      end=(block_start + timedelta(hours=5)).isoformat() if active_block else None),
        "today": summarize([e for e in entries if e[0] >= today_start]),
        "week": summarize(entries),
        "models_output_7d": dict(sorted(models.items(), key=lambda kv: -kv[1])),
    }


def api_usage():
    # 캐시가 신선하면 재사용
    try:
        c = json.loads(CACHE.read_text())
        if time.time() - c.get("fetched", 0) < API_MIN_INTERVAL:
            return c["data"]
    except Exception:
        pass

    try:
        cred = json.loads((CLAUDE_DIR / ".credentials.json").read_text())["claudeAiOauth"]
    except Exception as e:
        return {"error": f"자격 증명을 읽을 수 없음: {e}"}
    if cred.get("expiresAt", 0) / 1000 < time.time():
        return {"error": "토큰 만료 — claude를 한 번 실행하면 갱신됩니다"}

    req = urllib.request.Request(API_URL, headers={
        "Authorization": f"Bearer {cred['accessToken']}",
        "anthropic-beta": "oauth-2025-04-20",
        "User-Agent": "claude-usage-widget/1.0",
    })
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = json.loads(r.read())
    except Exception as e:
        return {"error": f"API 오류: {e}"}

    limits = {}
    for k, v in raw.items():
        if isinstance(v, dict) and "utilization" in v and v["utilization"] is not None:
            limits[k] = {"utilization": float(v["utilization"]), "resets_at": v.get("resets_at")}
    data = {"limits": limits, "plan": cred.get("subscriptionType")}
    try:
        CACHE.write_text(json.dumps({"fetched": time.time(), "data": data}))
    except OSError:
        pass
    return data


def main():
    out = {"updated": datetime.now().astimezone().isoformat(), "local": local_usage()}
    if "--api" in sys.argv:
        out["api"] = api_usage()
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
