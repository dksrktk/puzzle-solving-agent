"""Generate a larger unique irregular Slitherlink; reuse pilot local inference.

python larger.py. Standard library for solving; installed Pillow for images.
"""
from collections import Counter
from pathlib import Path
import json
import random
import time
import pilot as p

OUT = Path(__file__).resolve().parent

class SearchLimit(Exception):
    pass

def solve(clues, limit=2, node_limit=200000, reverse=False, connected=True):
    groups = [(p.FACE_EDGES[f],{n}) for f,n in clues.items()]
    groups += [(es,{0,2}) for es in p.INCIDENT]
    weights = [sum(e in es for es,_ in groups) for e in range(p.N)]
    solutions = []
    nodes = 0

    def reduce(state):
        while True:
            changed = False
            for es,allowed in groups:
                unknown = [e for e in es if state[e]<0]
                used = sum(state[e]==1 for e in es)
                counts = [n-used for n in allowed if used<=n<=used+len(unknown)]
                if not counts:
                    return False
                if unknown and (max(counts)==0 or min(counts)==len(unknown)):
                    value = int(min(counts)==len(unknown))
                    for e in unknown:
                        state[e]=value
                    changed = True
            if changed:
                continue
            if connected:
                # A completed cycle must be the entire solution; no other selected edge is allowed.
                remaining = {v for v,es in enumerate(p.INCIDENT) if any(state[e]==1 for e in es)}
                cycle = False
                while remaining:
                    root = next(iter(remaining))
                    seen,todo = {root},[root]
                    while todo:
                        v = todo.pop()
                        for e in p.INCIDENT[v]:
                            if state[e]==1:
                                a,b = p.EDGES[e]
                                w = a ^ b ^ v
                                if w not in seen:
                                    seen.add(w)
                                    todo.append(w)
                    if all(sum(state[e]==1 for e in p.INCIDENT[v])==2 for v in seen):
                        if any(state[e]==1 and a not in seen for e,(a,b) in enumerate(p.EDGES)):
                            return False
                        cycle = True
                        break
                    remaining -= seen
                if cycle and -1 in state:
                    for e,x in enumerate(state):
                        if x<0:
                            state[e]=0
                    continue
            return True

    def visit(state):
        nonlocal nodes
        nodes += 1
        if nodes>node_limit:
            raise SearchLimit()
        if not reduce(state):
            return
        if -1 not in state:
            mask = sum(1<<e for e,x in enumerate(state) if x==1)
            if (p.valid_loop(mask) if connected else mask!=0):
                solutions.append(mask)
            return
        candidates = []
        for es,allowed in groups:
            unknown = [e for e in es if state[e]<0]
            if unknown:
                candidates.append(unknown)
        narrow = min(candidates,key=len)
        edge = max(narrow,key=lambda e:(weights[e],-e if reverse else e))
        for value in ([1,0] if reverse else [0,1]):
            branch = state.copy()
            branch[edge]=value
            visit(branch)
            if len(solutions)>=limit:
                return
    visit([-1]*p.N)
    return solutions,nodes

def make_graph(seed, width=7, split_count=12, merge_count=14):
    rng = random.Random(seed)
    points = [(x+rng.uniform(-.16,.16),y+rng.uniform(-.16,.16))
              for y in range(width+1) for x in range(width+1)]
    faces = []
    splits = set(rng.sample(range(width*width),split_count))
    for y in range(width):
        for x in range(width):
            a = y*(width+1)+x
            f = [a,a+1,a+width+2,a+width+1]
            if y*width+x in splits:
                faces += [[f[0],f[1],f[2]],[f[0],f[2],f[3]]]
            else:
                faces.append(f)
    def edges(f):
        return {tuple(sorted((a,b))) for a,b in zip(f,f[1:]+f[:1])}
    for _ in range(merge_count):
        pairs = [(a,b) for a in range(len(faces)) for b in range(a+1,len(faces))
                 if 5<=len(faces[a])+len(faces[b])-2<=6
                 and len(set(faces[a])&set(faces[b]))==2
                 and len(edges(faces[a])&edges(faces[b]))==1]
        a,b = rng.choice(pairs)
        boundary = edges(faces[a]) ^ edges(faces[b])
        adj = {}
        for u,v in boundary:
            adj.setdefault(u,[]).append(v)
            adj.setdefault(v,[]).append(u)
        merged = [min(adj)]
        previous = None
        while True:
            u = merged[-1]
            v = next(v for v in sorted(adj[u]) if v!=previous)
            if v==merged[0]:
                break
            merged.append(v)
            previous=u
        faces = [f for i,f in enumerate(faces) if i not in (a,b)]+[merged]
    faces.sort(key=lambda f:(round(sum(points[v][1] for v in f)/len(f),1),
                             sum(points[v][0] for v in f)/len(f)))
    p.POINTS,p.FACES = points,faces
    p.EDGES = sorted(set().union(*(edges(f) for f in faces)))
    p.FACE_EDGES = [[p.EDGES.index(tuple(sorted((a,b)))) for a,b in zip(f,f[1:]+f[:1])] for f in faces]
    p.INCIDENT = [[e for e,ends in enumerate(p.EDGES) if v in ends] for v in range(len(points))]
    p.FMASK = [sum(1<<e for e in es) for es in p.FACE_EDGES]
    p.N = len(p.EDGES)
    p.PAIR_CACHE.clear()
    p.geometry_check()

