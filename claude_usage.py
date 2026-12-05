#!/usr/bin/env python3
"""Claude 사용량 수집기 — Plasma 위젯이 주기적으로 실행해 JSON을 stdout으로 출력한다.

1) 로컬: ~/.claude/projects/**/*.jsonl 의 토큰 사용량 집계 (항상)
2) 원격(선택): 구독 한도 사용률(5시간/7일). --api 플래그가 있을 때만 호출.
"""
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

CLAUDE_DIR = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "claude-usage-widget.json"
API_URL = "https://api.anthropic.com/api/oauth/usage"
API_MIN_INTERVAL = 900  # 초. 사용량 API는 rate limit이 빡빡하므로 평소엔 15분 캐시
API_ACTIVE_INTERVAL = 300  # 초. 마지막 조회 이후 로컬 Claude Code 사용이 있으면 5분
BACKOFF_MIN, BACKOFF_MAX = 120, 1800  # 429 등 실패 시 지수 백오프 범위(초)
BACKOFF_SLACK = 5  # 백오프 종료 몇 초 전이면 만료로 간주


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
        "last_activity": entries[-1][0].timestamp() if entries else None,
    }


def _read_cache():
    try:
        return json.loads(CACHE.read_text())
    except Exception:
        return {}


def _write_cache(c):
    try:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(c))
    except OSError:
        pass


def _fail(cache, msg, retry_after=None, headers=None):
    """실패를 기록하고 백오프를 건 뒤, 마지막 정상 데이터(있으면)에 경고를 붙여 반환.

    서버의 Retry-After가 짧아도 연속 실패 시엔 지수 백오프를 유지한다(둘 중 긴 쪽).
    """
    fails = cache.get("fails", 0) + 1
    wait = min(BACKOFF_MAX, max(BACKOFF_MIN * 2 ** (fails - 1), retry_after or 0))
    cache.update(fails=fails, backoff_until=time.time() + wait, last_error=msg)
    if headers is not None:
        cache["last_error_headers"] = headers  # 진단용
    _write_cache(cache)
    return _with_warning(cache, msg)


def _with_warning(cache, msg):
    wait = max(0, math.ceil(cache.get("backoff_until", 0) - time.time()))
    note = f"{msg} — {wait // 60}분 {wait % 60}초 후 재시도" if wait else f"{msg} — 곧 재시도"
    if cache.get("data"):
        return dict(cache["data"], fetched=cache.get("fetched"), warning=note)
    return {"error": note}


def api_usage(force=False, last_activity=None):
    """구독 한도 조회.

    force: 캐시를 무시하고 즉시 조회(수동 새로고침). 429 백오프 중에는 force여도 기다린다.
    last_activity: 로컬 Claude Code 마지막 사용 시각(epoch). 마지막 조회 이후 사용이 있으면
                   더 짧은 주기(API_ACTIVE_INTERVAL)로 조회한다.
    """
    cache = _read_cache()
    now = time.time()
    fetched = cache.get("fetched", 0)
    active = last_activity is not None and last_activity > fetched
    interval = API_ACTIVE_INTERVAL if active else API_MIN_INTERVAL
    # 신선한 캐시 재사용
    if not force and cache.get("data") and now - fetched < interval:
        return dict(cache["data"], fetched=fetched)
    # 백오프 중이면 호출하지 않음 (위젯 새로고침 주기와 겹쳐 1분 밀리지 않도록 5초 여유)
    if now < cache.get("backoff_until", 0) - BACKOFF_SLACK:
        return _with_warning(cache, cache.get("last_error", "API 오류"))

    try:
        cred = json.loads((CLAUDE_DIR / ".credentials.json").read_text())["claudeAiOauth"]
    except Exception as e:
        return {"error": f"자격 증명을 읽을 수 없음: {e}"}
    if cred.get("expiresAt", 0) / 1000 < now:
        return {"error": "토큰 만료 — claude를 한 번 실행하면 갱신됩니다"}

    req = urllib.request.Request(API_URL, headers={
        "Authorization": f"Bearer {cred['accessToken']}",
        "anthropic-beta": "oauth-2025-04-20",
        "User-Agent": "claude-usage-widget/1.0",
    })
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = json.loads(r.read())
    except urllib.error.HTTPError as e:
        retry_after = None
        try:
            retry_after = int(e.headers.get("Retry-After", ""))
        except (TypeError, ValueError):
            pass
        hdrs = {k: v for k, v in (e.headers or {}).items()
                if k.lower() == "retry-after" or "ratelimit" in k.lower()}
        msg = "API 호출 한도 초과(429)" if e.code == 429 else f"API 오류: HTTP {e.code}"
        return _fail(cache, msg, retry_after, hdrs)
    except Exception as e:
        return _fail(cache, f"API 오류: {e}")

    limits = {}
    for k, v in raw.items():
        if isinstance(v, dict) and "utilization" in v and v["utilization"] is not None:
            limits[k] = {"utilization": float(v["utilization"]), "resets_at": v.get("resets_at")}
    data = {"limits": limits, "plan": cred.get("subscriptionType")}
    _write_cache({"fetched": now, "data": data})
    return dict(data, fetched=now)


def main():
    loc = local_usage()
    out = {"updated": datetime.now().astimezone().isoformat(), "local": loc}
    if "--api" in sys.argv:
        out["api"] = api_usage(force="--force" in sys.argv, last_activity=loc["last_activity"])
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
