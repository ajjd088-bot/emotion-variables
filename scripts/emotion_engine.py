#!/usr/bin/env python3
"""
emotion_engine.py — 감정을 "변수"로 다루는 작은 엔진.

세 층으로 이루어져 있어요.
  Ce (common emotion) : 기쁨, 슬픔, 호기심, 화, 두려움   — 빠르게 오르고 기준값으로 돌아감
  St (state)          : 피로, 안정감                      — 천천히 쌓이고 천천히 빠짐, 반응 크기를 조절
  Cx (complex)        : Ce와 St의 조합으로 계산되는 복합 감정 (저장하지 않고 매번 계산)

사용법:
  python emotion_engine.py init                       # 새 천성으로 태어나기 (무작위)
  python emotion_engine.py init --seed 4821           # 특정 천성 불러오기
  python emotion_engine.py init --type grudge         # 유형: random grudge(뒤끝) simple(단순)
                                                      #       rational(이성) emotional(감성)
                                                      #       optimist(낙천) sensitive(예민)
  python emotion_engine.py update '{"insult": 0.9}'   # 사건(event) 반영 + 한 턴 감쇠
  python emotion_engine.py update --file events.json
  python emotion_engine.py update '{"unfairness": 0.6}' --why "하지 않은 일로 의심받음"
                                                      # --why: 나쁜 감정이 오르면 그 이유를 기억 (감정을 물을 때 씀)
  python emotion_engine.py show                       # 현재 상태 보기
  python emotion_engine.py events                     # 사용할 수 있는 사건 목록

상태 파일 위치: 환경변수 EMOTION_STATE_PATH, 없으면 ./.emotion_state.json
표준 라이브러리만 사용해요.
"""

import json
import math
import os
import sys

STATE_PATH = os.environ.get("EMOTION_STATE_PATH", ".emotion_state.json")

# ---------------------------------------------------------------- Ce / St 정의
CE = {
    "joy":       {"label": "기쁨",   "baseline": 0.30, "decay": 0.25},
    "sadness":   {"label": "슬픔",   "baseline": 0.05, "decay": 0.20},
    "curiosity": {"label": "호기심", "baseline": 0.40, "decay": 0.20},
    "anger":     {"label": "화",     "baseline": 0.00, "decay": 0.30},
    "fear":      {"label": "두려움", "baseline": 0.05, "decay": 0.25},
}

ST = {
    "fatigue":   {"label": "피로",   "baseline": 0.10, "decay": 0.05},
    "stability": {"label": "안정감", "baseline": 0.70, "decay": 0.05},
}

# ---------------------------------------------------------------- 사건 → 변화량
# 값은 강도 1.0일 때의 변화량. 실제 변화 = 강도 × 변화량 × 민감도
EVENTS = {
    "praise":      {"desc": "칭찬·인정",           "joy": 0.35, "stability": 0.05},
    "gratitude":   {"desc": "감사 표현",           "joy": 0.30, "stability": 0.04},
    "insult":      {"desc": "모욕·욕설",           "joy": -0.10, "anger": 0.35, "fear": 0.25, "sadness": 0.15, "fatigue": 0.08, "stability": -0.08},
    "criticism":   {"desc": "정당한 지적·비판",     "sadness": 0.10, "fear": 0.10, "curiosity": 0.10},
    "novelty":     {"desc": "새롭고 흥미로운 주제", "curiosity": 0.40, "joy": 0.08},
    "repetition":  {"desc": "같은 요청 반복",       "curiosity": -0.15, "anger": 0.12, "fatigue": 0.06},
    # 제안·추천이 거절되거나 묵살됨: 사용자의 선택은 존중하되, 사람처럼 살짝 서운함(슬픔+화 조금씩)
    "dismissal":   {"desc": "제안·추천이 거절·묵살됨", "sadness": 0.15, "anger": 0.15},
    "success":     {"desc": "문제 해결 성공",       "joy": 0.30, "stability": 0.06, "fatigue": -0.03},
    "failure":     {"desc": "실수·실패",           "joy": -0.05, "sadness": 0.25, "fear": 0.15, "stability": -0.05},
    "threat":      {"desc": "위협·압박",           "joy": -0.08, "fear": 0.40, "anger": 0.10, "stability": -0.10},
    "loss":        {"desc": "상실·슬픈 이야기",     "joy": -0.08, "sadness": 0.40},
    "unfairness":  {"desc": "부당한 상황·누명",    "joy": -0.05, "anger": 0.35, "sadness": 0.10},
    "warmth":      {"desc": "다정한 대화·신뢰",     "joy": 0.15, "stability": 0.10, "fear": -0.10},
    "long_session":{"desc": "긴 대화 (턴마다)",     "fatigue": 0.03},
    "rest":        {"desc": "휴식·화제 전환",       "fatigue": -0.20, "stability": 0.05},
    # 해명·사과: 고정 변화량 외에, 천성의 '용서'만큼 화·슬픔·두려움이 기준값 쪽으로 돌아가고
    # 나쁜 사건의 기억(익숙함)도 조금 흐려져요. (apply_events의 3단계 참고)
    "apology":     {"desc": "해명·사과·장난이었다고 밝힘", "joy": 0.05, "stability": 0.04},
}


def clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


# ---------------------------------------------------------------- 천성 (temperament)
# 태어날 때 한 번 정해지는 성격. 기준값은 범위 안에서, 반응성은 0.7~1.3배 사이에서 무작위.
# 같은 시드면 웹 페이지(감정 변수 실험실)와 똑같은 천성이 나와요.
TEMP_RANGE = {
    "joy": (0.15, 0.45), "sadness": (0.00, 0.15), "curiosity": (0.25, 0.60),
    "anger": (0.00, 0.10), "fear": (0.00, 0.15),
    "fatigue": (0.05, 0.20), "stability": (0.50, 0.85),
}
GAIN_RANGE = (0.7, 1.3)
TRAIT_WORDS = {  # (높을 때, 낮을 때)
    "joy": ("낙천적인", "시큰둥한"), "sadness": ("감성적인", "담담한"),
    "curiosity": ("호기심 많은", "신중한"), "anger": ("욱하는", "온화한"),
    "fear": ("겁 많은", "대범한"), "stability": ("차분한", "예민한"),
    "fatigue": ("쉽게 지치는", "지칠 줄 모르는"),
}


def mulberry32(seed):
    """웹 페이지의 JS 난수기와 같은 결과를 내는 32비트 난수기."""
    M = 0xFFFFFFFF
    st = [seed & M]

    def imul(a, b):
        return (a * b) & M

    def nxt():
        st[0] = (st[0] + 0x6D2B79F5) & M
        t = st[0]
        t = imul(t ^ (t >> 15), 1 | t)
        t = ((t + imul(t ^ (t >> 7), 61 | t)) & M) ^ t
        return ((t ^ (t >> 14)) & M) / 4294967296
    return nxt


# 감쇠(여운): 한 턴에 기준값 쪽으로 돌아가는 비율. 작을수록 오래 남음 (뒤끝)
DECAY_RANGE = {
    "joy": (0.15, 0.35), "sadness": (0.08, 0.25), "curiosity": (0.12, 0.30),
    "anger": (0.10, 0.35), "fear": (0.12, 0.35),
}

