"""모든 리포트 공용: 페이지 안 대분류 탭(<nav>)의 디자인과 동작 (2026-12)

사용
    import section_nav as SN
    page = SN.inject(page)                 # STYLE 기본 스타일 적용
    page = SN.inject(page, style="chip")   # 리포트마다 따로 정하고 싶을 때

- 페이지의 첫 <nav> 를 <nav class="snav snav--스타일"> 로 바꾸고 스타일 CSS·스크립트를 넣습니다.
  리포트 쪽의 옛 nav CSS 는 그대로 두어도 snav 규칙이 덮어씁니다.
- 탭 글자 앞의 ①②… 는 스크립트가 떼어 내 <i>01</i> 처럼 따로 둡니다(스타일에 따라 보이거나 숨김).
- 스크롤하면 지금 보고 있는 대분류 탭이 켜지고(스크롤 스파이), 탭 줄이 넘치면 켜진 탭이 가운데 오도록 옆으로 밀립니다.
  (탭 줄 끝을 흐리게 하는 마스크는 붙어 있는 탭 뒤로 본문이 비쳐 보여서 쓰지 않음 — 끝 탭이 잘려 보이는 것으로 넘침을 알림)
- 탭을 누르면 부드럽게 이동하고, 머리 탭에 가리지 않게 제목 위로 여백을 둡니다.
- 미리보기: 주소 뒤에 ?nav=segment 처럼 붙이면 그 스타일로 바꿔 볼 수 있습니다.

스타일 (STYLES)
    underline  밑줄 탭      — 글자만, 켜진 탭 아래 강조색 밑줄 (통합 페이지 상단 탭과 같은 결)
    segment    세그먼트     — 회색 트랙 위에서 켜진 탭만 흰 알약으로 떠오름 (iOS 세그먼트 컨트롤)
    index      목차형       — 작은 번호(01·02) 위, 이름 아래 두 줄 · 칸 사이 가는 세로줄 (잡지 목차)
    chip       소프트 칩    — 테두리 없는 연한 칩, 켜진 탭만 강조색으로 채움
    glass      플로팅 바    — 반투명 흐림 배경의 둥근 바가 화면 위에 떠 있음
"""
from __future__ import annotations

import json

STYLES = ("underline", "segment", "index", "chip", "glass")
STYLE = "segment"

_CSS = r"""
/* ---- 대분류 탭 (section_nav.py) ---- */
nav.snav{position:sticky;top:0;z-index:6;display:flex;align-items:stretch;gap:4px;overflow-x:auto;scrollbar-width:none;
 margin:12px 0 6px;padding:8px 0;background:var(--surface-0,#fff);border:0;border-radius:0;box-shadow:none}
nav.snav::-webkit-scrollbar{display:none}
nav.snav a{flex:none;display:flex;align-items:center;gap:6px;white-space:nowrap;text-decoration:none;font-size:13.5px;line-height:1.25;
 color:var(--text-secondary,#555);background:none;border:0;border-radius:0;padding:7px 11px;cursor:pointer;
 -webkit-tap-highlight-color:transparent;transition:color .18s,background-color .18s,box-shadow .18s}
nav.snav a:hover{color:var(--text-primary,#111)}
nav.snav a i{font-style:normal;font-variant-numeric:tabular-nums}
nav.snav a.on{color:var(--text-primary,#111);font-weight:650}
section[id]{scroll-margin-top:calc(var(--snav-h,52px) + 14px)}
@media print{nav.snav{display:none}}
/* 화면은 어두운 화면 고정(리서치 사이트와 같게, 2026-12). 인쇄(PDF)만 밝게 — 각 리포트 CSS 의 @media not print 와 짝 */
@media not print{:root{color-scheme:dark}}
/* 제목 아래 'PDF · 지난 리포트' 링크: 통합 페이지 안에서는 오른쪽 위에 같은 링크가 있어 숨김 */
html.embed .toplinks{display:none}

/* 1 밑줄 탭 */
nav.snav--underline{padding:0;gap:2px;border-bottom:1px solid var(--border,#e5e5e5)}
nav.snav--underline a{padding:12px 12px 11px;font-size:14px}
nav.snav--underline a i{display:none}
nav.snav--underline a.on{color:var(--accent);box-shadow:inset 0 -2.5px 0 var(--accent)}

/* 2 세그먼트 */
nav.snav--segment{top:8px;padding:4px;gap:2px;border-radius:12px;
 background:color-mix(in srgb,var(--text-primary,#111) 7%,var(--surface-0,#fff));box-shadow:0 0 0 8px var(--surface-0,#fff)}
nav.snav--segment a{padding:7px 13px;border-radius:9px}
nav.snav--segment a i{font-size:11px;font-weight:600;color:var(--text-muted,#999)}
nav.snav--segment a.on{background:var(--surface-1,#fff);box-shadow:0 1px 3px rgba(0,0,0,.12),0 0 0 .5px rgba(0,0,0,.06)}
nav.snav--segment a.on i{color:var(--accent)}

/* 3 목차형 */
nav.snav--index{padding:6px 0 8px;gap:0;border-bottom:1px solid var(--border,#e5e5e5)}
nav.snav--index a{flex-direction:column;align-items:flex-start;gap:1px;padding:4px 16px 4px 14px;border-left:1px solid var(--border,#e5e5e5);font-size:14px}
nav.snav--index a:first-child{border-left:0;padding-left:2px}
nav.snav--index a i{font-size:10.5px;font-weight:700;letter-spacing:.08em;color:var(--text-muted,#999)}
nav.snav--index a.on{font-weight:700}
nav.snav--index a.on i{color:var(--accent)}
nav.snav--index a.on span{background:linear-gradient(transparent 62%,color-mix(in srgb,var(--accent) 22%,transparent) 0)}

/* 4 소프트 칩 */
nav.snav--chip{gap:6px;padding:10px 0}
nav.snav--chip a{padding:7px 14px;border-radius:999px;background:color-mix(in srgb,var(--text-primary,#111) 6%,transparent)}
nav.snav--chip a i{display:none}
nav.snav--chip a:hover{background:color-mix(in srgb,var(--text-primary,#111) 10%,transparent)}
nav.snav--chip a.on{background:var(--accent);color:#fff;font-weight:600}

/* 5 플로팅 바 */
nav.snav--glass{top:8px;padding:5px;gap:2px;border-radius:16px;
 background:color-mix(in srgb,var(--surface-1,#fff) 86%,transparent);-webkit-backdrop-filter:saturate(1.8) blur(16px);backdrop-filter:saturate(1.8) blur(16px);
 border:1px solid color-mix(in srgb,var(--border,#e5e5e5) 80%,transparent);box-shadow:0 6px 20px rgba(0,0,0,.08)}
nav.snav--glass a{padding:7px 13px;border-radius:11px}
nav.snav--glass a i{display:none}
nav.snav--glass a.on{color:var(--accent);background:color-mix(in srgb,var(--accent) 13%,transparent)}
"""

