"""
KB 딱좋은 e-건강보험 무배당(갱신형)(간편심사형 355) 전체 보험료 수집기

URL: https://www.kblife.co.kr/insurance-product/productDetails.do?linkCd=ON_PD_YT_01&productType=5

수집 조합:
  - 성별: 남/여 (2)
  - 나이: 15~75세 (61)
  - 플랜: 든든 / 실속 / 뇌심 / 입원 (4)
  - 보험기간: 10 / 20 / 30년 (3)
  - 납입기간: 보험기간별 전기납
      10년만기 → 10년납 (1)
      20년만기 → 10년납, 20년납 (2)
      30년만기 → 10년납, 20년납, 30년납 (3)
  - 가입금액: 1000만 / 2000만 / 3000만원 (3)
  총 2 × 61 × 4 × (1+2+3) × 3 = 8,784개

WAF 우회 전략:
  1. Playwright 브라우저로 실제 사이트 접속 → SESSION 쿠키 포함 헤더 캡처
  2. 캡처한 헤더로 직접 isReCal API 호출 (초기 계산 없이 바로 isReCal)
  3. API 호출 간 12~20초 랜덤 딜레이 (WAF 감지 회피)
  4. 20회 API 호출마다 브라우저 컨텍스트 갱신 (세션 재발급)
  5. 차단 시 지수 백오프 대기 (최대 3회 재시도)
  6. 10개 수집마다 CSV 중간 저장 → 재시작 시 이어서 수집 가능

예상 소요 시간: 약 30~40시간 (딜레이에 따라)
출력 파일: ../data/parsed/kb_health_yt01_premiums.csv

실행 방법:
  cd scraper && python collect_yt01_full.py

중단 후 재시작:
  동일 명령어 재실행 시 기존 CSV에서 이어서 수집
"""

import asyncio
import csv
import json
import os
import random
import signal
import sys

from playwright.async_api import async_playwright, Error as PlaywrightError


class WafBlocked(Exception):
    """WAF 차단 감지 — 컨텍스트 갱신 후 재시도 신호"""
    pass

# ── 설정 ──────────────────────────────────────────────────────────────────────
TARGET_URL = (
    "https://www.kblife.co.kr/insurance-product/productDetails.do"
    "?linkCd=ON_PD_YT_01&productType=5"
)
API_URL = "https://www.kblife.co.kr/api/insuranceplan/premium-calculate"
PLANS_URL_BASE = "https://www.kblife.co.kr/api/insuranceplan/insuranceplans"
OUTPUT_FILE = "../data/parsed/kb_health_yt01_premiums.csv"
# 검증 결과: 보험료 = 기본보험료(고정) + 단가 × 가입금액 (1차 선형)
# → 1000만/2000만 2개만 수집, 3000만은 P(3000)=P(2000)+(P(2000)-P(1000))으로 역산

PRODUCT_CODE = "331600104"  # KB 딱좋은 e-건강보험(갱신형)(355)

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
    "Mozilla/5.0 (Windows NT 11.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
]

GENDERS = [("1", "남"), ("2", "여")]
AGES = list(range(20, 65))  # 20~64세

# 플랜 이름 (capture 결과로 확인된 실제 planName 값)
PLANS = ["든든", "실속", "뇌심", "입원"]

# 보험기간 → 납입기간 매핑 (전기납만: 납입기간 = 보험기간)
INSURANCE_TERMS = ["10", "20", "30"]
PAYMENT_TERM_MAP = {
    "10": ["10"],
    "20": ["20"],
    "30": ["30"],
}

# 가입금액 (원 단위) — 2개만 수집, 3000만은 역산
# P(3000만) = P(2000만) + (P(2000만) - P(1000만))
ENTRY_AMOUNTS = [10_000_000, 20_000_000]

# WAF 우회 딜레이 (테스트 결과: 10초 이하 3회 연속 → 차단됨)
DELAY_MIN = 14   # 초 (최소)
DELAY_MAX = 20   # 초 (최대)
CONTEXT_REFRESH_EVERY = 5   # N번 API 호출마다 컨텍스트 갱신 (세션/쿠키 완전 초기화)
SAVE_EVERY = 1              # 매 수집마다 즉시 저장 (중단 시 데이터 손실 방지)


# ── 유틸리티 ─────────────────────────────────────────────────────────────────

