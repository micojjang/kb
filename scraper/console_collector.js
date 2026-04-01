/**
 * KB 딱좋은 e-건강보험 보험료 수집기 (Chrome DevTools Console 버전)
 *
 * 사용법:
 *   1. Chrome에서 https://www.kblife.co.kr/insurance-product/productDetails.do?linkCd=ON_PD_YT_01&productType=5 열기
 *   2. F12 → Console 탭
 *   3. 이 스크립트 전체 복사 → 콘솔에 붙여넣기 → Enter
 *   4. 수집 완료 시 CSV 자동 다운로드, 100개마다 중간 자동 다운로드
 *
 * 중단 후 재시작:
 *   - 페이지 새로고침 없이 그냥 스크립트 다시 붙여넣기
 *   - localStorage에 저장된 기존 데이터는 자동으로 이어서 수집
 *
 * 수집 범위 조정:
 *   - AGE_START / AGE_END 변수 수정 (예: 특정 나이대만 수집)
 */

(function() {

// ── 설정 ──────────────────────────────────────────────────────────────────────
const PRODUCT_CODE = "331600104";
const API_CALC    = "/api/insuranceplan/premium-calculate";
const API_PLAN    = "/api/insuranceplan/insuranceplans";

const AGE_START = 20;  // 수집 시작 나이 (포함)
const AGE_END   = 64;  // 수집 끝 나이 (포함)

const DELAY_MIN = 14000;  // API 호출 간 최소 딜레이(ms)
const DELAY_MAX = 20000;  // API 호출 간 최대 딜레이(ms)

const GENDERS = [{ code: "1", label: "남" }, { code: "2", label: "여" }];
const PLANS   = ["든든", "실속", "뇌심", "입원"];
const TERM_COMBOS = [
  { ins: "10", pay: "10" },
  { ins: "20", pay: "20" },
  { ins: "30", pay: "30" },
];
const AMOUNTS = [10000000, 20000000];

const STORAGE_KEY = "kb_yt01_collected";

// ── 유틸 ──────────────────────────────────────────────────────────────────────
function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }

function ageToBirthday(age) {
  return `${new Date().getFullYear() - age}0101`;
}

function makeKey(gender, age, plan, ins, pay, amount) {
  return `${gender}|${age}|${plan}|${ins}|${pay}|${amount / 10000}`;
}

// ── localStorage 저장/로드 ───────────────────────────────────────────────────
function loadCollected() {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]");
  } catch { return []; }
}

function saveCollected(records) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(records));
}

// ── API 호출 ──────────────────────────────────────────────────────────────────
async function calcPremium(genderCode, age, planName, insTerm, payTerm, amount) {
  const payload = {
    productCode: PRODUCT_CODE,
    productCode2: "",
    birthday: ageToBirthday(age),
    genderCode,
    isVariable: false,
    isAnnuity: false,
    pcOnline: true,
    keywords: [],
    prmumCalMthdTpCd: "1",
    prodCrncCd: "410",
    grade: "",
    planName,
    isReCal: "true",
    entryAmount: amount,
    paymentMethod: "3",
    insuranceTerm: insTerm,
    insuranceTermType: "1",
    paymentTerm: payTerm,
    paymentTermType: "1",
    annuityStartAge: null,
    annuityGuaranteeTerm: null,
  };

  const res = await fetch(API_CALC, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });

  if (!res.ok) throw new Error(`calc API ${res.status}`);
  return res.json();
}

async function getPlanDetail(planId) {
  const res = await fetch(`${API_PLAN}/${planId}`);
  if (!res.ok) throw new Error(`plan API ${res.status}`);
  return res.json();
}

