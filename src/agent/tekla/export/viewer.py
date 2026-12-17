"""Self-contained interactive 3D viewer (single HTML file, three.js r128 from a CDN).

The model is embedded as compact JSON: every part is a list of convex prisms
(frame + polygon + extrusion range), bolts are instanced from their groups.
"""

from __future__ import annotations

import json
from pathlib import Path

from agent.tekla.model import SteelModel

CATEGORIES = [
    # key, label, colour, roles
    ("column", "기둥", "#ff4f00", {"column", "wind_column"}),
    ("girder", "큰보 · 라프터", "#4f8cff", {"girder", "rafter"}),
    ("beam", "작은보", "#8fc1ff", {"beam"}),
    ("brace", "가새 · 환봉", "#36c27c", {"brace", "rod", "turnbuckle"}),
    ("secondary", "중도리 · 띠장 · 스트럿", "#d9a62e", {"purlin", "girt", "strut"}),
    ("plate", "접합 플레이트", "#b7bbc4", set()),
    ("base", "주각 · 앵커", "#7d838d", {"base_plate", "anchor", "nut", "washer"}),
]
BOLT_COLOR = "#f4f4f2"

THREE_CDNS = [
    "https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js",
    "https://cdn.jsdelivr.net/npm/three@0.128.0/build/three.min.js",
    "https://unpkg.com/three@0.128.0/build/three.min.js",
]


def _cat(role: str, is_plate: bool) -> int:
    for k, (_key, _label, _color, roles) in enumerate(CATEGORIES):
        if role in roles:
            return k
    return 5 if is_plate else 4


def _r(v: float, nd: int = 1) -> float:
    r = round(v, nd)
    return int(r) if r == int(r) else r


def model_payload(model: SteelModel, meta: dict | None = None, checks: list[dict] | None = None) -> dict:
    conn_desc = {c.uid: c.description for c in model.connections}
    asm_ids: dict[str, int] = {}
    parts = []
    prisms: list = []
    index: dict[str, int] = {}
    for k, (uid, p) in enumerate(model.parts.items()):
        index[uid] = k
        asm = asm_ids.setdefault(p.assembly or uid, len(asm_ids))
        parts.append([
            _cat(p.role, p.is_plate),
            p.name,
            p.description(),
            p.mark,
            p.assembly_mark,
            asm,
            _r(p.weight, 1),
            _r(p.length, 0),
            p.material,
            conn_desc.get(p.connection, ""),
            p.grid or p.level,
        ])
        for pr in p.prisms():
            f = pr.frame
            row = [k, _r(f.origin.x), _r(f.origin.y), _r(f.origin.z)]
            row += [_r(f.ex.x, 5), _r(f.ex.y, 5), _r(f.ex.z, 5), _r(f.ey.x, 5), _r(f.ey.y, 5), _r(f.ey.z, 5)]
            row += [_r(pr.z0), _r(pr.z1), len(pr.poly)]
            for u, v in pr.poly:
                row += [_r(u), _r(v)]
            prisms.extend(row)
    bolts = []
    for g in model.bolts:
        if g.kind != "bolt":
            continue
        bolts.append([
            _r(g.origin.x), _r(g.origin.y), _r(g.origin.z),
            _r(g.xdir.x, 5), _r(g.xdir.y, 5), _r(g.xdir.z, 5),
            _r(g.normal.x, 5), _r(g.normal.y, 5), _r(g.normal.z, 5),
            [_r(x) for x in g.xs], [_r(y) for y in g.ys],
            g.diameter, _r(g.length, 0), _r(g.grip, 1), 1 if g.site else 0,
            index.get(g.parts[0], -1),
        ])
    return {
        "meta": meta or {"name": model.name},
        "stats": {k: (round(v, 2) if isinstance(v, float) else v) for k, v in model.stats().items()},
        "grids": {"x": model.grid_x, "y": model.grid_y, "levels": model.levels},
        "cats": [{"key": k, "label": lab, "color": col} for k, lab, col, _ in CATEGORIES] + [
            {"key": "bolt", "label": "볼트 (F10T)", "color": BOLT_COLOR}],
        "parts": parts,
        "prisms": prisms,
        "bolts": bolts,
        "checks": checks or [],
    }