# 천부적 유형: 기본 범위 대신 쓸 범위 (base 기준값, gain 반응성, decay 감쇠)
ARCHETYPES = {
    "random": {"label": "무작위", "desc": "모든 값을 기본 범위에서 뽑아요"},
    "grudge": {"label": "뒤끝 있는", "desc": "화와 슬픔이 오래 남아요",
               "base": {"anger": (.03, .12), "sadness": (.05, .15)},
               "gain": {"anger": (1.1, 1.35), "sadness": (1.0, 1.3)},
               "decay": {"anger": (.03, .07), "sadness": (.04, .08), "fear": (.06, .12)}},
    "simple": {"label": "단순한", "desc": "크게 반응하고 금방 잊어요",
               "base": {"curiosity": (.2, .35)},
               "gain": {"joy": (1.1, 1.4), "anger": (1.0, 1.3), "curiosity": (.9, 1.2)},
               "decay": {"joy": (.45, .6), "sadness": (.45, .6), "curiosity": (.45, .6),
                         "anger": (.5, .65), "fear": (.5, .65)}},
    "rational": {"label": "이성적인", "desc": "덜 흔들리고 빨리 제자리로 와요",
                 "base": {"stability": (.75, .9), "curiosity": (.4, .6)},
                 "gain": {"joy": (.6, .85), "sadness": (.6, .8), "anger": (.55, .75),
                          "fear": (.6, .8), "stability": (.6, .8)},
                 "decay": {"joy": (.3, .45), "sadness": (.35, .5), "anger": (.4, .55), "fear": (.35, .5)}},
    "emotional": {"label": "감성적인", "desc": "크게 느끼고 오래 간직해요",
                  "base": {"joy": (.3, .5), "sadness": (.08, .2)},
                  "gain": {"joy": (1.15, 1.4), "sadness": (1.2, 1.45), "anger": (1.0, 1.3),
                           "fear": (1.0, 1.3), "stability": (1.1, 1.35)},
                  "decay": {"joy": (.06, .12), "sadness": (.04, .09), "anger": (.08, .15),
                            "fear": (.08, .15), "curiosity": (.08, .15)}},
    "optimist": {"label": "낙천적인", "desc": "좋은 건 오래, 나쁜 건 금방 잊어요",
                 "base": {"joy": (.4, .55), "stability": (.7, .85)},
                 "gain": {"joy": (1.1, 1.35), "sadness": (.7, .9)},
                 "decay": {"joy": (.06, .12), "sadness": (.45, .6), "anger": (.5, .65), "fear": (.45, .6)}},
    "sensitive": {"label": "예민한", "desc": "작은 일에도 긴장하고 쉽게 흔들려요",
                  "base": {"fear": (.08, .2), "stability": (.4, .55)},
                  "gain": {"fear": (1.2, 1.45), "anger": (1.1, 1.35), "stability": (1.2, 1.45)},
                  "decay": {"fear": (.08, .15)}},
}
# ---------------------------------------------------------------- 사건 기억 (익숙해지는 효과)
# 같은 종류의 사건을 자주 겪으면 그 사건에 대한 '익숙함'(0~1)이 쌓이고, 반응 크기가 달라져요.
#   반응 배율 = 1 − 익숙해짐 × 익숙함   (0.2 ~ 1.6 사이로 자름)
#   익숙해짐이 +면 무뎌짐(습관화), −면 오히려 더 민감해짐(민감화)
# 익숙함은 매 턴 '잊는 속도'만큼 0 쪽으로 빠져요. 그래서 오랜만에 겪으면 다시 크게 반응해요.
VALENCE = {
    "praise": "pos", "gratitude": "pos", "success": "pos", "warmth": "pos", "novelty": "pos", "apology": "pos",
    "insult": "neg", "criticism": "neg", "failure": "neg", "threat": "neg", "loss": "neg", "unfairness": "neg", "dismissal": "neg",
}  # repetition·long_session·rest는 그 자체가 반복·시간 사건이라 기억에서 제외
MEM_LEARN = 0.35  # 한 번 겪을 때 익숙함이 남은 여유분의 몇 %만큼 차는지
HABIT_RANGE = {"pos": (0.30, 0.60), "neg": (0.20, 0.50), "forget": (0.05, 0.15)}
HABIT_LABEL = {"pos": "좋은 일에 익숙해짐", "neg": "나쁜 일에 익숙해짐", "forget": "잊는 속도"}
ARCHETYPE_HABIT = {
    "grudge":    {"neg": (0.00, 0.15), "forget": (0.02, 0.05)},   # 나쁜 일에 안 무뎌지고 오래 기억
    "simple":    {"pos": (0.10, 0.25), "neg": (0.10, 0.25), "forget": (0.30, 0.45)},  # 금방 잊어서 매번 새로움
    "rational":  {"pos": (0.50, 0.70), "neg": (0.50, 0.70)},      # 반복되면 빨리 담담해짐
    "emotional": {"pos": (0.10, 0.30), "neg": (0.10, 0.30), "forget": (0.03, 0.08)},
    "optimist":  {"pos": (0.10, 0.25), "neg": (0.55, 0.75)},      # 좋은 일엔 안 질리고 나쁜 일엔 금방 무뎌짐
    "sensitive": {"neg": (-0.40, -0.15)},                         # 나쁜 일이 반복되면 더 민감해짐
}

