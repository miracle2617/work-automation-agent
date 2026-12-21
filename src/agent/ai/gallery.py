"""Static HTML gallery of the PowerPoint design packs (preview images + slugs)."""

from __future__ import annotations

import html
import os
from pathlib import Path

from agent.ai.packs import PACKS_DIR, catalog_listing


def write_gallery(target: Path, packs_dir: Path = PACKS_DIR) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    cards = []
    for row in catalog_listing(None, packs_dir):
        preview = packs_dir / row["slug"] / "preview.webp"
        src = Path(os.path.relpath(preview, target.parent)).as_posix()
        cards.append(
            f'<figure><img loading="lazy" src="{html.escape(src)}" alt="">'
            f"<figcaption><b>{html.escape(row['name'] or '')}</b>"
            f"<code>{html.escape(row['slug'])}</code><span>{html.escape(row['summary'] or '')}</span>"
            "</figcaption></figure>"
        )
    page = f"""<!DOCTYPE html><html lang="ko"><meta charset="utf-8">
<title>PPT 디자인 팩 {len(cards)}종</title>
<style>
body{{font-family:system-ui,'Malgun Gothic',sans-serif;margin:24px;background:#f5f5f7;color:#1d1d1f}}
h1{{font-size:22px}} p{{color:#555}}
main{{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:18px}}
figure{{margin:0;background:#fff;border-radius:10px;overflow:hidden;box-shadow:0 1px 3px #0002}}
img{{width:100%;aspect-ratio:16/9;object-fit:cover;display:block;background:#ddd}}
figcaption{{padding:10px 12px;display:grid;gap:4px;font-size:13px}}
code{{font-size:12px;color:#0b5cad;user-select:all}} span{{color:#555}}
</style>
<h1>PPT 디자인 팩 {len(cards)}종</h1>
<p>마음에 드는 팩의 slug를 복사해 <code>make "요청" --design SLUG</code> 로 쓰세요.
출처: epoko77-ai/design-diversity (MIT)</p>
<main>{''.join(cards)}</main></html>"""
    target.write_text(page, encoding="utf-8")
    return target
