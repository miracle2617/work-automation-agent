// 브라우저용 앱 모듈을 Node 에서 index.html 과 같은 순서로 불러온다.
const fs = require('fs'), vm = require('vm'), path = require('path');
const DIR = path.join(__dirname, '..', 'app', 'js');
const ORDER = ['core', 'zip', 'formula', 'xlsx-adv', 'xlsx-grid', 'xlsx-pivot', 'xlsx', 'docx', 'chartkit', 'pptx', 'xlsx-read', 'design-packs', 'design', 'engine'];
globalThis.window = globalThis;
for (const m of ORDER) vm.runInThisContext(fs.readFileSync(path.join(DIR, m + '.js'), 'utf8'), { filename: m + '.js' });
module.exports = { ATC: globalThis.ATC, ORDER };
