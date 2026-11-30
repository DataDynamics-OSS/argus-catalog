/**
 * 매뉴얼 화면 캡처 — 사용자 포털(/portal). 일반 사용자 화면과 데이터 소유자의 "내 데이터 관리"(TODO-UI-028).
 *
 * 실행 (저장소 루트에서):
 *   PLAYWRIGHT_DIR=... CHROMIUM_PATH=... node docs/tools/screenshots/portal.mjs
 *   ONLY=home,my-requests   일부만 다시 찍기
 *
 * 사람
 *   김민지(mjkim, 일반 사용자) — 데이터를 찾고 이용 신청 · 제공 요청 · 오류 신고를 한다. sakila.film 의 소유자이기도 하다.
 *   박지영(jypark, 일반 사용자) — 이용 신청 한 건.
 *   오태경(tkoh, 일반 사용자) — sakila.payment 의 업무 소유자. 이용 신청 결재(결재선 "데이터 소유자" 단계 후보는 업무 소유자) ·
 *     이행, 변경 요청 결재자. "내 데이터 관리" 화면은 이 사람으로 찍는다.
 *
 * 만드는 상황(이미 있으면 다시 쓴다 — 데이터셋 · 신청자 · 제목으로 찾는다)
 *   이용 신청  mjkim → sakila.payment   tkoh 승인 · 이행 완료 → 보유 이용 권한, 승인 알림
 *             mjkim → sakila.customer  결재중(CONFIDENTIAL, 소유자 → 스튜어드 → 관리자 3단계)
 *             jypark → sakila.payment  결재중(tkoh 차례)
 *   데이터 제공 요청  mjkim "매장별 월간 대여 매출 집계"
 *   오류 신고  mjkim → sakila.payment(소유자 tkoh) "결제 금액이 0원인 행이 있습니다"
 *   변경 요청  mjkim → sakila.film "자막 언어 컬럼 추가", 결재자 tkoh(결재중)
 *   관심 데이터  mjkim — sakila.rental, rental-service API, argus.ml.film_recommender 모델
 */
import { open, goto, settle, shot, apiToken, api, UI } from './lib.mjs';

const AREA = 'portal';
const sleep = ms => new Promise(r => setTimeout(r, ms));

const DS = { film: 1, customer: 3, rental: 4, payment: 5 };
const tok = { admin: await apiToken(), mjkim: await apiToken('mjkim', 'mjkim'), jypark: await apiToken('jypark', 'jypark'), tkoh: await apiToken('tkoh', 'tkoh') };

// ───────────────────────── 상황 만들기 ─────────────────────────

const LIVE = new Set(['SUBMITTED', 'APPROVING', 'APPROVED']);

async function myRequest(user, datasetId) {
  const list = await api(tok[user], 'GET', '/access/requests');
  return list.filter(r => r.dataset_id === datasetId && LIVE.has(r.status)).sort((a, b) => b.id - a.id)[0] ?? null;
}

async function ensureRequest(user, datasetId, body) {
  const found = await myRequest(user, datasetId);
  if (found) return found;
  return api(tok[user], 'POST', '/access/requests', { dataset_id: datasetId, ...body });
}

async function waitRequest(user, id, pred) {
  for (let i = 0; i < 60; i++) {
    const r = await api(tok[user], 'GET', `/access/requests/${id}`);
    if (pred(r)) return r;
    await sleep(1000);
  }
  throw new Error(`access request ${id} did not reach expected state`);
}

// 1) mjkim → sakila.payment : 승인 · 이행 완료
let pay = await ensureRequest('mjkim', DS.payment, {
  access_level: 'READ', usage: 'ANALYSIS', consumer_system: '사내 BI(Superset)',
  purpose: '월별 결제 수단별 매출 추이를 분석해 프로모션 효과를 비교하려고 합니다.',
});
if (pay.status !== 'APPROVED') {
  await waitRequest('mjkim', pay.id, r => r.status === 'APPROVING');
  await api(tok.tkoh, 'POST', `/access/requests/${pay.id}/decision`, { decision: 'APPROVED', comment: '분석 목적 확인, 승인합니다.' });
  pay = await waitRequest('mjkim', pay.id, r => r.status === 'APPROVED');
}
const queue = await api(tok.tkoh, 'GET', '/access/managed-grants?view=queue');
for (const g of queue.filter(g => g.grantee === 'mjkim' && g.dataset_id === DS.payment && g.status === 'PENDING_FULFILLMENT')) {
  await api(tok.tkoh, 'POST', `/access/grants/${g.id}/fulfill`, { note: 'Trino 역할 bi_reader 에 SELECT 권한 부여' });
}

