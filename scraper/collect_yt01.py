"""
KB 딱좋은 e-건강보험 무배당(갱신형)(간편심사형(355))(해약환급금 미지급형) 보험료 수집기

상품: KB 딱좋은 e-건강보험 (ON_PD_YT_01)
조합: 성별(2) × 나이(15~75) × 플랜(4) × 보험기간(10/20/30) × 납입기간 × 가입금액(1000/2000/3000만)
방식: 사이트 버튼 클릭 → 헤더 캡처 → 동일 헤더로 isReCal 호출
"""

import asyncio
import json
import csv
import os
import random
from playwright.async_api import async_playwright

TARGET_URL = "https://www.kblife.co.kr/insurance-product/productDetails.do?linkCd=ON_PD_YT_01&productType=5"
API_URL = "https://www.kblife.co.kr/api/insuranceplan/premium-calculate"
PLANS_URL = "https://www.kblife.co.kr/api/insuranceplan/insuranceplans"
OUTPUT_FILE = "../data/parsed/kb_health_355_premiums.csv"

PRODUCT_CODE = "331600104"

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
]

GENDERS = [("1", "남"), ("2", "여")]
AGES = list(range(15, 76))        # 15~75세
PLAN_NAMES = ["든든", "실속", "뇌심", "입원"]
INSURANCE_TERMS = ["10", "20", "30"]   # 10년 / 20년 / 30년 만기
ENTRY_AMOUNTS = [1000, 2000, 3000]     # 만원 단위 (UI 표시값)
ENTRY_AMOUNT_MAP = {1000: 10000000, 2000: 20000000, 3000: 30000000}  # API용 원 단위

# 납입기간 매핑 (보험기간별 전기납만 우선. 추후 확장 가능)
# 보험기간=10년이면 납입기간=10년 전기납, 20년이면 20년 전기납 등
PAYMENT_TERM_MAP = {
    "10": ["10"],
    "20": ["10", "20"],
    "30": ["10", "20", "30"],
}


def age_to_birthday(age: int) -> str:
    """나이 → 생년월일 (YYYYMMDD, 1월 1일 기준)"""
    return f"{2026 - age}0101"