def targets(seed):
    rng = random.Random(seed)
    mask = rng.choice(p.FMASK)
    for step in range(8000):
        candidate = mask ^ rng.choice(p.FMASK)
        if not p.valid_loop(candidate):
            continue
        length = candidate.bit_count()
        old = mask.bit_count()
        if length>old or rng.random()<(.65 if old<60 else .92):
            mask=candidate
        if step%100==0 and 55<=mask.bit_count()<=85:
            yield mask

def render(data, prefix='larger'):
    from PIL import Image, ImageDraw, ImageFont
    fontpath = 'C:/Windows/Fonts/malgun.ttf'
    boldpath = 'C:/Windows/Fonts/malgunbd.ttf'
    def font(size,bold=False):
        return ImageFont.truetype(boldpath if bold else fontpath,size)
    def label_position(poly):
        center = (sum(x for x,y in poly)/len(poly),sum(y for x,y in poly)/len(poly))
        sides = list(zip(poly,poly[1:]+poly[:1]))
        def clearance(point):
            x,y=point
            inside=False
            distances=[]
            for (ax,ay),(bx,by) in sides:
                if (ay>y)!=(by>y) and x<(bx-ax)*(y-ay)/(by-ay)+ax:
                    inside=not inside
                t=max(0,min(1,((x-ax)*(bx-ax)+(y-ay)*(by-ay))/((bx-ax)**2+(by-ay)**2)))
                distances.append((x-ax-t*(bx-ax))**2+(y-ay-t*(by-ay))**2)
            return min(distances) if inside else -1
        if clearance(center)>=28**2:
            return center
        # Concave merged faces can put the arithmetic center beside an edge.
        candidates=[center]+[(x,y) for x in range(int(min(x for x,y in poly)),int(max(x for x,y in poly)),8)
                             for y in range(int(min(y for x,y in poly)),int(max(y for x,y in poly)),8)]
        return max(candidates,key=clearance)
    width = round(max(x for x,y in p.POINTS))
    image_width, image_height = width*150+190, width*150+310
    for mode in ('puzzle','progress','solution'):
        im = Image.new('RGB',(image_width,image_height),'#f4f3ed')
        d = ImageDraw.Draw(im)
        title = {'puzzle':'불규칙 슬리더링크 · 확대 예제',
                 'progress':'두 면 결합 추론 후 남은 상태',
                 'solution':'검증된 유일한 정답'}[mode]
        d.text((60,35),title,font=font(37,True),fill='#172f35')
        d.text((60,94),f"{len(p.FACES)}개 면 · {p.N}개 변 · 단서 {len(data['clues'])}개 · 유일해 검증 완료",
               font=font(24),fill='#596d72')
        points = [(90+x*150,185+y*150) for x,y in p.POINTS]
        for face in p.FACES:
            d.polygon([points[v] for v in face],fill='#fcfdfc')
        for e,(a,b) in enumerate(p.EDGES):
            d.line((points[a],points[b]),fill='#95a9af',width=3)
        state = (data['pair_state'] if mode=='progress' else
                 [int(e in data['solution_edges']) for e in range(p.N)] if mode=='solution'
                 else [-1]*p.N)
        for e,(a,b) in enumerate(p.EDGES):
            if state[e]==1:
                d.line((points[a],points[b]),fill='#087f74',width=8)
            elif state[e]==0 and mode=='progress':
                x,y = ((points[a][0]+points[b][0])/2,(points[a][1]+points[b][1])/2)
                d.ellipse((x-12,y-12,x+12,y+12),fill='#fcfdfc')
                d.line((x-7,y-7,x+7,y+7),fill='#bd5143',width=3)
                d.line((x-7,y+7,x+7,y-7),fill='#bd5143',width=3)
        for x,y in points:
            d.ellipse((x-4,y-4,x+4,y+4),fill='#172f35')
        for f,face in enumerate(p.FACES):
            if str(f) not in data['clues']:
                continue
            x,y = label_position([points[v] for v in face])
            d.text((x,y),str(data['clues'][str(f)]),font=font(38,True),anchor='mm',fill='#152f35')
        text = {'puzzle':'숫자만큼 변을 선택해, 분기 없이 하나의 닫힌 고리를 만드세요.',
                'progress':f"확정 {data['pair_fixed']}/{p.N}개 · 미확정 {p.N-data['pair_fixed']}개 — 초록 선 / 빨간 ×",
                'solution':f"고리에 사용하는 변 {len(data['solution_edges'])}개 · 두 탐색 순서로 유일해 재확인"}[mode]
        d.text((60,image_height-70),text,font=font(24),fill='#596d72')
        im.save(OUT/f'{prefix}-{mode}.png')