// 2) mjkim → sakila.customer : 결재중(3단계)
const cust = await ensureRequest('mjkim', DS.customer, {
  access_level: 'READ', usage: 'ANALYSIS', consumer_system: '사내 BI(Superset)',
  purpose: '지역별 고객 분포와 재방문율을 분석해 매장 운영 시간 조정안을 만들려고 합니다.',
});
await waitRequest('mjkim', cust.id, r => r.status === 'APPROVING');

// 3) jypark → sakila.payment : 결재중
const jy = await ensureRequest('jypark', DS.payment, {
  access_level: 'READ', usage: 'ML_TRAINING', consumer_system: '수율 예측 노트북(JupyterHub)',
  purpose: '결제 이력을 학습 데이터로 써서 연체 위험 예측 모델을 시험하려고 합니다.',
});
await waitRequest('jypark', jy.id, r => r.status === 'APPROVING');

// 4) 데이터 제공 요청
const REQ_TITLE = '매장별 월간 대여 매출 집계';
const mine = await api(tok.mjkim, 'GET', '/support/requests?scope=mine&page_size=50');
if (!mine.items.some(r => r.title === REQ_TITLE)) {
  await api(tok.mjkim, 'POST', '/support/requests', {
    req_type: 'NEW', title: REQ_TITLE, purpose: 'ANALYSIS', owner_dept: '데이터플랫폼팀',
    content: '<p>매장(store)별 · 월별 대여 건수와 매출 합계를 담은 집계 테이블이 필요합니다. 지금은 rental · payment 를 매번 조인하고 있어 대시보드가 느립니다.</p>',
  });
}

// 5) 오류 신고 — sakila.payment(소유자 tkoh)
const REPORT = '결제 금액이 0원인 행이 있습니다';
const comments = await api(tok.mjkim, 'GET', `/comments?entity_type=dataset&entity_id=${DS.payment}&page_size=50`);
if (!(comments.items ?? comments).some(c => (c.content_plain ?? '').includes(REPORT))) {
  await api(tok.mjkim, 'POST', '/comments', {
    entity_type: 'dataset', entity_id: String(DS.payment), category: 'bug',
    content: `<p>${REPORT}. 2005년 8월분에 amount 가 0.00 인 결제가 20여 건 있어 월 매출이 낮게 집계됩니다.</p>`,
    content_plain: `${REPORT}. 2005년 8월분에 amount 가 0.00 인 결제가 20여 건 있어 월 매출이 낮게 집계됩니다.`,
  });
}

// 6) 변경 요청 — mjkim(sakila.film 소유자) → 결재자 tkoh
const CR_TITLE = '자막 언어 컬럼 추가';
const crs = await api(tok.admin, 'GET', '/changes');
let cr = crs.filter(c => c.title === CR_TITLE && ['DRAFT', 'SUBMITTED', 'APPROVING'].includes(c.status)).sort((a, b) => b.id - a.id)[0];
if (!cr) {
  cr = await api(tok.mjkim, 'POST', '/changes', {
    title: CR_TITLE, dataset_id: DS.film, change_type: 'NON_BREAKING', priority: 'NORMAL',
    description: '<p>해외 고객용 자막 제공 여부를 보여 주기 위해 <strong>subtitle_language</strong> 컬럼을 추가합니다. 기존 조회 쿼리에는 영향이 없습니다.</p>',
    rollback_plan: 'subtitle_language 컬럼을 삭제합니다.',
    business_justification: '해외 고객 대상 콘텐츠 안내',
    schema_after: JSON.stringify({ fields: [{ field_path: 'subtitle_language', field_type: 'VARCHAR(40)', nullable: 'true' }] }),
    approval_chain: [{ step_order: 1, approver: 'tkoh' }],
  });
}
if (cr.status === 'DRAFT') await api(tok.mjkim, 'POST', `/changes/${cr.id}/submit`, ['IN_APP']);
for (let i = 0; i < 60; i++) {
  const inbox = await api(tok.tkoh, 'GET', '/changes/inbox');
  if (inbox.some(c => c.id === cr.id)) break;
  await sleep(1000);
}