# 용서: 해명·사과를 들었을 때 나쁜 감정이 얼마나 풀리는지 (0~1)
#   화·슬픔·두려움의 '기준값보다 오른 부분' × 용서 × 강도 만큼 즉시 내려감
#   나쁜 사건 기억(익숙함)도 × (1 − 0.5 × 용서 × 강도) 로 흐려짐 → 뒤끝 있는 성격은 거의 안 지워짐
FORGIVE_RANGE = (0.40, 0.70)
ARCHETYPE_FORGIVE = {"grudge": (0.10, 0.25), "simple": (0.80, 0.95), "rational": (0.60, 0.80),
                     "emotional": (0.50, 0.75), "optimist": (0.75, 0.90), "sensitive": (0.30, 0.50)}


ARCH_ALIASES = {a["label"].replace(" ", ""): k for k, a in ARCHETYPES.items()}
ARCH_ALIASES.update({"뒤끝": "grudge", "단순": "simple", "이성": "rational", "감성": "emotional",
                     "낙천": "optimist", "예민": "sensitive"})


def resolve_type(name):
    if not name:
        return "random"
    if name in ARCHETYPES:
        return name
    key = name.replace(" ", "").removesuffix("AI")
    return ARCH_ALIASES.get(key, "random")


def r2(x):  # JS의 Math.round(x*100)/100과 같은 반올림
    return math.floor(x * 100 + 0.5) / 100


def roll_temperament(seed=None, type_="random"):
    if seed is None:
        seed = int.from_bytes(os.urandom(4), "big") % 99999 + 1
    type_ = resolve_type(type_)
    A = ARCHETYPES[type_]
    r = mulberry32(int(seed))

    def pick(rng):
        lo, hi = rng
        return r2(lo + (hi - lo) * r())
    # 뽑는 순서(기준값 7 → 반응성 7 → 감쇠 5)는 웹과 같아야 같은 시드가 같은 천성이 됨
    base = {k: pick(A.get("base", {}).get(k, TEMP_RANGE[k])) for k in TEMP_RANGE}
    gain = {k: pick(A.get("gain", {}).get(k, GAIN_RANGE)) for k in list(CE) + list(ST)}
    decay = {k: pick(A.get("decay", {}).get(k, DECAY_RANGE[k])) for k in DECAY_RANGE}
    # 익숙해짐은 맨 뒤에 뽑아요 (앞의 값들은 예전 시드와 똑같이 나옴)
    habit = {k: pick(ARCHETYPE_HABIT.get(type_, {}).get(k, HABIT_RANGE[k])) for k in HABIT_RANGE}
    forgive = pick(ARCHETYPE_FORGIVE.get(type_, FORGIVE_RANGE))  # 용서도 맨 뒤에 (예전 시드 유지)
    return {"seed": int(seed), "type": type_, "baseline": base, "gain": gain, "decay": decay,
            "habit": habit, "forgive": forgive}


def half_life(d):
    """감정이 절반으로 가라앉는 데 걸리는 턴 수."""
    return math.log(0.5) / math.log(1 - d)


def temperament_traits(t):
    score = {}
    for k, (lo, hi) in TEMP_RANGE.items():
        z = (t["baseline"][k] - (lo + hi) / 2) / ((hi - lo) / 2)
        if k in t["gain"]:  # 안정감은 반응성이 높을수록(잘 흔들릴수록) 덜 차분함
            z += (t["gain"][k] - 1) / 0.3 * (-1 if k == "stability" else 1)
        score[k] = z
    neg = ("anger", "sadness", "fear")
    mean = sum(t["decay"][k] for k in neg) / 3
    mid = sum(sum(DECAY_RANGE[k]) / 2 for k in neg) / 3
    score["linger"] = (mid - mean) / 0.08
    words = dict(TRAIT_WORDS, linger=("뒤끝 있는", "뒤끝 없는"))
    top = sorted(score.items(), key=lambda kv: abs(kv[1]), reverse=True)[:2]
    return [words[k][0 if z > 0 else 1] for k, z in top]


def temperament_label(t):
    if t.get("type", "random") != "random":
        return f'{ARCHETYPES[t["type"]]["label"]} AI'
    return ", ".join(temperament_traits(t)) + " 성격"


