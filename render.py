"""Render the verified example with installed Pillow: python render.py."""
from pathlib import Path
import json
from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent
data = json.loads((OUT/'results.json').read_text(encoding='utf-8'))
FONT = 'C:/Windows/Fonts/malgun.ttf'
BOLD = 'C:/Windows/Fonts/malgunbd.ttf'
def font(size,bold=False):
    return ImageFont.truetype(BOLD if bold else FONT,size)

im = Image.new('RGB',(1800,880),'#f4f3ed')
d = ImageDraw.Draw(im)
d.text((60,34),'불규칙 슬리더링크 — 작은 검증 예제',font=font(36,True),fill='#172f35')
d.text((60,91),'10개 면 · 16개 꼭짓점 · 25개 변 · 숫자 단서 4개',font=font(22),fill='#5b6c70')
titles = ['01  문제','02  두 단서를 결합한 첫 추론','03  유일한 정답']
subtitles = ['숫자 = 그 면에서 사용하는 변의 수', '초록 선: 사용 확정 / 빨간 ×: 사용 불가', '선택된 14개 변이 하나의 고리를 이룸']
for panel in range(3):
    x0 = 35+panel*590
    d.rounded_rectangle((x0,145,x0+560,828),radius=18,fill='white')
    d.text((x0+25,168),titles[panel],font=font(25,True),fill='#172f35')
    d.text((x0+25,211),subtitles[panel],font=font(18),fill='#5b6c70')
    points = [(x0+58+x*148,300+y*148) for x,y in data['vertices']]
    for f,face in enumerate(data['faces']):
        fill = '#f1f5f5'
        if panel==1 and f in (5,8):
            fill = '#fff0cc'
        d.polygon([points[v] for v in face],fill=fill)
    for e,(a,b) in enumerate(data['edges']):
        d.line((points[a],points[b]),fill='#b5c1c3',width=3)
    for f,face in enumerate(data['faces']):
        cx = sum(points[v][0] for v in face)/len(face)
        cy = sum(points[v][1] for v in face)/len(face)
        name = chr(65+f)
        if name in data['clues']:
            d.text((cx,cy-8),str(data['clues'][name]),font=font(38,True),fill='#172f35',anchor='mm')
            d.text((cx,cy+26),name,font=font(16),fill='#6f8084',anchor='mm')
        else:
            d.text((cx,cy),name,font=font(16),fill='#9ca9ac',anchor='mm')
    selected = data['solution_edges'] if panel==2 else [21] if panel==1 else []
    for e in selected:
        a,b = data['edges'][e]
        d.line((points[a],points[b]),fill='#087f74',width=8)
    if panel==1:
        for e in [11,12]:
            a,b = data['edges'][e]
            x,y = ((points[a][0]+points[b][0])/2,(points[a][1]+points[b][1])/2)
            d.ellipse((x-15,y-15,x+15,y+15),fill='white')
            d.line((x-8,y-8,x+8,y+8),fill='#c84a3c',width=4)
            d.line((x-8,y+8,x+8,y-8),fill='#c84a3c',width=4)
        x,y = points[11]
        d.text((x+13,y-9),'P',font=font(21,True),fill='#b77b00')
    for x,y in points:
        d.ellipse((x-4,y-4,x+4,y+4),fill='#172f35')
    notes = ['A~J는 설명용 이름이며 단서가 아님', 'F의 위·왼쪽 변 × → E의 나머지 3변 확정', '327개 가능한 단일 고리 중 정답은 1개']
    d.text((x0+25,785),notes[panel],font=font(18),fill='#5b6c70')
im.save(OUT/'example.png')
print(OUT/'example.png')