def main():
    started = time.perf_counter()
    # Cross-check the new branching solver against the independent exhaustive small-board enumerator.
    expected = p.enumerate_boundaries()
    found,_ = solve({},limit=10000)
    assert set(found)==expected and len(found)==len(expected)
    print('Small-board solver check: all 327 cycles agree.',flush=True)
    seed = 20261128
    make_graph(seed)
    print('Graph:',len(p.FACES),'faces',p.N,'edges',Counter(map(len,p.FACES)),flush=True)
    rng = random.Random(seed)
    best = None
    for attempt,target in enumerate(targets(seed)):
        if attempt>=14:
            break
        clues = {f:(target&fm).bit_count() for f,fm in enumerate(p.FMASK)}
        solutions,_ = solve(clues)
        if solutions != [target]:
            continue
        order = list(clues)
        rng.shuffle(order)
        order.sort(key=lambda f:clues[f]!=0)
        for f in order:
            trial = {g:n for g,n in clues.items() if g!=f}
            try:
                solutions,_ = solve(trial,node_limit=12000)
            except SearchLimit:
                continue
            if solutions==[target]:
                clues=trial
        basic,bt = p.propagate(clues)
        pair,pt = p.propagate(clues,True)
        assert pair is not None and all(x<0 or x==(target>>e&1) for e,x in enumerate(pair))
        nb,np = sum(x>=0 for x in basic),sum(x>=0 for x in pair)
        print('Candidate',attempt+1, 'clues',len(clues),'basic',nb,'pairs',np,'/',p.N,flush=True)
        score = (0<np-nb and p.N-np>=25,np-nb,p.N-np)
        if best is None or score>best[0]:
            best = score,target,clues,basic,pair,bt,pt
        if score[0] and np-nb>=15:
            break
    assert best and best[0][0], 'No sufficiently demanding candidate'
    _,target,clues,basic,pair,bt,pt = best
    solutions,nodes = solve(clues)
    cross,other_nodes = solve(clues,reverse=True)
    assert solutions==cross==[target]
    relaxed,relaxed_nodes = solve(clues,connected=False)
    assert len(relaxed)==2 and any(not p.valid_loop(mask) for mask in relaxed)
    removal = {}
    for f in clues:
        found,_ = solve({g:n for g,n in clues.items() if g!=f})
        removal[f] = len(found)
    assert all(n==2 for n in removal.values())
    data = {'seed':seed,'vertices':p.POINTS,'edges':p.EDGES,'faces':p.FACES,
            'face_edges':p.FACE_EDGES,'clues':{str(f):n for f,n in clues.items()},
            'face_size_counts':dict(Counter(map(len,p.FACES))),
            'solution_count':1,'solution_edges':[e for e in range(p.N) if target>>e&1],
            'basic_fixed':sum(x>=0 for x in basic),'pair_fixed':sum(x>=0 for x in pair),
            'basic_state':basic,'pair_state':pair,'basic_trace':bt,'pair_trace':pt,
            'proof_search_nodes':nodes,'reverse_order_search_nodes':other_nodes,
            'relaxed_solution_count_capped_at_2':len(relaxed),
            'relaxed_example_edge_sets':[[e for e in range(p.N) if mask>>e&1] for mask in relaxed],
            'clue_removal_counts_capped_at_2':removal,
            'elapsed_seconds':round(time.perf_counter()-started,2)}
    (OUT/'larger-results.json').write_text(json.dumps(data,indent=2),encoding='utf-8')
    render(data)
    print('RESULT',json.dumps({k:v for k,v in data.items() if k in
          ('solution_count','basic_fixed','pair_fixed','proof_search_nodes',
           'reverse_order_search_nodes','relaxed_solution_count_capped_at_2',
           'elapsed_seconds','face_size_counts')}),flush=True)

if __name__=='__main__':
    main()