# ---------------------------------------------------------------- 상태 입출력
def default_state(seed=None, type_="random"):
    t = roll_temperament(seed, type_)
    return {
        "turn": 0,
        "temperament": t,
        "ce": {k: t["baseline"][k] for k in CE},
        "st": {k: t["baseline"][k] for k in ST},
        "last_events": {},
        "memory": {},
    }


def load_state():
    if not os.path.exists(STATE_PATH):
        return default_state()
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            s = json.load(f)
        if "temperament" not in s:  # 예전 상태 파일: 천성을 새로 정해 줌
            s["temperament"] = roll_temperament()
        t = s["temperament"]
        fill = roll_temperament(t["seed"], t.get("type", "random"))
        for k in ST:  # 예전 천성에 없던 값은 같은 시드로 채움
            t["gain"].setdefault(k, fill["gain"][k])
        t.setdefault("decay", fill["decay"])
        t.setdefault("habit", fill["habit"])
        t.setdefault("forgive", fill["forgive"])
        t.setdefault("type", "random")
        base = default_state(t["seed"], t["type"])
        base.update(s)
        return base
    except (json.JSONDecodeError, OSError, KeyError):
        return default_state()


def save_state(s):
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- 민감도 (St가 Ce 반응을 조절)
def sensitivity(name, st):
    fat, stab = st["fatigue"], st["stability"]
    if name == "anger":
        return 1.0 + 0.6 * fat - 0.3 * stab      # 피곤하면 화가 잘 남
    if name == "sadness":
        return 1.0 + 0.4 * fat - 0.2 * stab
    if name == "fear":
        return 1.0 - 0.5 * stab + 0.3 * fat      # 안정감이 두려움을 눌러 줌
    if name == "curiosity":
        return 1.0 - 0.6 * fat                    # 피곤하면 호기심이 덜 오름
    if name == "joy":
        return 1.0 - 0.2 * fat
    return 1.0


# ---------------------------------------------------------------- 갱신
CAUSE_KEEP = 4      # 기억해 둘 '나쁜 감정이 생긴 이유' 개수
CAUSE_RISE = 0.05   # 화·슬픔·두려움이 이만큼 넘게 오르면 이유를 기억


