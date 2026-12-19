/* 엔진 테스트 — 진짜 Claude 대신 가짜 sample 로 조사→작성→점검→보완 흐름을 확인한다.
   실행: node --test tests/ */
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');
const { ATC } = require('./load.js');
const E = ATC.engine;

const spec = (n) => JSON.parse(fs.readFileSync(path.join(__dirname, 'specs', n), 'utf8'));
const GOOD = { ppt: spec('onboarding.ppt.json'), word: spec('semis.word.json'), excel: spec('budget.excel.json') };

/* 프롬프트 내용으로 어떤 단계인지 알아내 정해진 답을 준다 */
function fake(answers) {
  const calls = [];
  const kindOf = (p) => /PowerPoint spec \(JSON\)/.test(p) ? 'ppt' : /Excel spec \(JSON\)/.test(p) ? 'excel' : 'word';
  const sample = async (prompt, opts) => {
    calls.push({ stage: 'research', prompt, opts });
    if (answers.research instanceof Error || (answers.research && answers.research.code)) throw answers.research;
    return answers.research || { text: '조사 없음', sources: [] };
  };
  sample.json = async (prompt, opts) => {
    const kind = kindOf(prompt);
    const stage = /^Fix this /.test(prompt) ? 'repair' : 'author';
    calls.push({ stage, kind, prompt, opts });
    const a = answers[stage + ':' + kind];
    const v = typeof a === 'function' ? a(prompt, calls) : a;
    if (v && v.code) throw v;
    return v === undefined ? JSON.parse(JSON.stringify(GOOD[kind])) : JSON.parse(JSON.stringify(v));
  };
  return { sample, calls };
}

const isZip = (b) => b && b[0] === 0x50 && b[1] === 0x4b;

test('좋은 답이면 보완 없이 세 파일이 나온다', async () => {
  const { sample, calls } = fake({});
  const out = await E.run({ prompt: '신입사원 온보딩 자료', kinds: ['ppt', 'word', 'excel'], web: false }, sample);
  assert.strictEqual(out.files.length, 3);
  out.files.forEach((f) => { assert.ok(isZip(f.bytes), f.kind); assert.deepStrictEqual(f.problems, []); assert.ok(f.name.endsWith('.' + E.KINDS[f.kind].ext)); });
  assert.strictEqual(calls.length, 3);
  assert.ok(calls.every((c) => c.stage === 'author' && c.opts.modelTier === 'complex'));
});

test('빈칸(__)이 있으면 잡아내고 한 번 고친다', async () => {
  const bad = JSON.parse(JSON.stringify(GOOD.ppt));
  bad.slides[0].bullets = ['범위: __', '원인: __'];
  const { sample, calls } = fake({ 'author:ppt': bad });
  const out = await E.run({ prompt: '온보딩 PPT', kinds: ['ppt'] }, sample);
  assert.deepStrictEqual(calls.map((c) => c.stage), ['author', 'repair']);
  assert.match(calls[1].prompt, /__/);
  assert.deepStrictEqual(out.files[0].problems, []);
});

test('보완 결과가 더 나쁘면 원래 것을 쓰고 문제를 그대로 알린다', async () => {
  const bad = JSON.parse(JSON.stringify(GOOD.ppt));
  bad.slides[1].title = '';
  const { sample } = fake({ 'author:ppt': bad, 'repair:ppt': { slides: [] } });
  const out = await E.run({ prompt: '온보딩 PPT', kinds: ['ppt'] }, sample);
  assert.strictEqual(out.files[0].problems.length, 1);
  assert.match(out.files[0].problems[0], /제목이 없습니다/);
  assert.ok(isZip(out.files[0].bytes));
});

test('장수 요청을 확인한다(표지·목차·마무리 포함)', async () => {
  const n = GOOD.ppt.slides.length + 2 + (GOOD.ppt.toc && GOOD.ppt.toc.length ? 1 : 0);
  assert.deepStrictEqual(E.check('ppt', GOOD.ppt, { prompt: n + '장짜리 PPT' }), []);
  const p = E.check('ppt', GOOD.ppt, { prompt: (n + 3) + '장짜리 PPT' });
  assert.strictEqual(p.length, 1);
  assert.match(p[0], new RegExp('요청은 ' + (n + 3) + '장'));
});