def age_to_birthday(age: int) -> str:
    """나이 → 생년월일 (2026 기준, YYYYMMDD)"""
    return f"{2026 - age}0101"


def load_existing(path: str) -> tuple[list[dict], set]:
    """기존 CSV에서 이미 수집된 데이터와 완료 키 세트 반환"""
    if not os.path.exists(path):
        return [], set()
    with open(path, "r", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    done = {
        (r["gender"], r["age"], r["plan_name"], r["insurance_term"],
         r["payment_term"], r["entry_amount_만"])
        for r in rows
        if r.get("monthly_premium") and int(r["monthly_premium"]) > 0
    }
    return rows, done


def save_csv(records: list[dict], path: str):
    """CSV 저장 (UTF-8 BOM, 엑셀 호환)"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=records[0].keys())
        writer.writeheader()
        writer.writerows(records)


# ── Playwright 헬퍼 ──────────────────────────────────────────────────────────

async def load_page(browser, max_tries: int = 5):
    """
    사이트 로드. WAF 차단/오류 시 컨텍스트 자체를 새로 만들어 재시도.
    반환값: (ctx, page)
    """
    for i in range(max_tries):
        ctx = await browser.new_context(
            user_agent=random.choice(USER_AGENTS),
            viewport={"width": random.choice([1280, 1366, 1440, 1920]), "height": random.choice([720, 768, 900, 1080])},
            locale="ko-KR",
            timezone_id="Asia/Seoul",
        )
        pg = await ctx.new_page()
        # navigator.webdriver 숨기기 (자동화 감지 회피)
        await pg.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
            Object.defineProperty(navigator, 'plugins', {get: () => [1,2,3]});
            Object.defineProperty(navigator, 'languages', {get: () => ['ko-KR','ko','en-US','en']});
        """)
        try:
            await pg.goto(TARGET_URL, wait_until="networkidle", timeout=60_000)
            blocked = await pg.evaluate(
                "() => document.title.toLowerCase().includes('block') || "
                "document.body.innerText.toLowerCase().includes('firewall')"
            )
            if blocked:
                await ctx.close()
                wait_sec = 30 * (i + 1)
                print(f"  → WAF 페이지 차단. 컨텍스트 갱신 + {wait_sec}초 대기 ({i+1}/{max_tries})...")
                await asyncio.sleep(wait_sec)
                continue
            return ctx, pg
        except Exception as e:
            await ctx.close()
            print(f"  → 페이지 로드 오류: {e}. 컨텍스트 갱신 + 20초 대기...")
            await asyncio.sleep(20)
    # 모든 시도 실패 — 마지막으로 컨텍스트 하나 만들어서 반환 (차단 상태여도 API는 될 수 있음)
    print("  → 페이지 로드 계속 실패. 현재 컨텍스트로 API 시도 계속...")
    ctx = await browser.new_context(
        user_agent=random.choice(USER_AGENTS),
        viewport={"width": 1280, "height": 720},
        locale="ko-KR",
        timezone_id="Asia/Seoul",
    )
    pg = await ctx.new_page()
    await pg.add_init_script("""
        Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
        Object.defineProperty(navigator, 'plugins', {get: () => [1,2,3]});
        Object.defineProperty(navigator, 'languages', {get: () => ['ko-KR','ko','en-US','en']});
    """)
    try:
        await pg.goto(TARGET_URL, wait_until="networkidle", timeout=60_000)
    except Exception:
        pass
    return ctx, pg