def load_existing(path: str) -> tuple[list[dict], set]:
    if not os.path.exists(path):
        return [], set()
    with open(path, "r", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    done = {(r["gender"], r["age"], r["plan_name"], r["insurance_term"], r["payment_term"], r["entry_amount"]) for r in rows}
    return rows, done


async def load_page_with_retry(page, max_tries=5):
    for attempt in range(max_tries):
        try:
            await page.goto(TARGET_URL, wait_until="networkidle", timeout=60000)
            # WAF 차단 여부 확인
            blocked = await page.evaluate("() => document.title.includes('blocked') || document.body.innerText.includes('Web firewall')")
            if blocked:
                wait_sec = 60 * (attempt + 1)
                print(f"  → WAF 차단 감지. {wait_sec}초 대기 후 재시도 ({attempt+1}/{max_tries})...")
                await asyncio.sleep(wait_sec)
                continue
            return True
        except Exception as e:
            print(f"  → 페이지 로드 실패: {e}. 30초 대기...")
            await asyncio.sleep(30)
    raise Exception("페이지 로드 최대 재시도 초과")


async def get_api_headers(page) -> dict:
    """
    계산 버튼 클릭 후 실제 API 요청 헤더 캡처
    WAF 우회: 사이트 JS가 보내는 헤더(XSRF-TOKEN 등)를 사용
    """
    captured_headers = {}

    async def intercept(route, request):
        if "premium-calculate" in request.url and request.method == "POST":
            captured_headers.update(dict(request.headers))
        await route.continue_()

    await page.route("**/*premium-calculate*", intercept)

    # 임시 birthday/gender 설정 후 계산 버튼 클릭
    await page.evaluate("""() => {
        document.querySelectorAll('#birthday, input[placeholder*="생년월일"]').forEach(el => {
            el.value = '19860101';
            el.dispatchEvent(new Event('input', {bubbles: true}));
            el.dispatchEvent(new KeyboardEvent('keyup', {bubbles: true}));
        });
        document.querySelectorAll('input[name="genderCode"]').forEach(r => {
            if (r.value === '1') { r.checked = true; r.click(); r.dispatchEvent(new Event('change', {bubbles: true})); }
        });
    }""")
    await asyncio.sleep(0.5)

    await page.evaluate("() => { const btn = document.getElementById('calculateResult'); if(btn) btn.click(); }")
    await asyncio.sleep(5)

    await page.unroute("**/*premium-calculate*")
    return captured_headers


async def call_api(page, payload: dict, headers: dict) -> str:
    """captured 헤더를 사용해 API 호출"""
    response = await page.evaluate("""async ({url, payload, headers}) => {
        try {
            const res = await fetch(url, {
                method: 'POST',
                headers: headers,
                body: JSON.stringify(payload)
            });
            return await res.text();
        } catch(e) { return 'ERROR:' + e.message; }
    }""", {"url": API_URL, "payload": payload, "headers": headers})
    return response


async def fetch_plan_detail(page, plan_id: str) -> dict:
    """플랜 상세 (보험료 포함) 조회"""
    response = await page.evaluate(f"""async () => {{
        try {{
            const res = await fetch('{PLANS_URL}/{plan_id}');
            return await res.text();
        }} catch(e) {{ return 'ERROR:' + e.message; }}
    }}""")
    if response.startswith("ERROR:"):
        return {}
    try:
        return json.loads(response)
    except Exception:
        return {}


async def calculate_premium(
    page, gender_code: str, age: int, plan_name: str,
    insurance_term: str, payment_term: str, entry_amount_man: int,
    api_headers: dict, retry: int = 3
) -> dict | None:
    """
    보험료 계산 (초기 → 재계산)
    - 초기 호출: planName으로 기본 계산 (반드시 사이트 버튼 클릭으로)
    - isReCal 호출: 보험기간/납입기간/가입금액 지정
    """
    birthday = age_to_birthday(age)
    entry_amount_won = ENTRY_AMOUNT_MAP[entry_amount_man]

    # ── 1단계: 초기 계산 (사이트 버튼 클릭 방식으로만 작동) ──────────────
    # 폼 값 설정
    await page.evaluate(f"""() => {{
        document.querySelectorAll('#birthday, input[placeholder*="생년월일"]').forEach(el => {{
            el.value = '{birthday}';
            el.dispatchEvent(new Event('input', {{bubbles: true}}));
            el.dispatchEvent(new KeyboardEvent('keyup', {{bubbles: true}}));
        }});
        document.querySelectorAll('input[name="genderCode"]').forEach(r => {{
            if (r.value === '{gender_code}') {{ r.checked = true; r.click(); r.dispatchEvent(new Event('change', {{bubbles: true}})); }}
        }});
    }}""")
    await asyncio.sleep(0.3)

    # 계산 버튼 클릭 (초기 planID 획득)
    init_plan_id = None
    init_response_holder = {}

    async def capture_init(route, request):
        if "premium-calculate" in request.url and request.method == "POST":
            try:
                body = json.loads(request.post_data or "{}")
                if body.get("planName") == plan_name and not body.get("isReCal"):
                    # 요청 진행 후 응답 캡처
                    resp = await route.fetch()
                    text = await resp.text()
                    init_response_holder["text"] = text
                    await route.fulfill(response=resp)
                    return
            except Exception:
                pass
        await route.continue_()

    await page.route("**/*premium-calculate*", capture_init)
    await page.evaluate("() => { const btn = document.getElementById('calculateResult'); if(btn) btn.click(); }")
    await asyncio.sleep(4)
    await page.unroute("**/*premium-calculate*")

    # 초기 응답 파싱
    init_text = init_response_holder.get("text", "")
    if not init_text:
        # 폴백: API 직접 호출 (헤더 있으면)
        if api_headers:
            init_payload = {
                "productCode": PRODUCT_CODE,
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
            }
            init_text = await call_api(page, init_payload, api_headers)

    if not init_text or init_text.startswith("ERROR:") or "<html" in init_text.lower():
        return None

    try:
        init_data = json.loads(init_text)
        ids = init_data.get("results", [])
        if ids:
            init_plan_id = ids[0]
    except Exception:
        return None

    # ── 2단계: isReCal (보험기간/납입기간/가입금액 지정) ────────────────
    for attempt in range(retry):
        recal_payload = {
            "productCode": PRODUCT_CODE,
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
            "entryAmount": entry_amount_won,
            "paymentMethod": "3",
            "insuranceTerm": insurance_term,
            "insuranceTermType": "1",
            "paymentTerm": payment_term,
            "paymentTermType": "1",
            "annuityStartAge": None,
            "annuityGuaranteeTerm": None,
        }

        if not api_headers:
            # 헤더 없으면 폴백: 기본 플랜 상세에서 premium 읽기 (보험기간 20년 고정)
            if init_plan_id and insurance_term == "20" and payment_term == "20":
                detail = await fetch_plan_detail(page, init_plan_id)
                if detail.get("premium") is not None:
                    return {
                        "product_name": detail.get("productShortName", ""),
                        "plan_name": plan_name,
                        "gender": "남" if gender_code == "1" else "여",
                        "age": age,
                        "insurance_term": insurance_term,
                        "payment_term": payment_term,
                        "entry_amount": entry_amount_man,
                        "monthly_premium": detail.get("premium"),
                        "insurance_age": detail.get("insuranceAge"),
                    }
            return None

        recal_text = await call_api(page, recal_payload, api_headers)

        if not recal_text or recal_text.startswith("ERROR:") or "<html" in recal_text.lower() or "blocked" in recal_text.lower():
            wait_sec = 60 * (attempt + 1)
            print(f"    → isReCal 차단 (시도 {attempt+1}/{retry}). {wait_sec}초 대기...")
            await asyncio.sleep(wait_sec)
            # 헤더 갱신
            await load_page_with_retry(page)
            api_headers.update(await get_api_headers(page))
            continue

        try:
            recal_data = json.loads(recal_text)
            plan_ids = recal_data.get("results", [])
        except Exception:
            return None

        if not plan_ids:
            return None

        # 플랜 상세에서 보험료 추출
        for pid in plan_ids:
            detail = await fetch_plan_detail(page, pid)
            if detail.get("premium") is not None:
                return {
                    "product_name": detail.get("productShortName", ""),
                    "plan_name": plan_name,
                    "gender": "남" if gender_code == "1" else "여",
                    "age": age,
                    "insurance_term": insurance_term,
                    "payment_term": payment_term,
                    "entry_amount": entry_amount_man,
                    "monthly_premium": detail.get("premium"),
                    "insurance_age": detail.get("insuranceAge"),
                }

    return None


def save_csv(records: list[dict], path: str):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not records:
        return
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=records[0].keys())
        writer.writeheader()
        writer.writerows(records)


