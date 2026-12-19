/* ==========================================================================
   engine.js — 요청 한 줄을 PPT·워드·엑셀 파일로.

     조사   Claude 가 웹을 검색해 사실과 출처를 모은다 (출처는 플랫폼이 돌려준 URL 만 인정)
     작성   문서마다 JSON 스펙 하나 — 내용은 Claude, 디자인·파일은 이 앱
     점검   프로그램이 확인할 수 있는 것만 확인한다: 스펙 구조, 요청한 장수,
            요청에 적힌 엑셀 함수, 수식 계산 오류
     보완   점검에 걸린 문서만 한 번 더 고친다

   Claude 호출은 claude.ai 아티팩트의 sample 기능을 쓴다 — 키·서버 없음,
   보는 사람의 Claude 요금제로 돈다. 테스트에서는 같은 모양의 가짜 sample 을 넘긴다.
   ========================================================================== */
(function (global) {
  'use strict';
  var ATC = (global.ATC = global.ATC || {});

  var KINDS = { ppt: { label: 'PPT', ext: 'pptx' }, word: { label: '워드', ext: 'docx' }, excel: { label: '엑셀', ext: 'xlsx' } };

  function today() {
    var d = new Date();
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  }
  function dateLabel() {
    var d = new Date();
    return d.getFullYear() + '년 ' + (d.getMonth() + 1) + '월 ' + d.getDate() + '일';
  }

  var LANG_RULE = 'Write every piece of document text in the same language as the user\'s request (Korean request → natural, professional Korean business writing; avoid translationese and filler such as "결론적으로", "종합하면", "살펴보겠습니다").';

  var PPT_SCHEMA = [
    'PowerPoint spec (JSON):',
    '{',
    '  "title": "deck title", "subtitle": "one line", "typeLabel": "e.g. 경영 보고 / 리서치 브리핑 / 제안서",',
    '  "toc": [ { "title": "chapter", "note": "what it covers" } ],          // include when the deck has 7+ content slides',
    '  "slides": [ <content slides, in order — cover, table of contents and closing are added automatically> ],',
    '  "closing": { "kicker": "NEXT STEP", "title": "closing message", "lead": "one or two sentences" },',
    '  "coverage": [ { "id": "R1", "where": "slide 3, 5" } ]',
    '}',
    'Every slide: { "layout": one of the layouts below, "title": a full-sentence takeaway headline (what the reader should conclude, max ~40 Korean characters), "kicker": optional short section label, "lead": optional one-sentence context, "source": short source label like "통계청(2026)" when the slide uses researched facts, "note": optional footnote }',
    'Layouts and their fields:',
    '- "summary": "lead" (the key conclusion), "kpis": [ {"label","value","note"} ] (2-4), "bullets": 3-5 key points. Use as the first content slide.',
    '- "bullets": "bullets": 3-6 items, each either a string or {"title","body"} (title ≤ 14 chars, body 1-2 sentences).',
    '- "cards": "items": 2-6 {"title","body","value"(optional big number)}. Good for categories, options, pillars.',
    '- "compare": "left" and "right": {"title","bullets":[...],"highlight":true for the recommended side}, "verdict": one-sentence conclusion.',
    '- "process": "steps": 3-6 {"title","body"}. Sequential procedures.',
    '- "timeline": "milestones": 3-6 {"when","title","body"}. Schedules and roadmaps.',
    '- "stats": "stats": 2-4 {"value","label","note"}. Big headline numbers.',
    '- "table": "table": {"cols":[...],"rows":[[...]],"aligns":["l","r",...]}, optional "bullets" (2-4 short takeaways shown beside the table). Up to ~10 rows.',
    '- "chart": "chart": {"type":"col|bar|line|area|pie|doughnut","title","catLabel","cats":[...],"series":[{"name","values":[numbers]}],"numFmt":"#,##0"}, optional "bullets" (2-4 reading notes). values must be plain numbers and match cats in length.',
    '- "statement": "statement": one strong sentence, optional "lead", optional "bullets" (≤3).',
    'Vary layouts to fit the content (do not make every slide bullets). Keep text tight: slides are read, not studied.'
  ].join('\n');

  var WORD_SCHEMA = [
    'Word spec (JSON):',
    '{',
    '  "kind": "report | draft | proposal | minutes", "typeLabel": "e.g. 업무 보고서 / 기안서 / 리서치 보고서",',
    '  "title", "subtitle", "lead": "executive summary paragraph (3-5 sentences, the conclusion first)",',
    '  "kpis": [ {"label","value","note"} ],              // 0-4 key figures',
    '  "sections": [ {',
    '     "heading": "section title", "takeaway": "one-line summary for the table of contents",',
    '     "lead": "opening paragraph",',
    '     "blocks": [ ordered content blocks ]',
    '  } ],',
    '  "actions": [ {"task","owner","due"} ],             // when the request implies follow-up work',
    '  "approval": true|false,                           // include the sign-off table (결재란) — true for internal reports/drafts/proposals, false for research or reference documents',
    '  "meta": { "to", "period", "budget", "when", "place", "attendees" }, // optional cover fields for proposal/minutes',
    '  "coverage": [ { "id": "R1", "where": "section 2" } ]',
    '}',
    'Block types: {"type":"p","text"} paragraph · {"type":"h","text"} sub-heading · {"type":"bullets","items":[string|{"title","body"}]} · {"type":"numbered","items":[...]} · {"type":"table","caption","cols":[...],"rows":[[...]],"aligns":["left","right",...],"source"} · {"type":"callout","tone":"info|good|warn|bad","title","text"} · {"type":"quote","text","by"} · {"type":"kv","rows":[["label","value"]]} · {"type":"chart","chartType":"col|bar|line|pie","title","cats":[...],"series":[{"name","values":[numbers]}],"source"}.',
    'Use **bold** inside text for key phrases. Cite researched facts with bracketed source numbers like [1] that match the research source ids.',
    'Write substantive prose: explain the why and the so-what, not just lists. Each section should normally have 2-5 blocks.'
  ].join('\n');

  function excelSchema() {
    var fnList = ATC.formula ? ATC.formula.functionList().length : 0;
    return [
      'Excel spec (JSON) — you design the actual spreadsheet cell by cell:',
      '{',
      '  "title": "workbook title",',
      '  "sheets": [ {',
      '     "name": "sheet name (≤31 chars, no []:*?/\\\\)",',
      '     "cells": { "A1": "title text", "B3": 123, "C5": "=SUM(C2:C4)" },        // single cells; strings starting with = are formulas',
      '     "ranges": [ { "at": "A4", "rows": [["header1","header2"],["a",1],["b","=B5*2"]] } ],   // blocks of rows written from the anchor cell',
      '     "styles": [ { "range": "A4:F4", "style": "header" } ],',
      '     "merges": ["A1:F1"], "colWidths": { "A": 14 }, "rowHeights": { "1": 30 },',
      '     "freeze": "A5", "autoFilter": "A4:F20",',
      '     "conditionalFormats": [ { "range": "E5:E20", "type": "cellIs", "operator": ">=", "value": 90, "style": "good" } ],',
      '     "dataValidations": [ { "range": "C5:C20", "type": "list", "options": ["A","B"] } ],',
      '     "charts": [ { "type": "col|bar|line|area|pie|doughnut", "title", "categories": "A5:A10", "series": [ { "name": "매출", "values": "C5:C10" } ], "at": "H4" } ],',
      '     "tables": [ { "range": "A4:F20", "name": "SalesTable", "style": "TableStyleMedium2" } ],',
      '     "pivots": [ { "source": "데이터!A4:F40", "rows": ["지역"], "columns": ["분기"], "values": [ { "field": "매출", "fn": "sum|count|average|min|max" } ], "at": "A3" } ],   // native Excel pivot table built from a header+rows range',
      '     "tabColor": "2F5BD7", "showGrid": false, "orientation": "landscape"',
      '  } ],',
      '  "names": [ { "name": "TaxRate", "ref": "\'설정\'!$B$2" } ],',
      '  "coverage": [ { "id": "R1", "where": "sheet 분석 E5:E20" } ]',
      '}',
      'Cell values: numbers as JSON numbers; percentages may be "12.5%"; dates as "2026-12-17"; text that looks like a number but must stay text: prefix with an apostrophe (\'00123).',
      'Attached tables can be inserted in full without retyping: { "at": "A4", "table": "T1" } inside "ranges" writes the header row at A4 and all data rows below it (you are told each table\'s row count, so you know the last row).',
      'Style presets: title, subtitle, section, header, subheader, cell, text, total, input (blue editable inputs), note, kpiLabel, kpiValue, highlight, good, bad, warn, link. You can also set bold, italic, size, color, fill, border (all|bottom|top|thick-bottom|double-top|none), align, valign, wrap, indent and numFmt (e.g. "#,##0", "0.0%", "yyyy-mm-dd", "#,##0\\"원\\"") on any style entry.',
      'Conditional format types: cellIs (operator =,<>,>,>=,<,<=,between with value/min/max), expression (formula), dataBar, colorScale, iconSet, top10, bottom10, duplicate, aboveAverage, belowAverage, containsText (text). Styles: good, bad, warn, accent, highlight.',
      'Data validation types: list (options or source range), whole, decimal, date, textLength, custom (formula), with operator/min/max and optional prompt/error messages.',
      'Formulas: write them exactly as in Excel (English function names, comma separators). The workbook is computed by a ' + fnList + '-function engine and opened in Excel 365 with full recalculation, so you may use any Excel function: XLOOKUP, XMATCH, FILTER, SORT, SORTBY, UNIQUE, SEQUENCE, LET, LAMBDA, MAP, BYROW, REDUCE, TEXTSPLIT, VSTACK, HSTACK, TAKE, DROP, CHOOSECOLS, IFS, SWITCH, SUMIFS, COUNTIFS, AVERAGEIFS, MAXIFS, MINIFS, SUMPRODUCT, INDEX/MATCH, OFFSET, INDIRECT, AGGREGATE, SUBTOTAL, RANK.EQ, PERCENTILE.INC, QUARTILE.INC, STDEV.S, CORREL, FORECAST.LINEAR, TREND-style analysis, NPV, IRR, XNPV, XIRR, PMT, IPMT, PPMT, RATE, EDATE, EOMONTH, NETWORKDAYS, WORKDAY, DATEDIF, TEXT, TEXTJOIN, etc.',
      'Pivots: use a real pivot (not hand-typed totals) when the request asks for a pivot or a cross-tab summary of a data table. The source range must start with its header row and every field name must match a header exactly. Put it on its own sheet or an empty area (it grows to rows×columns plus a header and a total row). Excel re-lays the pivot when it opens, so never point formulas or charts at pivot result cells: for a chart, build a small SUMIFS/COUNTIFS summary next to it and chart that.',
      'Dynamic-array formulas (FILTER, UNIQUE, SORT, SEQUENCE, …) spill: leave the cells below/right of them empty, and refer to the whole result with the spill operator, e.g. =SUM(F5#).',
      'Make the workbook genuinely useful and live: keep inputs (assumptions, raw data) separate from calculations, compute totals/ratios/rankings with formulas instead of typing results, and reference input cells instead of hard-coding constants. Add a dashboard/summary area when it helps. Every number shown must either be source data or a formula.'
    ].join('\n');
  }


  /* ------------------------------------------------------------ 프롬프트 */
  function researchPrompt(prompt) {
    return [
      'You are researching facts for a business document. Today is ' + today() + '.',
      '<request>', prompt, '</request>',
      'Search the web for the current, verifiable facts this document needs: figures with units and dates, named organisations, laws, prices, recent events.',
      'Prefer primary and authoritative sources (statistics agencies, regulators, company filings and releases, international organisations, major research firms and news outlets).',
      'Write a research brief: a 3-5 sentence summary, then 8-20 numbered facts. Each fact: the exact number and unit, the period it refers to, and the source URL in parentheses.',
      'If sources disagree, say so. List what you could not verify at the end under "확인하지 못한 것". Never guess a number.',
      LANG_RULE
    ].join('\n');
  }

  function authorPrompt(kind, input, research) {
    var schema = kind === 'ppt' ? PPT_SCHEMA : kind === 'word' ? WORD_SCHEMA : excelSchema();
    var want = wants(input.prompt);
    var others = input.kinds.filter(function (k) { return k !== kind; }).map(function (k) { return KINDS[k].label; });
    return [
      'You write the complete content of one business document as a JSON spec. The app renders it into a real Office file with a professional design.',
      'Today is ' + today() + '.',
      '<request>', input.prompt, '</request>',
      '',
      'Quality bar: ready to hand to a manager. Accurate, specific, core-focused (conclusion first, no filler). Do every single thing the request asks — each instruction, number, item, name, tone and format it mentions.',
      'Facts and numbers come only from the research brief, the attachments or the request itself. Never invent statistics, quotes, names or sources. When a plan or template needs an assumed number, label it 예시/가정.',
      'Write real content, never placeholders like "__", "(내용 입력)" or "TBD".',
      want.slides ? 'The user asked for exactly ' + want.slides + ' slides in total. The app adds a cover and a closing slide (and a table-of-contents slide if you fill "toc"), so "slides" must hold ' + (want.slides - 2) + ' slides without toc, or ' + (want.slides - 3) + ' with it.' : '',
      want.functions.length && kind === 'excel' ? 'The request names these Excel functions; every one must appear in a working formula: ' + want.functions.join(', ') + '.' : '',
      others.length ? 'The same request also produces: ' + others.join(', ') + '. Keep numbers and messages consistent; this document must stand on its own.' : '',
      LANG_RULE,
      research ? '<research>\n' + research.text + '\n</research>\nCite researched facts with a short source label (e.g. "통계청(2026)") in the slide or block "source" field.' : '',
      input.attachText ? '<attachments>\n' + input.attachText + '\n</attachments>' : '',
      '',
      schema,
      '',
      'Also include "checklist": [ {"ask": "one instruction from the request, in the user\'s words", "where": "where you did it, e.g. 슬라이드 4 / 2장 / 분석 시트 E5:E20"} ] covering every instruction in the request.',
      'Reply with only the JSON object.'
    ].filter(Boolean).join('\n');
  }

  function repairPrompt(kind, input, spec, problems) {
    return [
      'Fix this ' + KINDS[kind].label + ' document spec. Keep everything that is right; change only what the problems require.',
      '<request>', input.prompt, '</request>',
      'Problems found by automatic checks:',
      problems.map(function (p, i) { return (i + 1) + '. ' + p; }).join('\n'),
      '',
      '<spec>', JSON.stringify(spec), '</spec>',
      'The format it must follow:',
      kind === 'ppt' ? PPT_SCHEMA : kind === 'word' ? WORD_SCHEMA : excelSchema(),
      'Reply with only the corrected, complete JSON object in this format.'
    ].join('\n');
  }

  /* ------------------------------------------------------------ 요청에서 확인 가능한 것 */
  /** 프로그램이 실제로 검사할 수 있는 요구만 뽑는다: 장수, 엑셀 함수 이름 */
  function wants(prompt) {
    var m = String(prompt).match(/(\d{1,2})\s*(장|슬라이드|페이지\s*짜리\s*ppt)/i);
    var names = ATC.formula ? ATC.formula.functionList() : [];
    var known = {};
    names.forEach(function (n) { known[n.toUpperCase()] = 1; });
    var fns = [];
    function add(w) { w = w.toUpperCase(); if (known[w] && fns.indexOf(w) < 0) fns.push(w); }
    var text = String(prompt);
    /* 대문자로 쓴 이름(XLOOKUP, SUMIFS, RANK.EQ)만 — 'date', 'count' 같은 보통 영어 낱말은 함수로 보지 않는다 */
    (text.match(/\b[A-Z][A-Z0-9]*(\.[A-Z0-9]+)*\b/g) || []).forEach(function (w) { if (w.length > 2) add(w); });
    /* 대소문자와 상관없이 '이름(' 또는 '이름 함수' 로 쓴 것 */
    var re = /\b([A-Za-z][A-Za-z0-9]*(?:\.[A-Za-z0-9]+)*)\s*(?:\(|함수)/g, m2;
    while ((m2 = re.exec(text))) add(m2[1]);
    return { slides: m ? +m[1] : 0, functions: fns };
  }

  /* ------------------------------------------------------------ 점검 */
  var PLACEHOLDER = /(^|\s)(__+|TBD|\(내용 ?입력\)|\[내용\]|lorem ipsum)(\s|$)/i;

  function textsOf(x, out) {
    out = out || [];
    if (typeof x === 'string') out.push(x);
    else if (Array.isArray(x)) x.forEach(function (v) { textsOf(v, out); });
    else if (x && typeof x === 'object') Object.keys(x).forEach(function (k) { textsOf(x[k], out); });
    return out;
  }

  /** 문제 목록(사람이 읽는 문장)을 돌려준다. 비어 있으면 통과. */
  function check(kind, spec, input, prep) {
    var p = [];
    if (!spec || typeof spec !== 'object' || Array.isArray(spec)) return ['스펙이 JSON 객체가 아닙니다'];
    var want = wants(input.prompt);
    if (kind === 'ppt') {
      var slides = (spec.slides || []).filter(function (s) { return s && typeof s === 'object'; });
      if (!slides.length) p.push('본문 슬라이드가 없습니다');
      slides.forEach(function (s, i) {
        if (!s.title) p.push('슬라이드 ' + (i + 1) + '에 제목이 없습니다');
        if (s.layout === 'chart' && s.chart) {
          var n = (s.chart.cats || []).length;
          (s.chart.series || []).forEach(function (se) {
            if ((se.values || []).length !== n) p.push('슬라이드 ' + (i + 1) + ' 차트: "' + se.name + '" 값 개수가 항목 수(' + n + ')와 다릅니다');
          });
        }
      });
      if (want.slides) {
        var total = slides.length + 2 + ((spec.toc || []).length ? 1 : 0);
        if (total !== want.slides) p.push('전체 슬라이드가 ' + total + '장입니다(표지·목차·마무리 포함). 요청은 ' + want.slides + '장입니다');
      }
    }
    if (kind === 'word') {
      var secs = spec.sections || [];
      if (!secs.length) p.push('본문 장(sections)이 없습니다');
      secs.forEach(function (s, i) { if (!(s.blocks || []).length && !s.lead) p.push((i + 1) + '장 "' + (s.heading || '') + '"에 내용이 없습니다'); });
    }
    if (kind === 'excel') {
      if (!(spec.sheets || []).length) p.push('시트가 없습니다');
      if (prep) {
        prep.issues.filter(function (x) { return x.level === 'error'; }).slice(0, 20).forEach(function (x) {
          p.push((x.sheet ? x.sheet + '!' : '') + (x.cell || '') + ' ' + (x.formula ? x.formula + ' → ' : '') + x.message);
        });
        var used = {};
        Object.keys(prep.functions || {}).forEach(function (f) { used[f.toUpperCase()] = 1; });
        want.functions.forEach(function (f) { if (!used[f]) p.push('요청한 함수 ' + f + '가 어떤 수식에도 없습니다'); });
      }
    }
    var blank = textsOf(kind === 'excel' ? spec.sheets : spec).filter(function (t) { return PLACEHOLDER.test(t); });
    if (blank.length) p.push('빈칸·자리표시 글자가 남아 있습니다: ' + blank.slice(0, 3).map(function (t) { return '"' + t.slice(0, 40) + '"'; }).join(', '));
    return p;
  }

  /* ------------------------------------------------------------ 첨부 표 */
  function resolveTables(spec, tables) {
    var byId = {};
    (tables || []).forEach(function (t) { byId[t.id.toUpperCase()] = t; byId[String(t.name).toUpperCase()] = t; });
    (spec.sheets || []).forEach(function (sh) {
      (sh.ranges || []).forEach(function (rg) {
        if (!rg || rg.rows || !rg.table) return;
        var t = byId[String(rg.table).toUpperCase()];
        if (!t) { rg.rows = [['(첨부 표 ' + rg.table + ' 를 찾지 못했습니다)']]; return; }
        var rows = t.rows.map(function (r) {
          return r.map(function (v) {
            if (typeof v === 'string' && /^=/.test(v)) return "'" + v;  /* 원본의 = 로 시작하는 글자는 수식이 아니다 */
            return v;
          });
        });
        rg.rows = rg.header === false ? rows : [t.headers].concat(rows);
      });
    });
    return spec;
  }


  function sanitizeChart(ch) {
    if (!ch) return ch;
    var cats = (ch.cats || ch.categories || []).map(String);
    return {
      type: String(ch.type || ch.chartType || 'col').toLowerCase(), title: ch.title || '', catLabel: ch.catLabel || '구분',
      cats: cats,
      series: (ch.series || []).map(function (s) {
        return { name: s.name || '', values: cats.map(function (_, i) { var v = (s.values || [])[i]; var n = typeof v === 'number' ? v : parseFloat(String(v).replace(/[,%\s]/g, '')); return isFinite(n) ? n : 0; }) };
      }),
      numFmt: ch.numFmt || '#,##0', note: ch.note || '', source: ch.source || ''
    };
  }

  function pptReport(spec, ctxInfo) {
    var slides = (spec.slides || []).map(function (sl) {
      var x = Object.assign({}, sl);
      if (x.chart) x.chart = sanitizeChart(x.chart);
      return x;
    });
    var verified = (ctxInfo.sources || []);
    if (verified.length && !ctxInfo.fixedSlides && !slides.some(function (s) { return /^(sources|references)$/i.test(s.layout || ''); })) {
      slides.push({ layout: 'sources', title: '참고 자료', kicker: 'REFERENCES', sources: verified });
    }
    return {
      title: spec.title || ctxInfo.title, subtitle: spec.subtitle || '', typeLabel: spec.typeLabel || '보고서',
      date: ctxInfo.dateLabel, meta: { author: ctxInfo.author || '' },
      sourceLabel: verified.length ? '웹 리서치 ' + verified.length + '건' : (ctxInfo.hasFiles ? '첨부 자료' : ''),
      toc: (spec.toc || []).slice(0, 10), slides: slides,
      closing: spec.closing || null,
      footer: (spec.title || ctxInfo.title || '').slice(0, 26) + ' · ' + ctxInfo.dateLabel,
      images: ctxInfo.images || []
    };
  }

  function wordReport(spec, ctxInfo) {
    var sections = (spec.sections || []).map(function (sec) {
      var x = Object.assign({}, sec);
      x.blocks = (sec.blocks || []).map(function (b) {
        if (b && b.type === 'chart') {
          var c = sanitizeChart({ type: b.chartType || b.kind, title: b.title, cats: b.cats, series: b.series, numFmt: b.numFmt });
          return Object.assign({ type: 'chart', chartType: c.type, source: b.source }, { title: c.title, cats: c.cats, series: c.series, numFmt: c.numFmt, catLabel: c.catLabel });
        }
        return b;
      });
      return x;
    });
    var kind = ['report', 'draft', 'proposal', 'minutes'].indexOf(spec.kind) >= 0 ? spec.kind : 'report';
    return {
      kind: kind, typeLabel: spec.typeLabel || '', title: spec.title || ctxInfo.title, subtitle: spec.subtitle || '',
      lead: spec.lead || '', kpis: (spec.kpis || []).slice(0, 4), sections: sections,
      actions: spec.actions || [], approval: spec.approval !== undefined ? !!spec.approval : (kind !== 'report'),
      date: ctxInfo.dateLabel,
      meta: Object.assign({}, spec.meta || {}, { author: ctxInfo.author || '', department: ctxInfo.department || '' }),
      sources: ctxInfo.sources || [],
      images: ctxInfo.images || [],
      footer: '이 문서는 AI가 웹 조사와 첨부 자료를 바탕으로 작성한 초안입니다. 수치와 출처는 배포 전에 한 번 더 확인하세요.'
    };
  }

  /* ------------------------------------------------------------ 첨부 → Claude 가 읽을 글 */
  /** tables: [{name, headers, rows}] → 앞부분만 글로, 엑셀은 {"table":"T1"} 로 전체 행을 넣을 수 있다 */
  function attachments(tables, texts) {
    var list = (tables || []).slice(0, 8).map(function (t, i) {
      return { id: 'T' + (i + 1), name: t.name || ('표 ' + (i + 1)), headers: t.headers || [], rows: t.rows || [] };
    });
    var out = list.map(function (t) {
      var shown = t.rows.length > 60 ? 30 : t.rows.length;
      var lines = [t.headers.join('\t')].concat(t.rows.slice(0, shown).map(function (r) {
        return r.map(function (v) { return v == null ? '' : String(v); }).join('\t');
      }));
      if (t.rows.length > shown) lines.push('… (이하 ' + (t.rows.length - shown) + '행 생략 — 엑셀에서는 ranges 에 {"at":"A1","table":"' + t.id + '"} 로 전체 행을 넣을 수 있음)');
      return '### ' + t.id + ' — ' + t.name + ' (' + t.rows.length + '행 × ' + t.headers.length + '열)\n' + lines.join('\n');
    });
    (texts || []).slice(0, 4).forEach(function (d) { out.push('### ' + d.name + '\n' + String(d.text).slice(0, 15000)); });
    return { text: out.join('\n\n').slice(0, 80000), tables: list };
  }

  /* ------------------------------------------------------------ 스펙 → 파일 */
  function safeName(s) { return String(s || '문서').replace(/[\\/:*?"<>|\n\r\t]+/g, ' ').trim().slice(0, 60) || '문서'; }

  /** 하나의 스펙을 파일로. 엑셀은 수식 점검 결과(prep)를 함께 돌려준다. */
  function render(kind, spec, opts) {
    opts = opts || {};
    var info = { title: spec.title || '업무 문서', dateLabel: opts.dateLabel || dateLabel(), sources: opts.sources || [], images: [], hasFiles: !!opts.hasFiles };
    var bytes, outline;
    if (kind === 'ppt') {
      var rep = pptReport(spec, info);
      bytes = ATC.pptx.build(rep, opts.pack || (ATC.design && ATC.design.get && ATC.design.get(opts.packId)) || null);
      outline = ['표지'].concat(rep.toc.length ? ['목차'] : [], rep.slides.map(function (s) { return s.title || ''; }), ['마무리']);
    } else if (kind === 'word') {
      var w = wordReport(spec, info);
      bytes = ATC.docx.build(w);
      outline = w.sections.map(function (s) { return s.heading || ''; });
    } else {
      resolveTables(spec, opts.tables);
      var prep = opts.prep || ATC.xlsxGrid.prepare(spec);
      bytes = ATC.xlsx.build({ title: spec.title, gridPrep: prep });
      outline = prep.sheets.map(function (s) { return s.name; });
    }
    return { kind: kind, bytes: bytes, outline: outline, name: safeName(spec.title) + '.' + KINDS[kind].ext };
  }

  /* ------------------------------------------------------------ 실행 */
  /**
   * input  { prompt, kinds:['ppt','word','excel'], web:boolean, packId, tables, texts }
   * sample claude.use("sample") 의 함수 (테스트에서는 가짜)
   * on     ({step, text}) 진행 알림
   * 결과   { files:[{kind,name,bytes,outline,checklist,problems}], sources:[{title,url}], research }
   */
  async function run(input, sample, on) {
    on = on || function () {};
    /* 중지를 누르면 Claude 답이 늦게 와도 그 자리에서 멈춘다 */
    function alive() { if (input.signal && input.signal.aborted) throw { code: 'cancelled', message: '중지했습니다' }; }
    var att = attachments(input.tables, input.texts);
    var base = { prompt: String(input.prompt || '').trim(), kinds: input.kinds, attachText: att.text };
    if (!base.prompt) throw new Error('무엇을 만들지 적어 주세요.');
    if (!base.kinds || !base.kinds.length) throw new Error('만들 문서를 하나 이상 고르세요.');

    /* 조사 */
    var research = null, sources = [];
    if (input.web) {
      on({ step: 'research', text: '웹에서 자료 찾는 중' });
      try {
        var r = await sample(researchPrompt(base.prompt), { webSearch: true, signal: input.signal });
        alive();
        sources = (r.sources || []).filter(function (s) { return /^https?:\/\//.test(s.url || ''); })
          .map(function (s, i) { return { id: i + 1, title: s.title || s.url, url: s.url, publisher: '', date: '' }; });
        research = { text: r.text, sources: sources };
        on({ step: 'research', text: '출처 ' + sources.length + '곳 확인', done: true });
      } catch (e) {
        if (e && e.code === 'cancelled') throw e;
        if (e && (e.code === 'not_granted' || e.code === 'sampling_disabled' || e.code === 'rate_limited')) throw e;
        on({ step: 'research', text: '웹 조사 실패 — 조사 없이 작성합니다', done: true, warn: true });
      }
    }

    /* 작성 → 점검 → (필요하면) 보완 — 문서마다 동시에 */
    var files = await Promise.all(base.kinds.map(async function (kind) {
      var label = KINDS[kind].label;
      try {
        return await makeOne(kind, label);
      } catch (e) {
        if (e && (e.code === 'cancelled' || e.code === 'not_granted' || e.code === 'sampling_disabled')) throw e;
        on({ step: kind, text: label + ' 실패', done: true, warn: true });
        return { kind: kind, error: (e && e.code === 'rate_limited') ? '사용 한도에 걸렸습니다. 잠시 뒤 다시 시도해 주세요.' : ((e && e.message) || String(e)) };
      }
    }));
    return { files: files, sources: sources, research: research };

    function obj(v) { alive(); return v && typeof v === 'object' && !Array.isArray(v) ? v : {}; }

    /* 답이 길어 잘렸을 때만 한 번 더, 더 짧게 */
    async function ask(prompt) {
      try {
        return obj(await sample.json(prompt, { modelTier: 'complex', signal: input.signal }));
      } catch (e) {
        if (!e || e.code !== 'invalid_json') throw e;
        return obj(await sample.json(prompt + '\n\nYour previous reply was cut off before the JSON ended. Write the same document more tightly (shorter sentences, fewer words per item, same structure) so the whole JSON fits.', { modelTier: 'complex', signal: input.signal }));
      }
    }

    async function makeOne(kind, label) {
      on({ step: kind, text: label + ' 쓰는 중' });
      var spec = await ask(authorPrompt(kind, base, research));
      function prepOf(s) {
        if (kind !== 'excel') return null;
        resolveTables(s, att.tables);
        try { return ATC.xlsxGrid.prepare(s); } catch (e) { return { issues: [{ level: 'error', message: '엑셀 스펙을 읽지 못했습니다: ' + e.message }], functions: {}, sheets: [] }; }
      }
      var prep = prepOf(spec);
      var problems = check(kind, spec, base, prep);
      if (problems.length) {
        on({ step: kind, text: label + ' 점검에서 ' + problems.length + '건 — 고치는 중' });
        try {
          var fixed = await ask(repairPrompt(kind, base, spec, problems));
          var prep2 = prepOf(fixed);
          var problems2 = check(kind, fixed, base, prep2);
          if (problems2.length < problems.length) { spec = fixed; prep = prep2; problems = problems2; }
        } catch (e) {
          if (e && (e.code === 'cancelled' || e.code === 'not_granted' || e.code === 'sampling_disabled')) throw e;
        }
      }
      var file = render(kind, spec, { packId: input.packId, sources: sources, tables: att.tables, prep: prep, hasFiles: att.tables.length > 0 });
      file.checklist = (Array.isArray(spec.checklist) ? spec.checklist : []).filter(function (c) { return c && c.ask; });
      file.problems = problems;
      file.spec = spec;
      on({ step: kind, text: label + ' 완성', done: true });
      return file;
    }
  }

  ATC.engine = { run: run, render: render, check: check, wants: wants, attachments: attachments, prompts: { research: researchPrompt, author: authorPrompt, repair: repairPrompt }, KINDS: KINDS };
})(typeof window !== 'undefined' ? window : globalThis);
