/* 문서 만들기 — 화면
   요청 → ATC.engine.run(조사·작성·점검·보완) → 파일 카드와 내려받기.
   Claude 호출은 claude.use("sample"), 저장은 claude.use("downloads") 로만 한다. */
{
  const $ = (id) => document.getElementById(id);
  const E = ATC.engine;
  const KIND_IDS = ['ppt', 'word', 'excel'];
  const EXAMPLES = [
    '2026년 반도체 시장 동향과 삼성전자·SK하이닉스 실적 비교 보고서를 PPT 10장과 워드로',
    '마케팅 예산표 엑셀: 광고·행사·콘텐츠 제작, 총 5천만 원, 월별 집행 계획과 항목별 피벗·차트 포함',
    '신입사원 온보딩 교육 자료 PPT 8장: 첫 주 일정, 회사 제도, 업무 도구, 자주 묻는 질문'
  ];
  const CHECKED = {
    ppt: '빈칸, 슬라이드 제목, 차트 값 개수, 요청한 장수를 프로그램이 확인했습니다.',
    word: '빈칸과 내용 없는 장을 프로그램이 확인했습니다.',
    excel: '빈칸, 모든 수식의 계산 오류, 요청한 함수, 피벗 필드를 프로그램이 확인했습니다.'
  };
  const ERR = {
    not_granted: 'Claude 사용을 허락해야 만들 수 있습니다. 다시 누르고 허락해 주세요.',
    sampling_disabled: '이 보기에서는 Claude를 부를 수 없습니다. claude.ai에서 열어 주세요.',
    rate_limited: 'Claude 사용 한도에 걸렸습니다. 잠시 뒤 다시 눌러 주세요.',
    cancelled: '중지했습니다.'
  };

  let sample = null, downloads = null, inClaude = !!(window.claude && window.claude.use);
  let busy = null, kindsTouched = false;
  const att = [];   // { name, tables?:[], text? }

  /* ---------------------------------------------------------------- 예시 */
  $('ex').innerHTML = EXAMPLES.map((t, i) => `<button type="button" data-i="${i}">${esc(t)}</button>`).join('');
  $('ex').addEventListener('click', (e) => {
    const b = e.target.closest('button'); if (!b) return;
    $('prompt').value = EXAMPLES[b.dataset.i];
    $('prompt').dispatchEvent(new Event('input', { bubbles: true }));
    $('prompt').focus();
  });

  /* ---------------------------------------------------------------- 디자인 팩 */
  /* 실제 회사·기관 이름이 붙은 팩은 화면에서 중립적인 이름으로 보여 준다(디자인은 그대로) */
  const NEUTRAL = {
    'ppt-mckinsey-ghost-deck': '고스트 덱 프레임워크', 'ppt-bcg-exhibit-deck': '익스히빗 덱', 'ppt-bain-results-deck': '리절츠 덱',
    'ppt-goldman-ir-deck': '네이비 골드 IR 덱', 'ppt-samsung-ir-restrained': '절제된 분기 IR', 'ppt-skt-interactive-ai-pyramid': '인터랙티브 AI 피라미드',
    'ppt-hyundai-cinematic-investor-day': '시네마틱 인베스터 데이', 'ppt-naver-integrated-report-award': '통합보고서 그린', 'ppt-kakao-friendly-card-news': '보수형 실적 IR',
    'ppt-motie-slogan-infographic': '정부 업무보고 슬로건', 'ppt-msit-ai-three-powers': '정부 업무계획 라이트', 'ppt-moef-fiscal-blue': '정부 합동 브리핑 블루',
    'ppt-mcst-k-culture': '문화 업무보고 라벤더', 'ppt-unikorea-peace-coexistence': '정부 업무계획 평화'
  };
  const packs = ATC.design.list().map((p) => NEUTRAL[p.id] ? Object.assign({}, p, { name: NEUTRAL[p.id], summary: String(p.summary || '').replace(/베인 /g, '') }) : p);
  const packOf = (id) => packs.find((p) => p.id === id);
  const hex = (h, d) => '#' + String(h || d).replace(/^#/, '');
  $('packs').innerHTML = packs.map((p) => {
    const c = p.palette || {};
    const bg = c.bgGrad && c.bgGrad.length ? `linear-gradient(135deg,${c.bgGrad.map((x) => hex(x)).join(',')})` : hex(c.bg, 'fff');
    return `<label class="pk" title="${esc(p.summary || p.name)}"><input type="radio" name="pack" id="p-${esc(p.id)}" value="${esc(p.id)}">` +
      `<span class="th" style="background:${bg}">` +
      `<i style="left:9%;top:16%;width:46%;height:9%;background:${hex(c.ink, '111')}"></i>` +
      `<i style="left:9%;top:31%;width:30%;height:4%;background:${hex(c.inkSoft, '777')}"></i>` +
      `<i style="left:9%;top:48%;width:38%;height:34%;background:${hex(c.surface, 'eee')};border:1px solid ${hex(c.border, 'ddd')}"></i>` +
      `<i style="left:52%;top:48%;width:39%;height:34%;background:${hex(c.accent, '06f')}"></i>` +
      `<i style="left:9%;top:39%;width:12%;height:3%;background:${hex(c.accent2 || c.accent, '06f')}"></i>` +
      `</span><span class="nm">${esc(p.name)}</span></label>`;
  }).join('');
  const defPack = ATC.design.defaultId();
  const defInput = document.getElementById('p-' + defPack) || $('packs').querySelector('input');
  if (defInput) defInput.checked = true;
  const packId = () => { const c = $('packs').querySelector('input:checked'); return c ? c.value : defPack; };
  const showPackName = () => { const p = packOf(packId()); $('dname').textContent = p ? p.name + (p.summary ? ' · ' + p.summary.split(/[—.]/)[0].trim() : '') : ''; };
  $('packs').addEventListener('change', showPackName);
  const slide = (d) => $('packs').scrollBy({ left: d * $('packs').clientWidth * 0.8, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
  $('prev').addEventListener('click', () => slide(-1));
  $('next').addEventListener('click', () => slide(1));
  showPackName();

  /* ---------------------------------------------------------------- 파일 종류 */
  const kinds = () => KIND_IDS.filter((k) => $('k-' + k).checked);
  const syncDesign = () => { $('design').hidden = !$('k-ppt').checked; };
  KIND_IDS.forEach((k) => $('k-' + k).addEventListener('change', (e) => { if (e.isTrusted) kindsTouched = true; syncDesign(); }));
  syncDesign();
  /* 요청에 파일 종류를 적으면 그대로 골라 둔다(직접 고른 뒤에는 건드리지 않는다) */
  $('prompt').addEventListener('input', () => {
    if (kindsTouched) return;
    const t = $('prompt').value;
    const hit = {
      ppt: /ppt|pptx|파워\s?포인트|프레젠테이션|발표\s?자료|슬라이드/i.test(t),
      word: /워드|word|docx/i.test(t),
      excel: /엑셀|excel|xlsx|스프레드시트/i.test(t)
    };
    if (!hit.ppt && !hit.word && !hit.excel) return;
    KIND_IDS.forEach((k) => { $('k-' + k).checked = hit[k]; });
    syncDesign();
  });

  /* ---------------------------------------------------------------- 첨부 */
  $('files').addEventListener('change', async (e) => {
    for (const f of e.target.files) {
      try { att.push(await readFile(f)); } catch (err) { note(f.name + ': ' + (err.message || err), true); }
    }
    e.target.value = '';
    drawAtt();
  });
  $('att').addEventListener('click', (e) => {
    const b = e.target.closest('button'); if (!b) return;
    att.splice(+b.dataset.i, 1); drawAtt();
  });
  function drawAtt() {
    $('att').innerHTML = att.map((a, i) => {
      const info = a.tables ? a.tables.map((t) => t.rows.length + '행').join(', ') : Math.round(a.text.length / 100) / 10 + '천 자';
      return `<li>${esc(a.name)} · ${esc(info)}<button type="button" data-i="${i}" aria-label="${esc(a.name)} 빼기">×</button></li>`;
    }).join('');
  }
  async function readFile(f) {
    const ext = (f.name.split('.').pop() || '').toLowerCase();
    if (f.size > 20 * 1024 * 1024) throw new Error('20MB보다 큰 파일은 넣을 수 없습니다');
    const buf = await f.arrayBuffer();
    if (ext === 'xlsx') {
      const tables = (await ATC.xlsxRead.readXlsx(buf)).filter((t) => t && t.headers && t.rows.length);
      if (!tables.length) throw new Error('읽을 표가 없습니다');
      return { name: f.name, tables: tables.map((t) => ({ name: f.name + ' · ' + t.name, headers: t.headers, rows: t.rows })) };
    }
    const text = decode(buf);
    if (ext === 'csv' || ext === 'tsv') {
      const rows = parseDelimited(text, ext === 'tsv' || (text.split('\t').length > text.split(',').length) ? '\t' : ',');
      if (rows.length < 2) throw new Error('머리글과 데이터 행이 필요합니다');
      return { name: f.name, tables: [{ name: f.name, headers: rows[0].map((h, i) => h.trim() || '열' + (i + 1)), rows: rows.slice(1) }] };
    }
    return { name: f.name, text };
  }
  function decode(buf) {
    try { return new TextDecoder('utf-8', { fatal: true }).decode(buf).replace(/^\uFEFF/, ''); }
    catch (e) { return new TextDecoder('euc-kr').decode(buf); }
  }
  function parseDelimited(text, sep) {
    const rows = []; let row = [], cell = '', q = false;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (q) {
        if (ch === '"') { if (text[i + 1] === '"') { cell += '"'; i++; } else q = false; }
        else cell += ch;
      } else if (ch === '"' && cell === '') q = true;
      else if (ch === sep) { row.push(cell); cell = ''; }
      else if (ch === '\n' || ch === '\r') {
        if (ch === '\r' && text[i + 1] === '\n') i++;
        row.push(cell); cell = '';
        if (row.some((v) => v.trim() !== '')) rows.push(row);
        row = [];
      } else cell += ch;
    }
    row.push(cell);
    if (row.some((v) => v.trim() !== '')) rows.push(row);
    return rows;
  }

  /* ---------------------------------------------------------------- Claude 연결 */
  function connect() {
    inClaude = true;
    note('Claude에 연결하는 중…');
    window.claude.use('sample').then(async (s) => {
      sample = s;
      if (!s) { note('이 보기에서는 Claude를 부를 수 없습니다. claude.ai에서 이 페이지를 열어 주세요.', true); $('make').disabled = true; return; }
      note('');
      try { const lim = await s.limits(); $('web-wrap').hidden = !(lim && lim.webSearch); } catch (e) { $('web-wrap').hidden = true; }
    });
    window.claude.use('downloads').then((d) => { downloads = d; });
  }
  if (inClaude) connect();
  else addEventListener('load', () => setTimeout(() => {
    if (window.claude && window.claude.use) return connect();
    note('이 화면은 claude.ai 안에서 열어야 Claude가 문서를 씁니다.', true);
    $('make').disabled = true;
  }, 1200));

  /* ---------------------------------------------------------------- 만들기 */
  $('f').addEventListener('submit', async (e) => {
    e.preventDefault();
    if (busy) return;
    const prompt = $('prompt').value.trim();
    if (!prompt) { note('무엇을 만들지 적어 주세요.', true); $('prompt').focus(); return; }
    if (!kinds().length) { note('만들 파일을 하나 이상 고르세요.', true); return; }
    if (!sample) { note('Claude에 아직 연결되지 않았습니다. 잠시 뒤 다시 눌러 주세요.', true); return; }

    busy = new AbortController();
    $('make').disabled = true; $('make').textContent = '만드는 중…'; $('stop').hidden = false;
    note('보통 1~4분 걸립니다. 이 창을 닫지 마세요.');
    $('out').hidden = true; $('work').hidden = false; $('steps').innerHTML = '';
    const steps = {};
    const web = !$('web-wrap').hidden && $('web').checked;
    if (web) stepUpdate(steps, { step: 'research', text: '웹에서 자료 찾기' }, true);
    kinds().forEach((k) => stepUpdate(steps, { step: k, text: E.KINDS[k].label + ' 기다리는 중' }, true));
    const t0 = Date.now();
    try {
      const res = await E.run({
        prompt, kinds: kinds(), web, packId: packId(), signal: busy.signal,
        tables: att.flatMap((a) => a.tables || []),
        texts: att.filter((a) => a.text).map((a) => ({ name: a.name, text: a.text }))
      }, sample, (ev) => stepUpdate(steps, ev));
      showResults(res);
      const ok = res.files.filter((f) => f.bytes).length;
      note(ok + '개 파일을 만들었습니다 (' + Math.round((Date.now() - t0) / 1000) + '초).');
      $('out').scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' });
    } catch (err) {
      note(ERR[err && err.code] || ('만들지 못했습니다: ' + ((err && err.message) || err)), true);
      Object.values(steps).forEach((li) => { if (li.classList.contains('run')) { li.className = 'warn'; } });
    } finally {
      busy = null;
      $('make').disabled = false; $('make').textContent = '만들기'; $('stop').hidden = true;
    }
  });
  $('stop').addEventListener('click', () => { if (busy) busy.abort(); });

  function stepUpdate(steps, ev, initial) {
    let li = steps[ev.step];
    if (!li) { li = document.createElement('li'); li.innerHTML = '<span></span><small></small>'; $('steps').appendChild(li); steps[ev.step] = li; li.dataset.t = Date.now(); }
    li.firstChild.textContent = ev.text;
    li.className = initial ? '' : ev.warn ? 'warn' : ev.done ? 'done' : 'run';
    if (!initial && !ev.done) li.dataset.t = Date.now();
    li.lastChild.textContent = ev.done && !initial ? Math.round((Date.now() - li.dataset.t) / 1000) + '초' : '';
  }

  /* ---------------------------------------------------------------- 결과 */
  function showResults(res) {
    $('files-out').innerHTML = res.files.map((f, i) => {
      const label = E.KINDS[f.kind].label;
      if (!f.bytes) return `<article class="card"><span class="kind">${label}</span><p class="msg err">만들지 못했습니다: ${esc(f.error)}</p></article>`;
      const kb = Math.max(1, Math.round(f.bytes.length / 1024));
      const outline = f.outline.map((t) => `<li>${esc(t)}</li>`).join('');
      const checks = (f.checklist || []).map((c) => `<li>${esc(c.ask)}${c.where ? ` <span class="where">→ ${esc(c.where)}</span>` : ''}</li>`).join('');
      const probs = f.problems.length
        ? `<p class="chk"><span class="bad">자동 점검에서 ${f.problems.length}건이 남았습니다.</span> 파일은 열리지만 이 부분은 직접 확인해 주세요.</p><ul>${f.problems.map((p) => `<li>${esc(p)}</li>`).join('')}</ul>`
        : `<p class="chk"><span class="ok">자동 점검 통과</span> · ${CHECKED[f.kind]}</p>`;
      return `<article class="card">
        <span class="kind">${label} · ${kb}KB</span>
        <span class="name">${esc(f.name)}</span>
        <button type="button" class="dl" data-i="${i}">내려받기</button>
        <p class="msg" id="m-${i}" role="status"></p>
        ${probs}
        <details><summary>${f.kind === 'ppt' ? '슬라이드' : f.kind === 'excel' ? '시트' : '목차'} ${f.outline.length}개</summary><ol>${outline}</ol></details>
        ${checks ? `<details><summary>요청 반영 목록 (Claude가 스스로 적은 것)</summary><ul>${checks}</ul></details>` : ''}
      </article>`;
    }).join('');
    $('files-out').onclick = (e) => {
      const b = e.target.closest('.dl'); if (!b) return;
      save(res.files[+b.dataset.i], b, $('m-' + b.dataset.i));
    };
    const links = (res.sources || []).map((s) => /^https:\/\//.test(s.url)
      ? `<li><a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${esc(s.title || s.url)}</a></li>`
      : `<li>${esc(s.title || '')} ${esc(s.url)}</li>`).join('');
    $('src').hidden = !links;
    $('src-list').innerHTML = links;
    $('out').hidden = false;
  }

  async function save(f, btn, msg) {
    msg.className = 'msg'; msg.textContent = '';
    const blob = new Blob([f.bytes]);
    if (!inClaude) {   /* claude.ai 밖(로컬 파일로 연 경우)에서만 */
      const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = f.name; a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000); return;
    }
    if (!downloads) { msg.className = 'msg err'; msg.textContent = '이 보기에서는 파일을 저장할 수 없습니다. claude.ai에서 직접 열어 주세요.'; return; }
    btn.disabled = true;
    try {
      const r = await downloads.save({ filename: f.name, data: blob });
      msg.textContent = r && r.status === 'delivered' ? '보냈습니다.' : '저장했습니다.';
    } catch (err) {
      const code = err && err.code;
      msg.className = 'msg err';
      msg.textContent = code === 'declined' ? '저장을 취소했습니다. 다시 누르면 됩니다.'
        : code === 'rate_limited' ? '저장 창이 이미 열려 있습니다. 잠시 뒤 다시 눌러 주세요.'
        : code === 'host_unavailable' ? '이 앱에서는 파일을 저장할 수 없습니다. 브라우저나 컴퓨터에서 이 페이지를 열어 주세요.'
        : '이 보기에서는 파일을 저장할 수 없습니다.';
      if (code === 'host_unavailable' || code === 'unavailable') return;   /* 다시 눌러도 같다 */
    }
    btn.disabled = false;
  }

  function note(text, err) { $('note').textContent = text; $('note').className = 'note' + (err ? ' err' : ''); }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }
}