def render_viewer(model: SteelModel, meta: dict | None = None, checks: list[dict] | None = None, title: str | None = None) -> str:
    payload = json.dumps(model_payload(model, meta, checks), ensure_ascii=False, separators=(",", ":"))
    payload = payload.replace("</", "<\\/")
    title = title or f"{model.name} — 철골 3D 모델"
    html = _TEMPLATE.replace("__TITLE__", _esc(title)).replace("__CDNS__", json.dumps(THREE_CDNS))
    return html.replace("__PAYLOAD__", payload)


def export_viewer(model: SteelModel, path: str | Path, meta: dict | None = None, checks: list[dict] | None = None) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_viewer(model, meta, checks), encoding="utf-8")
    return path


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


_TEMPLATE = r"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<meta name="claude:search" content="철골 구조물의 상세 3D 모델을 돌려 보며 살펴보는 뷰어입니다. 기둥·보·가새·접합 플레이트·볼트를 레이어별로 켜고 끄고, 부재를 눌러 마크와 규격·접합 상세를 확인하며, 높이 단면으로 잘라 내부를 볼 수 있습니다. 어두운 바탕의 BIM·Tekla 스타일 3D 화면과 부재 검토표를 함께 보여 줍니다.">
<style>
:root{--night:#141517;--panel:#1c1d21;--line:#2c2e33;--alu:#e9eaec;--mute:#9a9ea6;--accent:#ff4f00;--ok:#36c27c;--warn:#ffb020;--bad:#ff4d4d}
*{box-sizing:border-box}
html,body{margin:0;height:100%;background:var(--night);color:var(--alu);font:13px/1.45 "Geist","Pretendard","Apple SD Gothic Neo","Malgun Gothic","Noto Sans KR",system-ui,sans-serif;overflow:hidden}
#c{position:fixed;inset:0;display:block;touch-action:none}
.panel{position:fixed;background:rgba(28,29,33,.94);border:1px solid var(--line);border-radius:10px;backdrop-filter:blur(6px)}
#head{left:14px;top:14px;padding:12px 14px;max-width:min(420px,calc(100vw - 28px))}
#head h1{margin:0 0 2px;font-size:15px;font-weight:600;letter-spacing:-.01em}
#head .sub{color:var(--mute);font-size:12px}
.kpis{display:grid;grid-template-columns:repeat(4,auto);gap:4px 16px;margin-top:10px}
.kpi b{display:block;font-size:16px;font-weight:600;font-variant-numeric:tabular-nums}
.kpi span{color:var(--mute);font-size:11px}
#layers{left:14px;top:150px;padding:10px 12px;width:236px}
#layers h2,#info h2,#checks h2{margin:0 0 8px;font-size:12px;font-weight:600;color:var(--mute);text-transform:uppercase;letter-spacing:.06em}
.lay{display:flex;align-items:center;gap:8px;padding:3px 0;cursor:pointer;user-select:none}
.lay i{width:12px;height:12px;border-radius:3px;flex:none}
.lay .n{margin-left:auto;color:var(--mute);font-variant-numeric:tabular-nums;font-size:12px}
.lay.off{opacity:.38}
#tools{left:50%;transform:translateX(-50%);bottom:14px;padding:8px 10px;display:flex;gap:8px;align-items:center;flex-wrap:wrap;justify-content:center;max-width:calc(100vw - 28px)}
button{background:#26282d;color:var(--alu);border:1px solid var(--line);border-radius:7px;padding:6px 10px;font:inherit;cursor:pointer}
button:hover{border-color:#4a4d55}
button.on{background:var(--accent);border-color:var(--accent);color:#111}
#cut{width:180px;accent-color:var(--accent)}
#cutv{color:var(--mute);font-variant-numeric:tabular-nums;min-width:64px;font-size:12px}
#info{right:14px;top:14px;padding:12px 14px;width:300px;display:none}
#info table{width:100%;border-collapse:collapse}
#info td{padding:3px 0;vertical-align:top;border-bottom:1px solid var(--line)}
#info td:first-child{color:var(--mute);width:84px}
#checks{right:14px;bottom:70px;padding:12px 14px;width:340px;max-height:42vh;overflow:auto;display:none}
.chk{display:grid;grid-template-columns:1fr 54px;gap:2px 8px;padding:5px 0;border-bottom:1px solid var(--line)}
.chk .t{font-size:12px}.chk .d{grid-column:1/3;color:var(--mute);font-size:11px}
.bar{height:4px;background:#2a2c31;border-radius:2px;grid-column:1/3;overflow:hidden}
.bar i{display:block;height:100%}
.r{text-align:right;font-variant-numeric:tabular-nums}
.lbl{position:fixed;pointer-events:none;font-size:11px;font-weight:600;color:#111;background:var(--alu);border-radius:999px;min-width:20px;height:20px;line-height:20px;text-align:center;padding:0 5px;transform:translate(-50%,-50%)}
.lvl{position:fixed;pointer-events:none;font-size:11px;color:var(--mute);transform:translate(6px,-50%)}
#load{position:fixed;inset:0;display:flex;align-items:center;justify-content:center;color:var(--mute);font-size:14px}
@media (max-width:760px){#layers{top:auto;bottom:70px;width:200px}#checks{display:none!important}#info{top:auto;bottom:70px;width:calc(100vw - 240px)}}
</style>
</head>
<body>
<canvas id="c"></canvas>
<div id="load">3D 모델 불러오는 중…</div>
<div id="head" class="panel"><h1 id="ttl"></h1><div class="sub" id="sub"></div><div class="kpis" id="kpis"></div></div>
<div id="layers" class="panel"><h2>레이어</h2><div id="laylist"></div></div>
<div id="info" class="panel"><h2>선택 부재</h2><table id="infotab"></table></div>
<div id="checks" class="panel"><h2>구조 검토 (검토비)</h2><div id="chklist"></div></div>
<div id="tools" class="panel">
  <button data-v="iso" class="on">등각</button><button data-v="front">정면</button><button data-v="side">측면</button><button data-v="top">평면</button>
  <button id="asm">어셈블리 선택</button><button id="edges" class="on">외곽선</button><button id="chkbtn">검토표</button>
  <span style="color:var(--mute);font-size:12px">높이 절단</span><input id="cut" type="range" min="0" max="1000" value="1000"><span id="cutv"></span>
</div>
<script id="data" type="application/json">__PAYLOAD__</script>
<script>
(function(){
const CDNS=__CDNS__;let k=0;
function next(){if(window.THREE){start();return}if(k>=CDNS.length){document.getElementById('load').textContent='three.js를 불러오지 못했습니다 (인터넷 연결 필요).';return}
const s=document.createElement('script');s.src=CDNS[k++];s.onload=start;s.onerror=next;document.head.appendChild(s)}
next();
function start(){if(start.done)return;start.done=1;try{main()}catch(e){document.getElementById('load').textContent='오류: '+e.message;throw e}}
function main(){
const D=JSON.parse(document.getElementById('data').textContent);
const S=0.001;
const canvas=document.getElementById('c');
const renderer=new THREE.WebGLRenderer({canvas,antialias:true,preserveDrawingBuffer:true});
renderer.setPixelRatio(Math.min(devicePixelRatio,2));renderer.localClippingEnabled=true;
const scene=new THREE.Scene();scene.background=new THREE.Color(0x141517);
const camera=new THREE.PerspectiveCamera(40,1,0.05,5000);camera.up.set(0,0,1);
scene.add(new THREE.HemisphereLight(0xffffff,0x30343c,0.85));
const sun=new THREE.DirectionalLight(0xffffff,0.75);sun.position.set(0.6,-0.8,1.4);scene.add(sun);
const sun2=new THREE.DirectionalLight(0xffffff,0.25);sun2.position.set(-1,0.7,0.3);scene.add(sun2);
const clip=new THREE.Plane(new THREE.Vector3(0,0,-1),1e6);
const cats=D.cats, parts=D.parts;
const bufs=cats.map(()=>({pos:[],tri:[]}));
const P=D.prisms;let i=0;const box=new THREE.Box3();const v=new THREE.Vector3();
const partPrisms=new Map();
while(i<P.length){
 const start=i;const pi=P[i],ox=P[i+1],oy=P[i+2],oz=P[i+3],ax=P[i+4],ay=P[i+5],az=P[i+6],bx=P[i+7],by=P[i+8],bz=P[i+9],z0=P[i+10],z1=P[i+11],n=P[i+12];i+=13;
 const cx=ay*bz-az*by,cy=az*bx-ax*bz,cz=ax*by-ay*bx;const poly=[];for(let j=0;j<n;j++){poly.push([P[i],P[i+1]]);i+=2}
 if(!partPrisms.has(pi))partPrisms.set(pi,[]);partPrisms.get(pi).push(start);
 const cat=parts[pi][0];const b=bufs[cat];
 const pt=(u,w,z)=>[(ox+ax*u+bx*w+cx*z)*S,(oy+ay*u+by*w+cy*z)*S,(oz+az*u+bz*w+cz*z)*S];
 const lo=poly.map(q=>pt(q[0],q[1],z0)),hi=poly.map(q=>pt(q[0],q[1],z1));
 const add=(a,c,d)=>{b.pos.push(...a,...c,...d);b.tri.push(pi)};
 for(let j=1;j<n-1;j++){add(lo[0],lo[j+1],lo[j]);add(hi[0],hi[j],hi[j+1])}
 for(let j=0;j<n;j++){const j2=(j+1)%n;add(lo[j],lo[j2],hi[j2]);add(lo[j],hi[j2],hi[j])}
 if(cat!==6||parts[pi][1]==='BASE_PLATE'){for(const q of hi){box.expandByPoint(v.set(q[0],q[1],q[2]))}}
}
const meshes=[],edgeLines=[];
cats.forEach((c,ci)=>{
 if(ci>=bufs.length||!bufs[ci].pos.length){meshes.push(null);edgeLines.push(null);return}
 const g=new THREE.BufferGeometry();g.setAttribute('position',new THREE.Float32BufferAttribute(bufs[ci].pos,3));g.computeVertexNormals();
 const m=new THREE.MeshLambertMaterial({color:c.color,side:THREE.DoubleSide,clippingPlanes:[clip],polygonOffset:true,polygonOffsetFactor:1,polygonOffsetUnits:1});
 const mesh=new THREE.Mesh(g,m);mesh.userData={cat:ci,tri:bufs[ci].tri};scene.add(mesh);meshes.push(mesh);
 const e=new THREE.LineSegments(new THREE.EdgesGeometry(g,25),new THREE.LineBasicMaterial({color:0x0b0c0e,transparent:true,opacity:.55,clippingPlanes:[clip]}));scene.add(e);edgeLines.push(e);
});
// bolts (instanced)
const B=D.bolts;let nb=0;for(const g of B)nb+=g[9].length*g[10].length;
let boltMesh=null;
if(nb){
 const geo=new THREE.CylinderGeometry(1,1,1,6,1);geo.rotateX(Math.PI/2);
 boltMesh=new THREE.InstancedMesh(geo,new THREE.MeshLambertMaterial({color:0xf4f4f2,clippingPlanes:[clip]}),nb);
 const m4=new THREE.Matrix4(),q=new THREE.Quaternion(),zA=new THREE.Vector3(0,0,1);let k=0;
 for(const g of B){const o=new THREE.Vector3(g[0],g[1],g[2]),xd=new THREE.Vector3(g[3],g[4],g[5]),nd=new THREE.Vector3(g[6],g[7],g[8]);const yd=new THREE.Vector3().crossVectors(nd,xd).normalize();
  q.setFromUnitVectors(zA,nd);const r=g[11]/2*S*1.5,L=g[12]*S,shift=(g[12]-g[13])/2*0.6;
  for(const x of g[9])for(const y of g[10]){const p=o.clone().addScaledVector(xd,x).addScaledVector(yd,y).addScaledVector(nd,-shift*0.0);
   m4.compose(p.multiplyScalar(S),q,new THREE.Vector3(r,r,L));boltMesh.setMatrixAt(k++,m4)}}
 scene.add(boltMesh);
}
// grids
const gx=D.grids.x,gy=D.grids.y,lv=D.grids.levels;const ext=3;
const minX=gx[0][1]*S,maxX=gx[gx.length-1][1]*S,minY=gy[0][1]*S,maxY=gy[gy.length-1][1]*S;
const gl=[];for(const [,x] of gx)gl.push(x*S,minY-ext,0,x*S,maxY+ext,0);for(const [,y] of gy)gl.push(minX-ext,y*S,0,maxX+ext,y*S,0);
const gg=new THREE.BufferGeometry();gg.setAttribute('position',new THREE.Float32BufferAttribute(gl,3));
scene.add(new THREE.LineSegments(gg,new THREE.LineDashedMaterial({color:0x5b5f68,dashSize:.6,gapSize:.3})).computeLineDistances());
const labels=[];
function lab(text,cls,p){const d=document.createElement('div');d.className=cls;d.textContent=text;document.body.appendChild(d);labels.push([d,p]);}
for(const [t,x] of gx)lab(t,'lbl',new THREE.Vector3(x*S,minY-ext-0.8,0));
for(const [t,y] of gy)lab(t,'lbl',new THREE.Vector3(minX-ext-0.8,y*S,0));
for(const [t,z] of lv)lab(t+'  '+(z/1000).toFixed(2)+'m','lvl',new THREE.Vector3(maxX+ext,minY-ext,z*S));
// camera control (z-up orbit)
const ctr=new THREE.Vector3();box.getCenter(ctr);const size=box.getSize(new THREE.Vector3());const R=Math.max(size.x,size.y,size.z);
let st={th:-0.95,ph:0.95,r:R*1.75,t:ctr.clone()};
function apply(){const s=Math.sin(st.ph);camera.position.set(st.t.x+st.r*s*Math.cos(st.th),st.t.y+st.r*s*Math.sin(st.th),st.t.z+st.r*Math.cos(st.ph));camera.lookAt(st.t);dirty=1}
const views={iso:[-0.95,0.95],front:[-Math.PI/2,Math.PI/2-0.001],side:[0,Math.PI/2-0.001],top:[-Math.PI/2,0.0005]};
document.querySelectorAll('[data-v]').forEach(b=>b.onclick=()=>{document.querySelectorAll('[data-v]').forEach(x=>x.classList.remove('on'));b.classList.add('on');const [th,ph]=views[b.dataset.v];st={th,ph,r:R*1.75,t:ctr.clone()};apply()});
let drag=null,dirty=1;const pts=new Map();
canvas.addEventListener('pointerdown',e=>{canvas.setPointerCapture(e.pointerId);pts.set(e.pointerId,[e.clientX,e.clientY]);drag={x:e.clientX,y:e.clientY,b:e.button,sh:e.shiftKey,moved:0}});
canvas.addEventListener('pointermove',e=>{if(!drag||!pts.has(e.pointerId))return;const prev=pts.get(e.pointerId);pts.set(e.pointerId,[e.clientX,e.clientY]);
 if(pts.size===2){const [a,b]=[...pts.values()];const d=Math.hypot(a[0]-b[0],a[1]-b[1]);if(drag.pd)st.r*=drag.pd/d;drag.pd=d;drag.moved=1;apply();return}
 const dx=e.clientX-prev[0],dy=e.clientY-prev[1];if(Math.abs(e.clientX-drag.x)+Math.abs(e.clientY-drag.y)>4)drag.moved=1;
 if(drag.b===2||drag.sh||e.ctrlKey){const f=st.r*0.0016;const right=new THREE.Vector3().setFromMatrixColumn(camera.matrix,0),up=new THREE.Vector3().setFromMatrixColumn(camera.matrix,1);st.t.addScaledVector(right,-dx*f).addScaledVector(up,dy*f)}
 else{st.th-=dx*0.006;st.ph=Math.min(Math.PI-0.01,Math.max(0.001,st.ph-dy*0.006))}apply()});
canvas.addEventListener('pointerup',e=>{pts.delete(e.pointerId);if(drag&&!drag.moved&&pts.size===0)pick(e);if(pts.size===0)drag=null});
canvas.addEventListener('contextmenu',e=>e.preventDefault());
canvas.addEventListener('wheel',e=>{e.preventDefault();st.r*=Math.exp(e.deltaY*0.0012);st.r=Math.max(0.5,Math.min(R*8,st.r));apply()},{passive:false});
// picking
const ray=new THREE.Raycaster();let sel=null;let asmMode=false;
const hiMat=new THREE.MeshBasicMaterial({color:0xff4f00,side:THREE.DoubleSide,transparent:true,opacity:.85,depthTest:true,clippingPlanes:[clip]});
function partGeo(list){const pos=[];for(const pi of list){for(const s of partPrisms.get(pi)||[]){let i=s;const ox=P[i+1],oy=P[i+2],oz=P[i+3],ax=P[i+4],ay=P[i+5],az=P[i+6],bx=P[i+7],by=P[i+8],bz=P[i+9],z0=P[i+10],z1=P[i+11],n=P[i+12];i+=13;const cx=ay*bz-az*by,cy=az*bx-ax*bz,cz=ax*by-ay*bx;const poly=[];for(let j=0;j<n;j++){poly.push([P[i],P[i+1]]);i+=2}
 const pt=(u,w,z)=>[(ox+ax*u+bx*w+cx*z)*S,(oy+ay*u+by*w+cy*z)*S,(oz+az*u+bz*w+cz*z)*S];const lo=poly.map(q=>pt(q[0],q[1],z0-0.5)),hi=poly.map(q=>pt(q[0],q[1],z1+0.5));
 for(let j=1;j<n-1;j++){pos.push(...lo[0],...lo[j+1],...lo[j],...hi[0],...hi[j],...hi[j+1])}for(let j=0;j<n;j++){const j2=(j+1)%n;pos.push(...lo[j],...lo[j2],...hi[j2],...lo[j],...hi[j2],...hi[j])}}}
 const g=new THREE.BufferGeometry();g.setAttribute('position',new THREE.Float32BufferAttribute(pos,3));return g}
function pick(e){const r=canvas.getBoundingClientRect();ray.setFromCamera({x:(e.clientX-r.left)/r.width*2-1,y:-(e.clientY-r.top)/r.height*2+1},camera);
 const hits=ray.intersectObjects(meshes.filter(m=>m&&m.visible));const cut=clip.constant;const h=hits.find(h=>h.point.z<=cut+1e-6);
 if(sel){scene.remove(sel);sel.geometry.dispose();sel=null}
 if(!h){document.getElementById('info').style.display='none';dirty=1;return}
 const pi=h.object.userData.tri[h.faceIndex];const p=parts[pi];
 const list=asmMode?parts.map((q,k)=>q[5]===p[5]?k:-1).filter(k=>k>=0):[pi];
 sel=new THREE.Mesh(partGeo(list),hiMat);scene.add(sel);
 const w=asmMode?list.reduce((s,k)=>s+parts[k][6],0):p[6];
 const rows=[['부재명',p[1]],['단면',p[2]],['재질',p[8]],['부재마크',p[3]],['어셈블리',p[4]+(asmMode?` (${list.length}개 부재)`:'')],[asmMode?'어셈블리 중량':'중량',w.toFixed(1)+' kg'],['길이',(p[7]/1000).toFixed(3)+' m'],['위치',p[10]||'-'],['접합',p[9]||'-']];
 document.getElementById('infotab').innerHTML=rows.map(([a,b])=>`<tr><td>${a}</td><td>${String(b).replace(/</g,'&lt;')}</td></tr>`).join('');
 document.getElementById('info').style.display='block';dirty=1}
document.getElementById('asm').onclick=e=>{asmMode=!asmMode;e.target.classList.toggle('on',asmMode)};
document.getElementById('edges').onclick=e=>{const on=!e.target.classList.contains('on');e.target.classList.toggle('on',on);edgeLines.forEach((l,ci)=>{if(l)l.visible=on&&meshes[ci].visible});dirty=1};
document.getElementById('chkbtn').onclick=e=>{const el=document.getElementById('checks');const on=el.style.display!=='block';el.style.display=on?'block':'none';e.target.classList.toggle('on',on)};
// section cut
const zmax=box.max.z+0.5;const cutEl=document.getElementById('cut'),cutv=document.getElementById('cutv');
function setCut(){const t=cutEl.value/1000;clip.constant=t>=0.999?1e6:t*zmax;cutv.textContent=t>=0.999?'전체':'Z ≤ '+(t*zmax).toFixed(2)+' m';dirty=1}
cutEl.oninput=setCut;setCut();
// header + layers + checks
const M=D.meta,ST=D.stats;document.getElementById('ttl').textContent=M.title||M.name;document.getElementById('sub').textContent=M.subtitle||'';
const kp=[['강재량',(ST.weight_t).toFixed(1)+' t'],['부재',ST.members.toLocaleString()],['플레이트',ST.plates.toLocaleString()],['볼트',ST.bolts.toLocaleString()]];
if(M.kpis)for(const x of M.kpis)kp.push(x);
document.getElementById('kpis').innerHTML=kp.map(([a,b])=>`<div class="kpi"><b>${b}</b><span>${a}</span></div>`).join('');
const counts=cats.map(()=>0);for(const p of parts)counts[p[0]]++;counts[cats.length-1]=nb;
const ll=document.getElementById('laylist');
cats.forEach((c,ci)=>{const obj=ci===cats.length-1?boltMesh:meshes[ci];if(!obj)return;const d=document.createElement('div');d.className='lay';d.innerHTML=`<i style="background:${c.color}"></i>${c.label}<span class="n">${counts[ci].toLocaleString()}</span>`;
 d.onclick=()=>{obj.visible=!obj.visible;d.classList.toggle('off',!obj.visible);if(edgeLines[ci])edgeLines[ci].visible=obj.visible&&document.getElementById('edges').classList.contains('on');dirty=1};ll.appendChild(d)});
const cl=document.getElementById('chklist');
cl.innerHTML=(D.checks||[]).map(c=>{const r=c.ratio;const col=r>1?'var(--bad)':r>0.9?'var(--warn)':'var(--ok)';return `<div class="chk"><span class="t">${c.group} <span style="color:var(--mute)">${c.profile}</span></span><span class="r" style="color:${col}">${r.toFixed(2)}</span><span class="d">${c.demand} / ${c.capacity} · ${c.governing}</span><div class="bar"><i style="width:${Math.min(100,r*100)}%;background:${col}"></i></div></div>`}).join('')||'<div style="color:var(--mute)">검토 결과 없음</div>';
// render loop
function resize(){const w=innerWidth,h=innerHeight;renderer.setSize(w,h,false);camera.aspect=w/h;camera.updateProjectionMatrix();dirty=1}
addEventListener('resize',resize);resize();apply();
const tmp=new THREE.Vector3();
function frame(){requestAnimationFrame(frame);if(!dirty)return;dirty=0;renderer.render(scene,camera);
 const w=innerWidth,h=innerHeight;for(const [d,p] of labels){tmp.copy(p).project(camera);const vis=tmp.z<1&&tmp.z>-1;d.style.display=vis?'block':'none';if(vis){d.style.left=((tmp.x+1)/2*w)+'px';d.style.top=((1-tmp.y)/2*h)+'px'}}}
document.getElementById('load').remove();frame();
window.__viewer={scene,camera,setView:(n)=>document.querySelector(`[data-v="${n}"]`).click(),
 focus:(x,y,z,r,th,ph)=>{st={th:th??st.th,ph:ph??st.ph,r:r,t:new THREE.Vector3(x*S,y*S,z*S)};apply()},
 hideCats:(keys)=>{cats.forEach((c,ci)=>{const o=ci===cats.length-1?boltMesh:meshes[ci];if(o&&keys.includes(c.key)){o.visible=false;if(edgeLines[ci])edgeLines[ci].visible=false}});dirty=1},ready:true};
}
})();
</script>
</body>
</html>
"""