async def capture_api_headers(page) -> dict:
    """
    계산 버튼을 한 번 클릭하여 실제 브라우저가 전송하는 HTTP 헤더 캡처.
    SESSION 쿠키, x-requested-with 등 WAF 통과에 필요한 헤더 포함.
    """
    captured: dict = {}

    async def intercept(route, request):
        if "premium-calculate" in request.url and request.method == "POST":
            captured.update(dict(request.headers))
        await route.continue_()

    await page.route("**/*premium-calculate*", intercept)

    # 팝업/모달 전체 닫기 (간편심사, 공지, 쿠키 등)
    await page.evaluate("""() => {
        const closeTexts = ['닫기', '확인', '오늘 하루 보지 않기', '오늘하루', '유병자', '검진대상', '×', 'X', 'close'];
        // 보이는 모달/팝업 레이어부터 처리
        const layers = document.querySelectorAll('.popup, .modal, .layer-popup, [class*="popup"], [class*="modal"], [class*="layer"], [id*="popup"], [id*="modal"]');
        layers.forEach(layer => {
            if (layer.offsetParent === null) return; // 숨겨진 요소 제외
            const btns = Array.from(layer.querySelectorAll('button, a, [role="button"]'));
            const closeBtn = btns.find(b => closeTexts.some(t => b.textContent.trim().includes(t)));
            if (closeBtn) closeBtn.click();
        });
        // 전역 버튼 중 닫기 패턴
        const allBtns = Array.from(document.querySelectorAll('button, a'));
        const popupClose = allBtns.find(b =>
            b.textContent.includes('유병자') ||
            b.textContent.includes('검진대상') ||
            (b.closest('.popup, .modal, [class*="popup"], [class*="modal"]') &&
             closeTexts.some(t => b.textContent.trim().includes(t)))
        );
        if (popupClose) popupClose.click();
    }""")
    await asyncio.sleep(1.5)

    # 생년월일 / 성별 입력 후 계산 버튼 클릭
    await page.evaluate("""() => {
        // 생년월일 입력
        document.querySelectorAll('#birthday, input[placeholder*="생년월일"]').forEach(el => {
            el.value = '19860101';
            el.dispatchEvent(new Event('input', {bubbles: true}));
            el.dispatchEvent(new KeyboardEvent('keyup', {bubbles: true}));
        });
        // 성별 선택 (남)
        document.querySelectorAll('input[name="genderCode"]').forEach(r => {
            if (r.value === '1') {
                r.checked = true;
                r.click();
                r.dispatchEvent(new Event('change', {bubbles: true}));
            }
        });
    }""")
    await asyncio.sleep(0.5)

    # 계산 버튼 클릭 (헤더 캡처 트리거)
    await page.evaluate(
        "() => { const btn = document.getElementById('calculateResult'); if (btn) btn.click(); }"
    )
    await asyncio.sleep(5)  # API 응답 대기

    await page.unroute("**/*premium-calculate*")

    if not captured:
        print("  ⚠️  헤더 캡처 실패. 기본 헤더 사용.")
        return {
            "content-type": "application/json;charset=UTF-8",
            "x-requested-with": "XMLHttpRequest",
        }

    # content-type 강제 설정 (캡처 헤더에 없는 경우 대비)
    captured.setdefault("content-type", "application/json;charset=UTF-8")
    return captured


async def call_premium_api(page, payload: dict, headers: dict) -> str:
    """premium-calculate API 호출 → 응답 텍스트 반환"""
    return await page.evaluate(
        """async ({url, payload, headers}) => {
            try {
                const res = await fetch(url, {
                    method: 'POST',
                    headers: headers,
                    body: JSON.stringify(payload)
                });
                return await res.text();
            } catch(e) {
                return 'FETCH_ERROR:' + e.message;
            }
        }""",
        {"url": API_URL, "payload": payload, "headers": headers},
    )


async def get_plan_detail(page, plan_id: str) -> dict:
    """플랜 상세 정보 조회 (보험료 포함)"""
    text = await page.evaluate(
        f"""async () => {{
            try {{
                const res = await fetch('{PLANS_URL_BASE}/{plan_id}');
                return await res.text();
            }} catch(e) {{
                return 'FETCH_ERROR:' + e.message;
            }}
        }}"""
    )
    if not text or text.startswith("FETCH_ERROR:"):
        return {}
    try:
        return json.loads(text)
    except Exception:
        return {}


# ── 보험료 계산 ───────────────────────────────────────────────────────────────