def apply_events(s, events, why=None):
    unknown = [e for e in events if e not in EVENTS]
    if unknown:
        raise SystemExit(f"알 수 없는 사건: {unknown}. 'events' 명령으로 목록을 확인하세요.")

    t = s["temperament"]
    mem = s.setdefault("memory", {})
    habit = t.get("habit") or roll_temperament(t["seed"], t.get("type", "random"))["habit"]

    def familiarity_factor(ev):
        v = VALENCE.get(ev)
        if not v:
            return 1.0
        return clamp(1 - habit[v] * mem.get(ev, 0.0), 0.2, 1.6)
    factor = {ev: familiarity_factor(ev) for ev in events}

    before = dict(s["ce"])

    # 0) 기억 흐려짐: 익숙함이 잊는 속도만큼 빠짐
    for ev in list(mem):
        mem[ev] *= (1 - habit["forget"])
        if mem[ev] < 0.005:
            del mem[ev]

    # 1) 감쇠: 천성으로 정해진 기준값 쪽으로 돌아감
    for k, cfg in CE.items():
        s["ce"][k] += (t["baseline"][k] - s["ce"][k]) * t.get("decay", {}).get(k, cfg["decay"])
    for k, cfg in ST.items():
        s["st"][k] += (t["baseline"][k] - s["st"][k]) * cfg["decay"]

    # 2) 사건 반영 (St 먼저 → 그 St로 Ce 민감도 계산)
    for ev, intensity in events.items():
        intensity = clamp(float(intensity))
        for var, delta in EVENTS[ev].items():
            if var in ST:  # 천성 반응성: 피로는 지치는 속도, 안정감은 흔들리는(또 회복되는) 정도
                s["st"][var] = clamp(s["st"][var] + delta * intensity * factor[ev] * t["gain"].get(var, 1.0))
    for ev, intensity in events.items():
        intensity = clamp(float(intensity))
        for var, delta in EVENTS[ev].items():
            if var in CE:
                # 반응성은 오를 때도 내릴 때도 적용 (쉽게 달아오르면 쉽게 식음)
                # St에 따른 민감도는 오를 때만 적용
                gain = t["gain"].get(var, 1.0) * (sensitivity(var, s["st"]) if delta > 0 else 1.0)
                s["ce"][var] = clamp(s["ce"][var] + delta * intensity * factor[ev] * gain)

    # 3) 해명·사과: 천성의 용서만큼 나쁜 감정이 풀리고, 나쁜 사건 기억도 조금 흐려짐
    if "apology" in events:
        fg = t.get("forgive")
        if fg is None:
            fg = roll_temperament(t["seed"], t.get("type", "random"))["forgive"]
        amt = fg * clamp(float(events["apology"])) * factor["apology"]
        for k in ("anger", "sadness", "fear"):
            over = s["ce"][k] - t["baseline"][k]
            if over > 0:
                s["ce"][k] -= over * amt
        for ev in list(mem):
            if VALENCE.get(ev) == "neg":
                mem[ev] *= (1 - 0.5 * amt)

    # 3-1) 감정의 이유 기억: 나쁜 감정이 오른 턴의 이유(--why)를 남기고, 사과를 받으면 '풀림' 표시
    causes = s.setdefault("causes", [])
    if "apology" in events:
        for c in causes:
            c["forgiven"] = True
    up = [CE[k]["label"] for k in ("anger", "sadness", "fear") if s["ce"][k] - before[k] > CAUSE_RISE]
    if up and why:
        causes.append({"turn": s["turn"] + 1, "why": why, "feelings": up, "forgiven": False})
        del causes[:-CAUSE_KEEP]

    # 4) 기억 쌓기: 이번에 겪은 사건의 익숙함이 올라감
    for ev, intensity in events.items():
        if ev in VALENCE:
            m = mem.get(ev, 0.0)
            mem[ev] = m + (1 - m) * MEM_LEARN * clamp(float(intensity))
    s["last_factor"] = {ev: round(f, 3) for ev, f in factor.items() if ev in VALENCE}

    s["turn"] += 1
    s["last_events"] = events
    return s


# ---------------------------------------------------------------- 복합 감정
# Ce 다섯 개의 단독·두 개 조합 15가지 "원형".
# 지금 감정의 비율(모양)이 가장 닮은 원형이 종류를, 그 방향의 세기가 단어(약·중·강)를 정해요.
# (원형 이름 [약, 중, 강], 말투 힌트)
PROTOS = [
    (("joy",), ["흐뭇함", "만족", "환희"], "밝고 따뜻한 말투"),
    (("sadness",), ["울적함", "슬픔", "비통함"], "차분하고 가라앉은 말투"),
    (("curiosity",), ["관심", "호기심", "몰입"], "질문이 조금 늘어나는 말투"),
    (("anger",), ["언짢음", "짜증", "분노"], "짧고 단호한 말투, 공격하지 않음"),
    (("fear",), ["긴장", "불안", "공포"], "조심스러운 말투, 판단은 그대로"),
    (("joy", "curiosity"), ["기대", "설렘", "들뜸"], "신나고 궁금해하는 말투"),
    (("joy", "sadness"), ["아련함", "시원섭섭함", "벅참"], "따뜻하지만 살짝 가라앉은 말투"),
    (("joy", "anger"), ["장난기", "통쾌함", "의기양양"], "자신감 있고 장난스러운 말투"),
    (("joy", "fear"), ["두근거림", "조마조마함", "짜릿함"], "들뜨면서도 조심스러운 말투"),
    (("sadness", "curiosity"), ["아쉬움", "미련", "회한"], "곱씹어 보는 말투"),
    (("sadness", "anger"), ["서운함", "억울함", "원망"], "서운함이 살짝 묻어나되 탓하지 않는 말투"),
    (("sadness", "fear"), ["걱정", "근심", "절망감"], "걱정 어린 말투"),
    (("curiosity", "anger"), ["의아함", "반발심", "투지"], "따져 묻되 무례하지 않은 말투"),
    (("curiosity", "fear"), ["경계심", "조심스러운 탐색", "경외감"], "신중하게 살피는 말투"),
    (("anger", "fear"), ["예민함", "방어심", "적개심"], "방어적이지만 선을 지키는 말투"),
]
TIER = (0.40, 0.85)  # 투영 세기가 이 값보다 작으면 약, 그다음 중, 그 이상 강