test('엑셀: 틀린 수식과 빠진 요청 함수를 잡는다', () => {
  const s = { title: 't', sheets: [{ name: 'A', cells: { A1: 1, A2: '=SUMM(A1)', A3: '=A1/0', A4: '=Q!A1' } }] };
  const prep = ATC.xlsxGrid.prepare(s);
  const p = E.check('excel', s, { prompt: 'XLOOKUP 으로 표 만들어줘' }, prep);
  const all = p.join('\n');
  assert.match(all, /SUMM/);
  assert.match(all, /#DIV\/0!/);
  assert.match(all, /A4/);
  assert.match(all, /XLOOKUP/);
});

test('엑셀: 피벗 필드 이름이 틀리면 알린다', () => {
  const s = { sheets: [{ name: 'D', ranges: [{ at: 'A1', rows: [['지역', '매출'], ['서울', 1], ['부산', 2]] }] },
    { name: 'P', pivots: [{ source: 'D!A1:B3', rows: ['지역명'], values: [{ field: '매출', fn: 'sum' }], at: 'A1' }] }] };
  const p = E.check('excel', s, { prompt: '피벗' }, ATC.xlsxGrid.prepare(s));
  assert.match(p.join('\n'), /지역명/);
});

test('엑셀: 피벗은 집계값을 칸에 쓰고 피벗 파트를 만든다', () => {
  const s = { sheets: [{ name: 'D', ranges: [{ at: 'A1', rows: [['지역', '매출'], ['서울', 1], ['부산', 2], ['서울', 4]] }] },
    { name: 'P', pivots: [{ source: 'D!A1:B4', rows: ['지역'], values: ['매출'], at: 'B2' }] }] };
  const prep = ATC.xlsxGrid.prepare(s);
  assert.strictEqual(prep.issues.filter((x) => x.level === 'error').length, 0);
  assert.strictEqual(prep.pivots.length, 1);
  /* cellValue 는 0부터 센다: B2 머리글, B3 부산, B4 서울, B5 총합계 */
  assert.strictEqual(prep.book.cellValue('P', 2, 1), '부산');
  assert.strictEqual(prep.book.cellValue('P', 3, 2), 5);   /* 서울 1+4 */
  assert.strictEqual(prep.book.cellValue('P', 4, 2), 7);   /* 총합계 */
  const f = E.render('excel', s, { prep });
  assert.ok(Buffer.from(f.bytes).includes(Buffer.from('xl/pivotTables/pivotTable1.xml')));
});

test('웹 조사: http 출처만 남기고 조사 내용을 작성 프롬프트에 넣는다', async () => {
  const { sample, calls } = fake({ research: { text: '1. WSTS 2026 시장 1조 달러 [1]', sources: [{ url: 'https://wsts.org/x', title: 'WSTS' }, { url: 'javascript:alert(1)', title: 'x' }] } });
  const out = await E.run({ prompt: '반도체 보고서', kinds: ['word'], web: true }, sample);
  assert.strictEqual(calls[0].stage, 'research');
  assert.strictEqual(calls[0].opts.webSearch, true);
  assert.deepStrictEqual(out.sources.map((s) => s.url), ['https://wsts.org/x']);
  assert.match(calls[1].prompt, /WSTS 2026 시장/);
});

test('웹 조사가 실패하면 조사 없이 계속하고, 권한 거절이면 멈춘다', async () => {
  const steps = [];
  const a = fake({ research: { code: 'unavailable', message: 'x' } });
  const out = await E.run({ prompt: '보고서', kinds: ['word'], web: true }, a.sample, (s) => steps.push(s));
  assert.ok(isZip(out.files[0].bytes));
  assert.ok(steps.some((s) => s.warn && /조사 없이/.test(s.text)));
  const b = fake({ research: { code: 'not_granted', message: 'no' } });
  await assert.rejects(E.run({ prompt: '보고서', kinds: ['word'], web: true }, b.sample), (e) => e.code === 'not_granted');
});

test('답이 잘리면(invalid_json) 한 번만 더 짧게 요청한다', async () => {
  let n = 0;
  const { sample, calls } = fake({ 'author:word': () => (++n === 1 ? { code: 'invalid_json', message: 'cut' } : GOOD.word) });
  const out = await E.run({ prompt: '보고서', kinds: ['word'] }, sample);
  assert.strictEqual(calls.length, 2);
  assert.match(calls[1].prompt, /cut off/);
  assert.ok(isZip(out.files[0].bytes));
});

test('한 문서가 실패해도 다른 문서는 나온다', async () => {
  const { sample } = fake({ 'author:word': { code: 'rate_limited', message: 'slow down' } });
  const out = await E.run({ prompt: '보고서', kinds: ['ppt', 'word'] }, sample);
  assert.ok(isZip(out.files[0].bytes));
  assert.ok(!out.files[1].bytes);
  assert.match(out.files[1].error, /한도/);
});

test('JSON 이 아닌 답은 보완을 거치고, 그래도 안 되면 그 문서만 실패한다', async () => {
  const { sample, calls } = fake({ 'author:ppt': [1, 2], 'repair:ppt': GOOD.ppt });
  const out = await E.run({ prompt: 'PPT', kinds: ['ppt'] }, sample);
  assert.deepStrictEqual(calls.map((c) => c.stage), ['author', 'repair']);
  assert.deepStrictEqual(out.files[0].problems, []);
});

test('중지하면 전체가 멈춘다', async () => {
  const { sample } = fake({ 'author:ppt': { code: 'cancelled', message: 'stop' } });
  await assert.rejects(E.run({ prompt: 'PPT', kinds: ['ppt', 'word'] }, sample), (e) => e.code === 'cancelled');
});

test('입력이 비면 거절한다', async () => {
  const { sample } = fake({});
  await assert.rejects(E.run({ prompt: '  ', kinds: ['ppt'] }, sample), /적어 주세요/);
  await assert.rejects(E.run({ prompt: 'x', kinds: [] }, sample), /고르세요/);
});

test('첨부 표는 T1 로 넘어가고 엑셀 ranges 의 table 로 통째로 들어간다', async () => {
  const att = E.attachments([{ name: 'sales.csv', headers: ['월', '매출'], rows: [['1월', 10], ['2월', 20]] }], []);
  assert.strictEqual(att.tables[0].id, 'T1');
  assert.match(att.text, /T1/);
  const s = { title: 't', sheets: [{ name: 'D', ranges: [{ at: 'A3', table: 'T1' }], cells: { D3: '=SUM(B4:B5)' } }] };
  const { sample } = fake({ 'author:excel': s });
  const out = await E.run({ prompt: '첨부 매출 정리', kinds: ['excel'], tables: [{ name: 'sales.csv', headers: ['월', '매출'], rows: [['1월', 10], ['2월', 20]] }] }, sample);
  assert.deepStrictEqual(out.files[0].problems, []);
  assert.strictEqual(out.files[0].spec.sheets[0].ranges[0].rows.length, 3);
});

test('요청 함수 찾기: 대문자 이름이나 "이름(" 만 함수로 본다', () => {
  assert.deepStrictEqual(E.wants('XLOOKUP, SUMIFS, RANK.EQ 로 10장').functions, ['XLOOKUP', 'SUMIFS', 'RANK.EQ']);
  assert.deepStrictEqual(E.wants('make a report with date and count').functions, []);
  assert.deepStrictEqual(E.wants('if 함수랑 vlookup( 써줘').functions, ['IF', 'VLOOKUP']);
});

test('중지 신호가 오면 Claude 가 답을 돌려줘도 멈춘다', async () => {
  const ac = new AbortController();
  const { sample } = fake({ 'author:ppt': () => { ac.abort(); return GOOD.ppt; } });
  await assert.rejects(E.run({ prompt: 'PPT', kinds: ['ppt'], signal: ac.signal }, sample), (e) => e.code === 'cancelled');
});
