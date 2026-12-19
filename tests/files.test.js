/* 파일 생성기 테스트 — tests/specs 의 모든 스펙을 실제 파일로 만들고,
   ISO/IEC 29500 스키마 검사(tests/ooxml_check.py, python3 + lxml)를 통과하는지 본다. */
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { execFileSync } = require('child_process');
const { ATC } = require('./load.js');

const dir = path.join(__dirname, 'specs');
const out = fs.mkdtempSync(path.join(os.tmpdir(), 'docs-'));
const made = [];

for (const name of fs.readdirSync(dir).filter((n) => n.endsWith('.json'))) {
  const kind = name.split('.').slice(-2)[0];
  test('만들기: ' + name, () => {
    const spec = JSON.parse(fs.readFileSync(path.join(dir, name), 'utf8'));
    const prep = kind === 'excel' ? ATC.xlsxGrid.prepare(spec) : null;
    assert.deepStrictEqual(ATC.engine.check(kind, spec, { prompt: '' }, prep), []);
    const f = ATC.engine.render(kind, spec, { prep });
    assert.ok(f.bytes.length > 5000);
    const file = path.join(out, name.replace(/\.json$/, '.' + ATC.engine.KINDS[kind].ext));
    fs.writeFileSync(file, Buffer.from(f.bytes));
    made.push(file);
  });
}

test('60개 디자인 팩 모두로 PPT 가 만들어진다', () => {
  const spec = JSON.parse(fs.readFileSync(path.join(dir, 'onboarding.ppt.json'), 'utf8'));
  const ids = ATC.design.list().map((p) => p.id);
  assert.strictEqual(ids.length, 60);
  ids.forEach((id) => { const f = ATC.engine.render('ppt', spec, { packId: id }); assert.ok(f.bytes.length > 5000, id); });
});

test('스키마 검사(ISO/IEC 29500)', { skip: !hasPython() && 'python3 + lxml 없음' }, () => {
  const res = execFileSync('python3', [path.join(__dirname, 'ooxml_check.py')].concat(made), { encoding: 'utf8' });
  assert.match(res, /위반 파일 0개/, res);
});

function hasPython() {
  try { execFileSync('python3', ['-c', 'import lxml'], { stdio: 'ignore' }); return true; } catch (e) { return false; }
}