async def main():
    all_records, done_keys = load_existing(OUTPUT_FILE)
    if done_keys:
        print(f"기존 {len(all_records)}개 로드. 이어서 수집 시작.\n")

    # 전체 조합 수 계산
    total_combos = 0
    combo_list = []
    for gender_code, gender_name in GENDERS:
        for age in AGES:
            for plan_name in PLAN_NAMES:
                for ins_term in INSURANCE_TERMS:
                    for pay_term in PAYMENT_TERM_MAP[ins_term]:
                        for amt in ENTRY_AMOUNTS:
                            key = (gender_name, str(age), plan_name, ins_term, pay_term, str(amt))
                            combo_list.append((gender_code, gender_name, age, plan_name, ins_term, pay_term, amt, key))
                            total_combos += 1

    print(f"총 {total_combos}개 조합 수집 예정\n")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)

        async def new_context_page():
            ctx = await browser.new_context(user_agent=random.choice(USER_AGENTS))
            pg = await ctx.new_page()
            return ctx, pg

        context, page = await new_context_page()

        print("페이지 로드 중...")
        await load_page_with_retry(page)
        print("페이지 로드 완료. API 헤더 수집 중...")

        api_headers = await get_api_headers(page)
        print(f"헤더 수집 완료: {list(api_headers.keys())}\n")

        count = 0
        request_count = 0

        for gender_code, gender_name, age, plan_name, ins_term, pay_term, amt, key in combo_list:
            count += 1

            if key in done_keys:
                print(f"[{count}/{total_combos}] 건너뜀 - {gender_name} {age}세 {plan_name} {ins_term}년만기 {pay_term}년납 {amt}만원")
                continue

            # 주기적으로 컨텍스트 갱신 (WAF 우회)
            if request_count > 0 and request_count % 10 == 0:
                print("  → 컨텍스트 갱신 중...")
                await context.close()
                context, page = await new_context_page()
                await load_page_with_retry(page)
                api_headers = await get_api_headers(page)
                print(f"  → 갱신 완료. 헤더: {list(api_headers.keys())}")

            try:
                record = await calculate_premium(
                    page, gender_code, age, plan_name,
                    ins_term, pay_term, amt,
                    api_headers
                )
                request_count += 1

                if record:
                    all_records.append(record)
                    done_keys.add(key)
                    print(f"[{count}/{total_combos}] {gender_name} {age}세 {plan_name} {ins_term}년만기 {pay_term}년납 {amt}만원 → {record['monthly_premium']}원")
                else:
                    print(f"[{count}/{total_combos}] 실패 - {gender_name} {age}세 {plan_name} {ins_term}년만기 {pay_term}년납 {amt}만원")

            except Exception as e:
                print(f"[{count}/{total_combos}] 오류 - {gender_name} {age}세 {plan_name}: {e}")
                if "network" in str(e).lower() or "timeout" in str(e).lower():
                    await asyncio.sleep(30)
                    await load_page_with_retry(page)
                    api_headers = await get_api_headers(page)

            # 중간 저장
            if len(all_records) % 20 == 0 and all_records:
                save_csv(all_records, OUTPUT_FILE)
                print(f"  → 중간 저장 ({len(all_records)}개)")

            await asyncio.sleep(random.uniform(8, 15))

        await context.close()
        await browser.close()

    save_csv(all_records, OUTPUT_FILE)
    print(f"\n완료. 총 {len(all_records)}개 저장 → {OUTPUT_FILE}")


if __name__ == "__main__":
    asyncio.run(main())