async def fetch_premium(
    page,
    gender_code: str,
    age: int,
    plan_name: str,
    ins_term: str,
    pay_term: str,
    amount: int,
    api_headers: dict,
) -> dict | None:
    """
    isReCal API 호출 → 플랜 상세 조회 → 보험료 레코드 반환.
    WAF 차단 시 WafBlocked 예외 발생 → 호출부에서 컨텍스트 갱신 후 재시도.
    """
    birthday = age_to_birthday(age)
    payload = {
        "productCode": PRODUCT_CODE,
        "productCode2": "",
        "birthday": birthday,
        "genderCode": gender_code,
        "isVariable": False,
        "isAnnuity": False,
        "pcOnline": True,
        "keywords": [],
        "prmumCalMthdTpCd": "1",
        "prodCrncCd": "410",
        "grade": "",
        "planName": plan_name,
        "isReCal": "true",
        "entryAmount": amount,
        "paymentMethod": "3",
        "insuranceTerm": ins_term,
        "insuranceTermType": "1",
        "paymentTerm": pay_term,
        "paymentTermType": "1",
        "annuityStartAge": None,
        "annuityGuaranteeTerm": None,
    }

    text = await call_premium_api(page, payload, api_headers)

    # WAF 차단 또는 오류 감지 → 즉시 예외 (재시도는 호출부에서 컨텍스트 갱신 후 처리)
    is_blocked = (
        not text
        or text.startswith("FETCH_ERROR:")
        or "<html" in text.lower()
        or "firewall" in text.lower()
        or "blocked" in text.lower()
    )
    if is_blocked:
        raise WafBlocked()

    # JSON 파싱
    try:
        data = json.loads(text)
    except Exception:
        print(f"    ⚠️  JSON 파싱 오류: {text[:120]}")
        return None

    plan_ids = data.get("results", [])
    if not plan_ids:
        # 해당 조합을 지원하지 않음 (정상적인 빈 결과)
        return None

    # 플랜 상세에서 보험료 추출
    await asyncio.sleep(1.5)  # plan detail 호출 전 짧은 대기
    for pid in plan_ids:
        detail = await get_plan_detail(page, pid)
        premium = detail.get("premium")
        if premium is not None:
            return {
                "product_name": detail.get("productShortName", "KB 딱좋은 e-건강보험(갱신형)"),
                "plan_name": plan_name,
                "gender": "남" if gender_code == "1" else "여",
                "age": age,
                "insurance_term": ins_term,
                "payment_term": pay_term,
                "entry_amount_만": amount // 10_000,
                "monthly_premium": premium,
                "insurance_age": detail.get("insuranceAge", ""),
                "plan_id": pid,
            }

    return None


# ── 메인 ─────────────────────────────────────────────────────────────────────

