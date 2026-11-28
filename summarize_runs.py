"""Build an offline index and a factual results table for a completed batch."""
from pathlib import Path
import html
import json
import sys

def summarize(batch):
    batch=Path(batch)
    results=[]
    for path in sorted(batch.glob('*/summary.json')):
        s=json.loads(path.read_text(encoding='utf-8'))
        events=[json.loads(x) for x in (path.parent/'events.jsonl').read_text(encoding='utf-8').splitlines()]
        tools=[e for e in events if e['kind']=='tool']
        result={'run':path.parent.name,**s,
                'mode':{'numeric':'숫자-정보','image':'이미지'}[s['config'].get('input_mode','numeric')],
                'observations':sum(e['name']=='observe' for e in tools),
                'checkpoints':sum(e['name']=='checkpoint' for e in tools),
                'violation_batches':sum(bool(e['result'].get('violations')) for e in tools)}
        if s['status']=='model_incomplete' and s['output_tokens']>=s['config']['output_token_budget']:
            result['display_status']='생성 토큰 한도'
        else:
            result['display_status']={'solved':'성공','output_budget':'생성 토큰 한도','input_budget':'입력 토큰 한도',
                                      'time_budget':'시간 한도','model_stopped':'모델 종료'}.get(s['status'],s['status'])
        results.append(result)
    rows=[]
    md=['# GPT-6.2 Astra 예비 풀이 결과','',
        f'완료된 시행 {len(results)}회. 모델·예산·입력 모드·진행 메시지 조건은 각 시행의 summary.json에 기록했다. 외부 솔버·코드 실행은 제공하지 않았다.','',
        '| 시행 | 모드 | 면 | 결과 | 시간(초) | 생성 토큰 | 표시한 변 | 잘못된 표시 | 복원 | 노트 토큰 |',
        '|---|---|---:|---|---:|---:|---:|---:|---:|---:|']
    for s in results:
        name=html.escape(s['run'])
        href=name+'/replay.html'
        links=f'<a href="{href}">{name}</a><br><a href="{name}/progress.txt">진행 메시지</a> · <a href="{name}/notes.txt">노트</a>'
        if (batch/s['run']/'board-initial.png').exists():
            links+=f' · <a href="{name}/board-initial.png">입력 이미지</a>'
        cells=[links,s['mode'],str(s['faces']),html.escape(s['display_status']),
               f'{s["seconds"]:.1f}',f'{s["output_tokens"]:,}',f'{s["assigned"]}/{s["edges"]}',
               str(s['incorrect_assigned']),str(s['restore_calls']),str(s['notes_tokens'])]
        rows.append('<tr>'+''.join('<td>'+x+'</td>' for x in cells)+'</tr>')
        md.append(f'| [{s["run"]}]({s["run"]}/replay.html) | {s["mode"]} | {s["faces"]} | {s["display_status"]} | {s["seconds"]:.1f} | {s["output_tokens"]:,} | {s["assigned"]}/{s["edges"]} | {s["incorrect_assigned"]} | {s["restore_calls"]} | {s["notes_tokens"]} |')
    total_input=sum(s['input_tokens'] for s in results)
    total_output=sum(s['output_tokens'] for s in results)
    md += ['',f'전체 입력 {total_input:,}토큰, 생성 {total_output:,}토큰. 생성 사용량에는 추론 토큰이 포함된다.',
           '', '표시한 변은 선과 ×를 명시한 변의 수다. 미정 변은 제출 시 미사용으로 해석하므로, 성공한 시행에서도 모든 변이 표시될 필요는 없다.',
           '', '같은 보드의 반복이며 다양한 문제에 대한 일반 성공률은 아니다. 장기 노트 계승 효과와 상위 규칙의 자발적 발견 여부는 이 예비 실험으로 판정하지 않는다.']
    (batch/'RESULTS.md').write_text('\n'.join(md)+'\n',encoding='utf-8')
    page='''<!doctype html><html lang="ko"><meta charset="utf-8"><title>슬리더링크 LLM 실험 결과</title><style>body{max-width:1300px;margin:40px auto;padding:0 24px;background:#f3f3ed;color:#18343c;font:16px system-ui}h1{font-size:28px}table{border-collapse:collapse;background:white;width:100%}th,td{padding:13px;text-align:left;border-bottom:1px solid #d6e0de}a{color:#087f74}p{line-height:1.7}.scroll{overflow:auto}</style><h1>GPT-6.2 Astra · 슬리더링크 예비 실험</h1><p>각 보드 3회 · 새 대화 · 빈 노트 · reasoning high · 회당 생성 16,384토큰<br>시행 이름을 누르면 보드·피드백·노트의 시간 흐름을 볼 수 있습니다.</p><div class="scroll"><table><thead><tr><th>시행 / 리플레이</th><th>면</th><th>결과</th><th>시간(초)</th><th>생성 토큰</th><th>표시한 변</th><th>잘못된 표시</th><th>복원</th><th>노트 토큰</th></tr></thead><tbody>ROWS</tbody></table></div><p>표시한 변 = 선 또는 ×를 명시한 변. 미정 변은 제출 시 미사용으로 취급합니다.<br>동일한 보드의 반복 실험이며 일반 성공률이나 장기 학습 효과를 의미하지 않습니다.</p><p><a href="RESULTS.md">결과 기록</a> · <a href="analysis.json">분석 데이터</a></p></html>'''
    page=page.replace('각 보드 3회 · 새 대화 · 빈 노트 · reasoning high · 회당 생성 16,384토큰',f'완료된 시행 {len(results)}회 · 모드별 보드·진행 메시지·노트 비교')
    page=page.replace('<th>면</th>','<th>모드</th><th>면</th>')
    (batch/'index.html').write_text(page.replace('ROWS',''.join(rows)),encoding='utf-8')
    (batch/'analysis.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps([{k:s[k] for k in ('run','faces','display_status','seconds','output_tokens','assigned',
                     'incorrect_assigned','restore_calls','notes_tokens','observations','checkpoints','violation_batches')} for s in results],ensure_ascii=False,indent=2))

if __name__=='__main__':
    summarize(sys.argv[1])