_JS = r"""<script>
(function(){try{if(window.top!==window.self)document.documentElement.classList.add('embed');}catch(e){document.documentElement.classList.add('embed');}
 var nav=document.querySelector('nav.snav');if(!nav)return;var S=__STYLES__;
 try{var q=new URLSearchParams(location.search).get('nav');if(q&&S.indexOf(q)>=0)nav.className='snav snav--'+q;}catch(e){}
 var links=[].filter.call(nav.querySelectorAll('a[href^="#"]'),function(a){return document.getElementById(a.getAttribute('href').slice(1));});
 links.forEach(function(a,k){var t=a.textContent.replace(/\s+/g,' ').trim(),m=t.match(/^([①-⑳])\s*/);
  var n=m?m[1].charCodeAt(0)-0x245F:k+1,lab=m?t.slice(m[0].length):t,i=document.createElement('i'),s=document.createElement('span');
  i.textContent=(n<10?'0':'')+n;s.textContent=lab;a.textContent='';a.appendChild(i);a.appendChild(s);a.title=lab;});
 var secs=links.map(function(a){return document.getElementById(a.getAttribute('href').slice(1));}),cur=-1,lock=0,raf=0;
 function setH(){document.documentElement.style.setProperty('--snav-h',(nav.offsetHeight+(parseFloat(getComputedStyle(nav).top)||0))+'px');}
 function on(k){if(k===cur)return;cur=k;links.forEach(function(a,j){a.classList.toggle('on',j===k);if(j===k)a.setAttribute('aria-current','true');else a.removeAttribute('aria-current');});
  var a=links[k];if(a&&nav.scrollWidth>nav.clientWidth){var x=a.offsetLeft-(nav.clientWidth-a.offsetWidth)/2;try{nav.scrollTo({left:x,behavior:'smooth'});}catch(e){nav.scrollLeft=x;}}}
 function spy(){raf=0;if(Date.now()<lock)return;var y=nav.getBoundingClientRect().bottom+24,k=0;
  for(var j=0;j<secs.length;j++){if(secs[j].offsetParent!==null&&secs[j].getBoundingClientRect().top<=y)k=j;}
  if(window.innerHeight+window.scrollY>=document.documentElement.scrollHeight-4){for(j=secs.length-1;j>=0;j--){if(secs[j].getBoundingClientRect().top<window.innerHeight){k=Math.max(k,j);break;}}}
  on(k);}
 nav.addEventListener('click',function(e){var a=e.target.closest('a');if(!a||links.indexOf(a)<0)return;e.preventDefault();
  var k=links.indexOf(a);on(k);lock=Date.now()+700;secs[k].scrollIntoView({behavior:'smooth',block:'start'});
  try{history.replaceState(null,'','#'+secs[k].id);}catch(e2){}});
 window.addEventListener('scroll',function(){if(!raf)raf=requestAnimationFrame(spy);},{passive:true});
 window.addEventListener('resize',function(){setH();spy();});
 setH();spy();
})();
</script>"""


def inject(page: str, style: str | None = None) -> str:
    """첫 <nav> 를 대분류 탭으로 꾸밉니다. nav 가 없으면 페이지를 그대로 돌려줍니다."""
    style = style if style in STYLES else STYLE
    i = page.find("<nav")
    if i < 0:
        return page
    j = page.find(">", i)
    page = page[:i] + f'<nav class="snav snav--{style}" aria-label="대분류"' + page[j:]
    page = page.replace("</style>", _CSS + "</style>", 1)
    js = _JS.replace("__STYLES__", json.dumps(list(STYLES)))
    return page.replace("</body>", js + "\n</body>", 1) if "</body>" in page else page + js