// ── CSV 다운로드 ───────────────────────────────────────────────────────────────
function downloadCSV() {
  const records = loadCollected();
  if (!records.length) { console.log("수집된 데이터 없음"); return; }

  const headers = Object.keys(records[0]);
  const rows = [headers.join(","), ...records.map(r =>
    headers.map(h => JSON.stringify(r[h] ?? "")).join(",")
  )];
  const blob = new Blob(["\uFEFF" + rows.join("\n")], { type: "text/csv;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `kb_health_yt01_premiums_${Date.now()}.csv`;
  a.click();
  console.log(`✅ ${records.length}개 CSV 다운로드 완료`);
}

// 전역 유틸 함수 노출
window.downloadCSV = downloadCSV;
window.showStats = function() {
  const records = loadCollected();
  const genderCounts = {};
  records.forEach(r => { genderCounts[r.gender] = (genderCounts[r.gender] || 0) + 1; });
  console.log(`📊 총 ${records.length}개 수집 | 성별별:`, genderCounts);
};
window.clearStorage = function() {
  localStorage.removeItem(STORAGE_KEY);
  console.log("🗑️ localStorage 초기화 완료");
};

// ── 메인 수집 ─────────────────────────────────────────────────────────────────
(async function collect() {
  const allRecords = loadCollected();
  const doneKeys = new Set(allRecords.map(r =>
    makeKey(r.gender, r.age, r.plan_name, r.insurance_term, r.payment_term, r.entry_amount_만 * 10000)
  ));

  // 전체 조합 생성
  const combos = [];
  for (const g of GENDERS)
    for (let age = AGE_START; age <= AGE_END; age++)
      for (const plan of PLANS)
        for (const { ins, pay } of TERM_COMBOS)
          for (const amt of AMOUNTS)
            combos.push({ g, age, plan, ins, pay, amt });

  const todo = combos.filter(c =>
    !doneKeys.has(makeKey(c.g.label, c.age, c.plan, c.ins, c.pay, c.amt))
  );

  const avgDelay = (DELAY_MIN + DELAY_MAX) / 2;
  console.log(`📋 전체 ${combos.length}개 | 완료 ${doneKeys.size}개 | 남은 ${todo.length}개`);
  console.log(`⏱️  예상 소요: 약 ${Math.ceil(todo.length * avgDelay / 60000)}분`);
  console.log(`💡 중단하려면 window._stopCollect = true 입력\n`);

  window._stopCollect = false;
  let successCount = 0;
  let failCount = 0;

  for (let i = 0; i < todo.length; i++) {
    if (window._stopCollect) {
      console.log(`⏹️  수동 중단. 현재까지 ${allRecords.length}개 저장됨.`);
      break;
    }

    const { g, age, plan, ins, pay, amt } = todo[i];
    const label = `[${i + 1}/${todo.length}] ${g.label} ${age}세 ${plan} ${ins}년만기 ${pay}년납 ${amt / 10000}만`;

    try {
      const calcResult = await calcPremium(g.code, age, plan, ins, pay, amt);
      const planIds = calcResult?.results || [];

      if (!planIds.length) {
        console.log(`${label} → ✗ 결과 없음`);
        failCount++;
      } else {
        let found = false;
        for (const pid of planIds) {
          await sleep(2000);
          const detail = await getPlanDetail(pid);
          if (detail?.premium != null) {
            const record = {
              product_name: detail.productShortName || "KB 딱좋은 e-건강보험(갱신형)",
              plan_name: plan,
              gender: g.label,
              age,
              insurance_term: ins,
              payment_term: pay,
              entry_amount_만: amt / 10000,
              monthly_premium: detail.premium,
              insurance_age: detail.insuranceAge || "",
              plan_id: pid,
            };
            allRecords.push(record);
            doneKeys.add(makeKey(g.label, age, plan, ins, pay, amt));
            console.log(`${label} → ✅ ${detail.premium.toLocaleString()}원`);
            found = true;
            successCount++;
            break;
          }
        }
        if (!found) {
          console.log(`${label} → ✗ 보험료 없음`);
          failCount++;
        }
      }
    } catch (e) {
      console.warn(`${label} → ⚠️ 오류: ${e.message}`);
      failCount++;
      await sleep(3000);
    }

    // 10개마다 localStorage 저장
    if ((successCount + failCount) % 10 === 0) {
      saveCollected(allRecords);
      console.log(`  💾 중간 저장: ${allRecords.length}개`);
    }
    // 100개마다 CSV 자동 다운로드 (중간 백업)
    if (successCount > 0 && successCount % 100 === 0) {
      downloadCSV();
    }

    await sleep(DELAY_MIN + Math.random() * (DELAY_MAX - DELAY_MIN));
  }

  saveCollected(allRecords);
  console.log(`\n✅ 수집 완료! 총 ${allRecords.length}개 (성공 ${successCount}, 실패 ${failCount})`);
  downloadCSV();
})();

})(); // 외부 IIFE 종료 — 재붙여넣기 시 const 재선언 오류 방지