async def main():
    all_records, done_keys = load_existing(OUTPUT_FILE)

    # Ctrl+C 시 자동 저장
    def on_interrupt(sig, frame):
        if all_records:
            save_csv(all_records, OUTPUT_FILE)
            print(f"\n[중단] {len(all_records)}개 저장 완료 → {OUTPUT_FILE}")
        sys.exit(0)
    signal.signal(signal.SIGINT, on_interrupt)
    if done_keys:
        print(f"기존 데이터 {len(all_records)}개 로드. 이어서 수집 시작.\n")

    # 전체 조합 목록 생성
    combos: list[tuple] = []
    for gender_code, gender_name in GENDERS:
        for age in AGES:
            for plan in PLANS:
                for ins_term in INSURANCE_TERMS:
                    for pay_term in PAYMENT_TERM_MAP[ins_term]:
                        for amount in ENTRY_AMOUNTS:
                            key = (
                                gender_name, str(age), plan,
                                ins_term, pay_term, str(amount // 10_000)
                            )
                            combos.append((
                                gender_code, gender_name, age, plan,
                                ins_term, pay_term, amount, key
                            ))

    total = len(combos)
    skippable = sum(1 for *_, key in combos if key in done_keys)
    remaining = total - skippable
    print(f"총 {total}개 조합 | 완료 {skippable}개 | 남은 {remaining}개")
    print(f"예상 소요: 약 {remaining * (DELAY_MIN + DELAY_MAX) // 2 // 3600}시간\n")

    async with async_playwright() as p:
        # 실제 Chrome에 연결 (WAF 우회)
        # 먼저 터미널에서 실행:
        # /Applications/Google\ Chrome.app/Contents/MacOS/Google\ Chrome \
        #   --remote-debugging-port=9222 --user-data-dir=/tmp/kb-collect --no-first-run
        browser = await p.chromium.connect_over_cdp("http://localhost:9222")

        # 기존 Chrome 컨텍스트 사용 (실제 사용자 세션/쿠키 그대로)
        contexts = browser.contexts
        ctx = contexts[0] if contexts else await browser.new_context()

        # 이미 열린 KB Life 탭 재사용 (팝업을 미리 닫아둔 상태 유지)
        existing_pages = ctx.pages
        kb_page = next((p for p in existing_pages if "kblife.co.kr" in p.url), None)
        if kb_page:
            print(f"기존 KB Life 탭 재사용: {kb_page.url}")
            page = kb_page
        else:
            print("KB Life 페이지 로드 중...")
            page = await ctx.new_page()
            await page.goto(TARGET_URL, wait_until="networkidle", timeout=60_000)
            print("팝업이 있으면 직접 닫아주세요. 10초 대기...")
            await asyncio.sleep(10)

        print("API 헤더 캡처 중...")
        api_headers = await capture_api_headers(page)
        print(f"헤더 캡처 완료: {list(api_headers.keys())}")
        print("WAF 쿨다운 대기 중 (20초)...")
        await asyncio.sleep(20)
        print()

        # 이미 수집된 항목 제외 — 루프 자체를 미수집 항목만으로 구성
        remaining = [(gc, gn, a, pl, it, pt, amt, k)
                     for gc, gn, a, pl, it, pt, amt, k in combos
                     if k not in done_keys]
        remain_total = len(remaining)
        print(f"미수집 항목: {remain_total}개 → 수집 시작\n")

        api_call_count = 0

        async def refresh_context():
            nonlocal api_headers
            # 페이지 reload → 새 SESSION 쿠키 발급 (팝업은 첫 방문 후 재발생 안 함)
            print("  → 세션 갱신 중 (페이지 reload)...")
            try:
                await page.reload(wait_until="networkidle", timeout=60_000)
            except Exception as e:
                print(f"  → reload 오류 무시: {e}")
            await asyncio.sleep(3)
            api_headers = await capture_api_headers(page)
            print(f"  → 갱신 완료. WAF 쿨다운 20초...")
            await asyncio.sleep(20)

        for idx, (gender_code, gender_name, age, plan, ins_term, pay_term, amount, key) in enumerate(remaining, 1):

            # 5회마다 컨텍스트 갱신 (세션/쿠키 완전 초기화)
            if api_call_count > 0 and api_call_count % CONTEXT_REFRESH_EVERY == 0:
                print(f"  → [{api_call_count}회 완료] 컨텍스트 갱신...")
                await refresh_context()

            # WAF 차단 시 대기 후 재시도 (페이지 재로드 없음 — 재로드가 더 심한 차단 유발)
            record = None
            for waf_attempt in range(3):
                try:
                    record = await fetch_premium(
                        page, gender_code, age, plan, ins_term, pay_term, amount, api_headers
                    )
                    api_call_count += 1
                    break
                except WafBlocked:
                    if waf_attempt < 2:
                        wait = 60 * (waf_attempt + 1)
                        print(f"  ⚠️  WAF 차단 → {wait}초 대기 후 재시도 ({waf_attempt + 1}/2)...")
                        await asyncio.sleep(wait)
                    else:
                        print(f"  ⚠️  3회 모두 차단 → 건너뜀")
                except PlaywrightError as e:
                    if "closed" in str(e).lower() or "target" in str(e).lower():
                        print(f"  ⚠️  브라우저/컨텍스트 닫힘 → 재시작 후 재시도...")
                        await refresh_context()
                    else:
                        print(f"  ⚠️  Playwright 오류: {e}")
                        break

            amt_label = f"{amount // 10_000}만"
            if record:
                all_records.append(record)
                done_keys.add(key)
                print(
                    f"[{idx}/{remain_total}] ✓ "
                    f"{gender_name} {age}세 {plan} "
                    f"{ins_term}년만기 {pay_term}년납 {amt_label} "
                    f"→ {record['monthly_premium']:,}원"
                )
            else:
                print(
                    f"[{idx}/{remain_total}] ✗ "
                    f"{gender_name} {age}세 {plan} "
                    f"{ins_term}년만기 {pay_term}년납 {amt_label} "
                    f"→ 미지원 or WAF 차단"
                )

            # CSV 중간 저장
            if len(all_records) % SAVE_EVERY == 0 and all_records:
                save_csv(all_records, OUTPUT_FILE)
                print(f"  → 중간 저장: {len(all_records)}개")

            # WAF 우회 딜레이
            await asyncio.sleep(random.uniform(DELAY_MIN, DELAY_MAX))

        await page.close()

    # 최종 저장
    if all_records:
        save_csv(all_records, OUTPUT_FILE)
        print(f"\n=== 완료 ===")
        print(f"총 {len(all_records)}개 데이터 저장 → {OUTPUT_FILE}")
    else:
        print("\n수집된 데이터가 없습니다.")


if __name__ == "__main__":
    asyncio.run(main())
