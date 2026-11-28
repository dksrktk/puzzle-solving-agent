"""Self-contained, offline research replay. Never passed to the model."""
import json
from pathlib import Path

def build_replay(directory):
    directory=Path(directory)
    puzzle=json.loads((directory/'puzzle.json').read_text(encoding='utf-8'))
    rows=[json.loads(line) for line in (directory/'events.jsonl').read_text(encoding='utf-8').splitlines()]
    summary=json.loads((directory/'summary.json').read_text(encoding='utf-8'))
    frames=[]
    state=[]
    transcript=['API 제공 추론 요약 — 내부 추론 원문이 아닙니다.\n']
    progress=['모델의 진행 메시지 — API 추론 요약과 별도입니다.\n']
    for row in rows:
        if row['kind']=='response':
            parts=[part['text'] for item in row.get('output',[]) if item.get('type')=='reasoning'
                   for part in item.get('summary',[]) if part.get('type')=='summary_text' and part.get('text')]
            text='\n\n'.join(parts) or '(이 응답에는 추론 요약이 반환되지 않았습니다.)'
            frames.append({'kind':'reasoning_summary','call':row['call'],'elapsed':row['elapsed'],
                           'state':state.copy(),'text':text})
            transcript.append(f'=== 호출 {row["call"]} · {row["elapsed"]:.1f}초 ===\n{text}\n')
            for item in row.get('output',[]):
                if item.get('type')!='message':
                    continue
                text='\n'.join(part['text'] for part in item.get('content',[]) if part.get('type')=='output_text')
                if text:
                    frames.append({'kind':'progress','call':row['call'],'elapsed':row['elapsed'],'state':state.copy(),
                                   'text':text,'phase':item.get('phase')})
                    progress.append(f'=== 호출 {row["call"]} · {row["elapsed"]:.1f}초 ===\n{text}\n')
        elif row['kind']=='progress' and summary.get('config',{}).get('execution')=='codex_subagent':
            frames.append(row)
            progress.append(f'=== 도구 요청 {row["call"]} · {row["elapsed"]:.1f}초 ===\n{row["text"]}\n')
        elif 'state' in row and row['kind'] not in ('reasoning_summary','progress'):
            state=row['state']
            frames.append(row)
    (directory/'reasoning-summary.txt').write_text('\n'.join(transcript),encoding='utf-8')
    (directory/'progress.txt').write_text('\n'.join(progress),encoding='utf-8')
    data=json.dumps({'puzzle':puzzle,'frames':frames,'summary':summary},ensure_ascii=False).replace('<','\\u003c')
    html='''<!doctype html><html lang="ko"><meta charset="utf-8"><title>슬리더링크 풀이 리플레이</title>
<style>body{margin:0;background:#f3f3ed;color:#18343c;font:16px system-ui}header{padding:20px 28px;background:#fff;border-bottom:1px solid #ccd5d4}h1{font-size:24px;margin:0 0 12px}button{padding:8px 13px;border:1px solid #9cacab;border-radius:6px;background:white;color:inherit;cursor:pointer}input{width:min(55vw,800px)}main{display:grid;grid-template-columns:minmax(500px,1fr) 370px;gap:20px;padding:20px}svg{width:100%;background:white;border-radius:12px}aside{background:#fff;padding:18px;overflow:auto;max-height:80vh;border-radius:12px}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:13px}#stats{margin-top:12px;color:#42636d}label{display:block;margin:8px 0}@media(max-width:950px){main{grid-template-columns:1fr}aside{max-height:none}}</style>
<header><h1>슬리더링크 풀이 리플레이</h1><button id="back">← 이전</button> <button id="play">재생</button> <button id="next">다음 →</button>
<input id="seek" type="range" min="0" aria-label="풀이 단계"><span id="position"></span><div id="stats"></div></header>
<main><svg id="board" role="img" aria-label="모델이 표시한 퍼즐 보드"></svg><aside><strong id="event"></strong><h2 style="font-size:18px">모델 진행 메시지</h2><small>접근·막힌 점·방향 전환에 대한 모델의 설명</small><pre id="progress"></pre><h2 style="font-size:18px">API 제공 추론 요약</h2><small>가장 최근 응답의 요약 여부 · 내부 추론 원문 아님</small><pre id="reasoning"></pre><details><summary>도구 호출·피드백</summary><pre id="detail"></pre></details><strong>자유 노트</strong><pre id="notes"></pre><details><summary>실험 요약</summary><pre id="summary"></pre></details></aside></main>
<script id="data" type="application/json">DATA</script><script>
const {puzzle:p,frames,summary}=JSON.parse(document.getElementById('data').textContent);
const ns='http://www.w3.org/2000/svg',svg=document.getElementById('board'),seek=document.getElementById('seek');
const xs=p.vertices.map(v=>v[0]),ys=p.vertices.map(v=>v[1]);
const minx=Math.min(...xs),miny=Math.min(...ys),maxx=Math.max(...xs),maxy=Math.max(...ys);
const pos=p.vertices.map(([x,y])=>[(x-minx)*100+40,(y-miny)*100+40]);
svg.setAttribute('viewBox',`0 0 ${(maxx-minx)*100+80} ${(maxy-miny)*100+80}`);
function el(tag,attrs,text){const n=document.createElementNS(ns,tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);if(text!==undefined)n.textContent=text;svg.appendChild(n);return n;}
seek.max=frames.length-1;let index=0,timer=null;
document.getElementById('summary').textContent=JSON.stringify(summary,null,2);
function render(){const f=frames[index];svg.replaceChildren();const violations=f.result?.violations||[];
 const badFaces=new Set(violations.filter(v=>v.face!==undefined).map(v=>v.face));
 const badVertices=new Set(violations.filter(v=>v.vertex!==undefined).map(v=>v.vertex));
 p.faces.forEach((face,i)=>el('polygon',{points:face.map(v=>pos[v].join(',')).join(' '),fill:badFaces.has(i)?'#ffe0d8':'#fff'}));
 p.edges.forEach(([a,b],e)=>{const [x1,y1]=pos[a],[x2,y2]=pos[b],s=f.state[e];const line=el('line',{x1,y1,x2,y2,stroke:s===1?'#087f74':'#b4c3c6','stroke-width':s===1?4:1.4});const t=document.createElementNS(ns,'title');t.textContent=`edge ${e}: ${s}`;line.appendChild(t);if(s===0)el('text',{x:(x1+x2)/2,y:(y1+y2)/2+4,'text-anchor':'middle',fill:'#c35342','font-size':17},'×');});
 pos.forEach(([cx,cy],v)=>{el('circle',{cx,cy,r:badVertices.has(v)?5:2.3,fill:badVertices.has(v)?'#d33328':'#22404a'});});
 p.faces.forEach((face,i)=>{if(p.clues[i]===undefined)return;const x=face.reduce((s,v)=>s+pos[v][0],0)/face.length,y=face.reduce((s,v)=>s+pos[v][1],0)/face.length;el('text',{x,y:y+8,'text-anchor':'middle','font-size':23,fill:'#18343c','paint-order':'stroke',stroke:'white','stroke-width':3},p.clues[i]);});
 seek.value=index;document.getElementById('position').textContent=` ${index+1} / ${frames.length}`;
 document.getElementById('event').textContent=`${f.elapsed.toFixed(1)}초 · ${f.kind==='reasoning_summary'?'추론 요약 · 호출 '+f.call:f.kind==='progress'?'진행 메시지 · 호출 '+f.call:(f.name||f.kind)}`;
 let progress='(이 시점까지 받은 진행 메시지 없음)';for(let k=index;k>=0;k--){if(frames[k].kind==='progress'){progress=`호출 ${frames[k].call}\n\n${frames[k].text}`;break;}}
 document.getElementById('progress').textContent=progress;
 let reasoning='(이 시점까지 받은 추론 요약 없음)';for(let k=index;k>=0;k--){if(frames[k].kind==='reasoning_summary'){reasoning=`호출 ${frames[k].call}\n\n${frames[k].text}`;break;}}
 document.getElementById('reasoning').textContent=reasoning;
 document.getElementById('detail').textContent=JSON.stringify({arguments:f.arguments,result:f.result,changed:f.changes?.length,research_score:f.research_score},null,2);
 let notes='';for(let k=index;k>=0;k--){if(frames[k].notes!==undefined){notes=frames[k].notes;break;}if(frames[k].initial_notes!==undefined){notes=frames[k].initial_notes;break;}}
 document.getElementById('notes').textContent=notes||'(없음)';
 const calls=summary.model_calls===null?`도구 요청 ${summary.tool_calls}회 · 모델 호출 미측정`:`모델 호출 ${summary.model_calls}회`;
 document.getElementById('stats').textContent=`${summary.faces}개 면 · ${summary.edges}개 변 · ${summary.solved?'해결 성공':summary.status} · ${calls} · 변 수정 ${summary.mark_edge_edits}회 · 되돌리기 ${summary.restore_calls}회`;
}
seek.oninput=()=>{index=+seek.value;render();};document.getElementById('back').onclick=()=>{index=Math.max(0,index-1);render();};document.getElementById('next').onclick=()=>{index=Math.min(frames.length-1,index+1);render();};document.getElementById('play').onclick=()=>{if(timer){clearInterval(timer);timer=null;}else{timer=setInterval(()=>{if(index>=frames.length-1){clearInterval(timer);timer=null;return;}index++;render();},650);}};render();
</script></html>'''
    if summary.get('config',{}).get('input_mode')=='selective':
        html=html.replace('<h1>슬리더링크 풀이 리플레이</h1>',
            '<h1>슬리더링크 풀이 리플레이</h1><p>연구자용 전체 단서 지도입니다. 모델은 단서 없는 개요 PNG와 직접 선택한 구역의 숫자 정보만 받았습니다. 각 observe의 도구 결과에서 실제 조회 범위를 확인할 수 있습니다.</p>')
    (directory/'replay.html').write_text(html.replace('DATA',data),encoding='utf-8')

if __name__=='__main__':
    import sys
    build_replay(sys.argv[1])