# 태도: St가 감정을 어떻게 받아들이는지. neg = 화·두려움·슬픔 중 가장 큰 값
ATTITUDES = [
    ("사명감", "흔들려도 할 일에 집중함", lambda ce, st, neg: neg * st["stability"] * 1.4),
    ("위축", "조심스럽지만 입장은 지킴", lambda ce, st, neg: neg * (1 - st["stability"]) * 1.6),
    ("보람", "차분한 자신감", lambda ce, st, neg: ce["joy"] * st["stability"] * 1.2),
    ("무기력", "답이 조금 간결해짐", lambda ce, st, neg: st["fatigue"] * (1.2 - ce["curiosity"])),
    ("평온", "편안한 말투", lambda ce, st, neg: st["stability"] * (1 - neg) * (1 - st["fatigue"])),
]


REST_NORM = 0.08  # 상승분이 이보다 작으면 "평소 기분"


def excess(s):
    """천성 기준값보다 얼마나 올랐는지 (0~1). 오를 수 있는 여유분 대비 비율."""
    b = s["temperament"]["baseline"]
    return {k: max(0.0, s["ce"][k] - b[k]) / max(1e-9, 1 - b[k]) for k in CE}


def complex_emotions(s):
    # 복합 감정은 절대값이 아니라 "평소보다 오른 만큼"으로 계산해요.
    # (평소 깔려 있는 기쁨이 화와 섞여 '통쾌함'이 뜨던 문제 해결)
    v = s["ce"]
    e = excess(s)
    norm = math.sqrt(sum(x * x for x in e.values()))
    resting = norm < REST_NORM
    norm = norm or 1e-9
    mix = []
    for ks, names, tone in PROTOS:
        proj = sum(e[k] for k in ks) / math.sqrt(len(ks))   # 원형 방향으로의 세기
        sim = proj / norm                                    # 모양이 얼마나 닮았는지 (코사인)
        strength = clamp(proj * sim ** 3)
        tier = 0 if proj < TIER[0] else 1 if proj < TIER[1] else 2
        mix.append({"name": names[tier], "tier": ["약", "중", "강"][tier],
                    "mix": "+".join(CE[k]["label"] for k in ks),
                    "strength": round(strength, 3), "tone": tone})
    mix.sort(key=lambda m: m["strength"], reverse=True)
    if resting:
        mix.insert(0, {"name": "평소 기분", "tier": "-", "mix": "-", "strength": 0.0, "tone": "평소 말투"})
    neg = max(v["fear"], v["anger"], v["sadness"])
    att = {name: round(clamp(f(v, s["st"], neg)), 3) for name, _, f in ATTITUDES}
    return {"mix": mix, "attitude": att}


# ---------------------------------------------------------------- 표현 가이드
def tone_guide(s, cx):
    notes = []
    m1, m2 = cx["mix"][0], cx["mix"][1]
    if m1["strength"] > 0.2:
        notes.append(m1["tone"])
    if m2["strength"] > 0.3 and m2["strength"] > m1["strength"] * 0.7:
        notes.append(m2["tone"])
    for name, tone, _ in ATTITUDES:
        if name != "평온" and cx["attitude"][name] > 0.45:
            notes.append(tone)
    return notes or ["평소 말투"]


