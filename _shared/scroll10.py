"""모든 리포트 공용: 긴 목록을 10줄 높이까지만 보여 주고 나머지는 목록 안에서 스크롤 (2026-12)

사용
    import scroll10 as S10
    page = S10.inject(page, [("#sec .fl", "li"), ("#deals", "tr")])     # (목록 상자 CSS 선택자, 줄 CSS 선택자)

- 줄이 10개 이하면 아무것도 바꾸지 않습니다. 11개부터 상자 높이를 '11번째 줄이 시작하는 곳'까지로 맞추고
  아래에 "10개씩 보입니다 · 목록 안에서 스크롤하면 나머지 N개"를 적습니다.
- 표(<table>)는 스크롤 상자로 감싸고 머리줄을 위에 붙여 둡니다(머리줄은 10줄에 세지 않음).
- 접힌 칸을 펼치거나, 탭을 눌러 목록이 바뀌거나, 찾기로 줄이 숨겨지거나, 창 크기가 바뀌면 높이를 다시 맞춥니다.
- 숨겨진 줄(display:none)은 세지 않습니다. 다시 맞추고 싶으면 페이지에서 window.fit10() 을 부르면 됩니다.
"""
from __future__ import annotations

import json

ROWS = 10

_CSS = """
.s10{overflow-y:auto;overscroll-behavior:contain;-webkit-overflow-scrolling:touch}
.s10t th{position:sticky;top:0;z-index:1;background:var(--surface-1,#fff)}
.s10note{font-size:12px;color:var(--text-muted,#888);text-align:center;padding-top:6px}
"""

_JS = r"""<script>
(function(){var T=__TARGETS__,N=__ROWS__,boxes=[];
 function rowsOf(b){return [].filter.call(b.el.querySelectorAll(b.rows),function(r){return r.offsetHeight>0&&!(b.table&&!r.querySelector('td'));});}
 function fit(b){var r=rowsOf(b),box=b.box;
  if(r.length<=N){if(box.style.maxHeight)box.style.maxHeight='';b.note.hidden=true;return;}
  var h=Math.ceil(r[N].getBoundingClientRect().top-box.getBoundingClientRect().top+box.scrollTop-box.clientTop);
  if(h>0&&box.style.maxHeight!==h+'px')box.style.maxHeight=h+'px';
  b.note.hidden=false;b.note.textContent=N+'개씩 보입니다 · 목록 안에서 스크롤하면 나머지 '+(r.length-N)+'개';}
 function setup(el,rows){if(el._s10)return;el._s10=1;var table=el.tagName==='TABLE',box=el;
  if(table){box=document.createElement('div');el.parentNode.insertBefore(box,el);box.appendChild(el);box.classList.add('s10t');}
  box.classList.add('s10');var note=document.createElement('div');note.className='s10note';note.hidden=true;box.parentNode.insertBefore(note,box.nextSibling);
  var b={el:el,box:box,rows:rows,table:table,note:note},raf=0;boxes.push(b);
  function again(){if(raf)return;raf=requestAnimationFrame(function(){raf=0;fit(b);});}
  if(window.ResizeObserver)new ResizeObserver(again).observe(box);
  new MutationObserver(function(ms){if(ms.some(function(m){return m.type==='childList'&&m.target===el;}))box.scrollTop=0;again();})
   .observe(el,{childList:true,subtree:true,attributes:true,attributeFilter:['class','hidden']});
  fit(b);}
 function scan(){T.forEach(function(t){[].forEach.call(document.querySelectorAll(t[0]),function(el){setup(el,t[1]);});});}
 window.fit10=function(){scan();boxes.forEach(fit);};
 window.addEventListener('resize',function(){boxes.forEach(fit);});
 document.addEventListener('toggle',function(){boxes.forEach(fit);},true);
 scan();
})();
</script>"""


def inject(page: str, targets: list[tuple[str, str]]) -> str:
    """targets: [(목록 상자 선택자, 줄 선택자)]. 페이지의 본문 스크립트가 목록을 다 그린 뒤 돌도록 </body> 바로 앞에 넣습니다."""
    js = _JS.replace("__TARGETS__", json.dumps([list(t) for t in targets], ensure_ascii=False)).replace("__ROWS__", str(ROWS))
    page = page.replace("</style>", _CSS + "</style>", 1)
    return page.replace("</body>", js + "\n</body>", 1) if "</body>" in page else page + js
