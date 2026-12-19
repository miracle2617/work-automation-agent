// 스펙(JSON) → 실제 Office 파일. 사용: node tests/render.js <출력폴더> <스펙...>
const fs = require('fs'), path = require('path');
const { ATC } = require('./load.js');
const [out, ...specs] = process.argv.slice(2);
fs.mkdirSync(out, { recursive: true });
for (const f of specs) {
  const kind = path.basename(f).split('.').slice(-2, -1)[0];
  const spec = JSON.parse(fs.readFileSync(f, 'utf8'));
  const prep = kind === 'excel' ? ATC.xlsxGrid.prepare(spec) : null;
  const problems = ATC.engine.check(kind, spec, { prompt: '' }, prep);
  const file = ATC.engine.render(kind, spec, { packId: process.env.PACK, prep });
  const dest = path.join(out, path.basename(f).replace(/\.json$/, '.' + ATC.engine.KINDS[kind].ext));
  fs.writeFileSync(dest, Buffer.from(file.bytes));
  console.log(path.basename(dest), file.bytes.length + 'B', 'problems=' + JSON.stringify(problems), 'outline=' + file.outline.length);
}