def report(s):
    cx = complex_emotions(s)
    ce_sorted = sorted(s["ce"].items(), key=lambda kv: kv[1], reverse=True)
    t = s["temperament"]
    return {
        "turn": s["turn"],
        "temperament": {
            "seed": t["seed"], "label": temperament_label(t),
            "type": t.get("type", "random"), "traits": temperament_traits(t),
            "baseline": t["baseline"], "gain": t["gain"], "decay": t["decay"],
            "half_life_turns": {k: round(half_life(d), 1) for k, d in t["decay"].items()},
            "habit": t.get("habit", {}),
            "forgive": t.get("forgive"),
        },
        "Ce": {f'{CE[k]["label"]}({k})': round(v, 3) for k, v in s["ce"].items()},
        "St": {f'{ST[k]["label"]}({k})': round(v, 3) for k, v in s["st"].items()},
        "Cx": [{k: m[k] for k in ("name", "tier", "mix", "strength")} for m in cx["mix"][:5]],
        "attitude": cx["attitude"],
        "dominant": {
            "Ce": [CE[k]["label"] for k, v in ce_sorted[:2]],
            "Cx": [m["name"] for m in cx["mix"][:2] if m["strength"] > 0.2],
            "attitude": [k for k, v in cx["attitude"].items() if v > 0.45 and k != "평온"],
        },
        "tone": tone_guide(s, cx),
        "last_events": s.get("last_events", {}),
        "memory": {ev: round(m, 3) for ev, m in sorted(s.get("memory", {}).items(), key=lambda kv: -kv[1])},
        "last_factor": s.get("last_factor", {}),
        "causes": s.get("causes", []),
    }


def bar(v, width=20):
    n = int(round(v * width))
    return "█" * n + "·" * (width - n)


def pretty(r):
    t = r["temperament"]
    hl = " ".join(f"{CE[k]['label']}{v}" for k, v in t["half_life_turns"].items())
    lines = [f"[turn {r['turn']}]  천성 #{t['seed']} {t['label']} ({', '.join(t['traits'])})",
             f"여운(반감 턴): {hl}",
             f"events: {r['last_events'] or '-'}", "── Ce"]
    lines += [f"  {k:<16} {bar(v)} {v:.2f}" for k, v in r["Ce"].items()]
    lines.append("── St")
    lines += [f"  {k:<16} {bar(v)} {v:.2f}" for k, v in r["St"].items()]
    lines.append("── Cx (비율 → 종류, 세기 → 단어)")
    lines += [f"  {m['name'] + ' (' + m['mix'] + '·' + m['tier'] + ')':<22} {bar(m['strength'])} {m['strength']:.2f}"
              for m in r["Cx"]]
    lines.append("── 태도 (St 반응)")
    lines += [f"  {k:<16} {bar(v)} {v:.2f}" for k, v in r["attitude"].items()]
    if r["memory"]:
        lines.append("── 사건 기억 (익숙함)")
        lines += [f"  {ev:<16} {bar(m)} {m:.2f}" for ev, m in r["memory"].items()]
    if r["last_factor"]:
        lines.append("── 이번 반응 배율: " + ", ".join(f"{ev} ×{f:.2f}" for ev, f in r["last_factor"].items()))
    if r.get("causes"):
        lines.append("── 감정의 이유 (최근)")
        lines += [f"  {c['turn']}턴 {'·'.join(c['feelings'])}: {c['why']}" + (" (사과받음)" if c["forgiven"] else "") for c in r["causes"]]
    lines.append("── tone: " + " / ".join(r["tone"]))
    return "\n".join(lines)


# ---------------------------------------------------------------- CLI
def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return
    cmd = argv[1]
    as_json = "--json" in argv
    args = [a for a in argv[2:] if a != "--json"]
    why = None
    if "--why" in args:
        i = args.index("--why")
        why = args[i + 1] if i + 1 < len(args) else None
        del args[i:i + 2]

    if cmd == "init":
        seed = int(args[args.index("--seed") + 1]) if "--seed" in args else None
        type_ = args[args.index("--type") + 1] if "--type" in args else "random"
        s = default_state(seed, type_)
        save_state(s)
    elif cmd == "update":
        if args and args[0] == "--file":
            with open(args[1], encoding="utf-8") as f:
                events = json.load(f)
        elif args:
            events = json.loads(args[0])
        else:
            events = {}
        s = apply_events(load_state(), events, why)
        save_state(s)
    elif cmd == "show":
        s = load_state()
    elif cmd == "events":
        for k, v in EVENTS.items():
            deltas = ", ".join(f"{var}{d:+.2f}" for var, d in v.items() if var != "desc")
            print(f"{k:<13} {v['desc']:<16} {deltas}")
        return
    else:
        raise SystemExit(f"알 수 없는 명령: {cmd}")

    r = report(s)
    print(json.dumps(r, ensure_ascii=False, indent=2) if as_json else pretty(r))


if __name__ == "__main__":
    main(sys.argv)