// 7) 관심 데이터
for (const [type, key] of [['dataset', String(DS.rental)], ['api', 'rental-service'], ['model', 'argus.ml.film_recommender']]) {
  await api(tok.mjkim, 'PUT', `/hub/me/favorites/${type}/${encodeURIComponent(key)}`).catch(e => console.warn(`favorite ${type}/${key}: ${e.message}`));
}

// ───────────────────────── 캡처 ─────────────────────────

/** 한 사용자로 로그인해 화면들을 찍는다. */
async function as(user, password, fn) {
  const { browser, page } = await open(user, password);
  try { await fn(page); } finally { await browser.close(); }
}

const full = { fullPage: true };

await as('mjkim', 'mjkim', async page => {
  // 일반 사용자는 로그인하면 포털 홈으로 온다
  await goto(page, '/portal');
  await shot(page, `${AREA}/home`);
  await shot(page, `${AREA}/home-full`, full);

  // 가로 메뉴 — 하위 메뉴 펼침
  await page.getByRole('link', { name: '데이터 찾기' }).first().hover();
  await settle(page, 400);
  await shot(page, `${AREA}/megamenu`);

  // 데이터 찾기
  await goto(page, '/portal/datasets?q=대여');
  await shot(page, `${AREA}/datasets`);
  await goto(page, `/portal/datasets/${DS.rental}`);
  await shot(page, `${AREA}/dataset-detail`);
  await goto(page, '/portal/categories');
  await shot(page, `${AREA}/categories`);
  await goto(page, '/portal/apis');
  await shot(page, `${AREA}/apis`);
  await goto(page, '/portal/apis/rental-service');
  await shot(page, `${AREA}/api-detail`);
  await goto(page, '/portal/glossary');
  await shot(page, `${AREA}/glossary`);

  // AI 모델 · 에이전트
  await goto(page, '/portal/ai');
  await shot(page, `${AREA}/ai`);
  await goto(page, `/portal/models/${encodeURIComponent('argus.ml.film_recommender')}`);
  await shot(page, `${AREA}/model-detail`);

  // 데이터 요청 지원센터
  await goto(page, '/portal/requests?tab=provide');
  await shot(page, `${AREA}/request-center`);
  await goto(page, `/portal/requests/new?dataset=${DS.rental}`);
  await shot(page, `${AREA}/access-request-form`, full);

  // 마이페이지
  await goto(page, '/portal/my');
  await shot(page, `${AREA}/my-home`);
  await goto(page, '/portal/my/requests');
  await shot(page, `${AREA}/my-requests`);
  await goto(page, `/portal/my/requests/${cust.id}`);
  await shot(page, `${AREA}/my-request-detail`, full);
  await goto(page, '/portal/my/grants');
  await shot(page, `${AREA}/my-grants`);
  await goto(page, '/portal/my/favorites');
  await shot(page, `${AREA}/my-favorites`);
  await goto(page, '/portal/my/notifications');
  await shot(page, `${AREA}/my-notifications`);
  await goto(page, '/portal/my/tickets');
  await shot(page, `${AREA}/my-tickets`);

  // 정보공유 · 이용안내
  await goto(page, '/portal/notices');
  await shot(page, `${AREA}/notices`);
  const firstNotice = page.locator('a[href^="/portal/notices/"]').first();
  if (await firstNotice.count()) {
    await firstNotice.click();
    await settle(page);
    await shot(page, `${AREA}/notice-detail`);
  }
  await goto(page, '/portal/use-cases');
  await shot(page, `${AREA}/use-cases`);
  await goto(page, '/portal/faq');
  await shot(page, `${AREA}/faq`);
  await goto(page, '/portal/guide');
  await shot(page, `${AREA}/guide`);
});

// 데이터 소유자 · 결재자 화면(tkoh)
await as('tkoh', 'tkoh', async page => {
  await goto(page, '/portal/my/data');
  await shot(page, `${AREA}/my-data-home`, full);
  await goto(page, '/portal/my/data?tab=requests');
  await shot(page, `${AREA}/my-data-requests`);
  await goto(page, '/portal/my/data?tab=changes');
  const expand = page.getByRole('button', { name: /내용/ }).first();
  if (await expand.count()) {
    await expand.click();
    await settle(page, 400);
  }
  await shot(page, `${AREA}/my-data-changes`);
  await goto(page, '/portal/my/data?tab=tickets');
  await shot(page, `${AREA}/my-data-tickets`);
  await goto(page, '/portal/my/data?tab=holders');
  await shot(page, `${AREA}/my-data-holders`);
});

console.log(`done — ${UI}`);
