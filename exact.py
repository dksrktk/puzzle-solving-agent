"""Bit-set branch-and-propagate solver for the expanded board, no dependencies.

SearchLimit always means UNKNOWN, never uniqueness. An empty, completed search
with exclude=<known solution> proves no different solution exists.
"""
import time
import pilot as p

class SearchLimit(Exception):
    pass

def solve(clues, limit=2, exclude=None, node_limit=1000000, seconds=60,
          reverse=False, connected=True):
    full = (1<<p.N)-1
    groups = [(p.FMASK[f],(n,)) for f,n in clues.items()]
    vmasks = [sum(1<<e for e in es) for es in p.INCIDENT]
    groups += [(mask,(0,2)) for mask in vmasks]
    deadline = time.perf_counter()+seconds
    weights = [sum(bool(mask>>e&1) for mask,_ in groups) for e in range(p.N)]
    solutions = []
    nodes = 0

    def visit(on,off):
        nonlocal nodes
        nodes += 1
        if nodes>node_limit or time.perf_counter()>deadline:
            raise SearchLimit()
        while True:
            old_known = on|off
            for mask,allowed in groups:
                unknown = mask & ~(on|off)
                used = (mask&on).bit_count()
                count = unknown.bit_count()
                counts = [n-used for n in allowed if used<=n<=used+count]
                if not counts:
                    return
                if counts[-1]==0:
                    off |= unknown
                elif counts[0]==count:
                    on |= unknown
            if exclude is not None and not ((on & ~exclude) | (off & exclude)):
                unknown = full & ~(on|off)
                if unknown==0:
                    return
                if unknown.bit_count()==1:
                    if unknown & exclude:
                        off |= unknown
                    else:
                        on |= unknown
            if old_known != on|off:
                continue
            if connected and on:
                # Connected selected components whose every vertex has degree 2
                # cannot later attach to anything else.
                active = {v for v,mask in enumerate(vmasks) if mask&on}
                remaining = active.copy()
                closed = False
                while remaining:
                    root = next(iter(remaining))
                    seen,todo = {root},[root]
                    while todo:
                        v=todo.pop()
                        for e in p.INCIDENT[v]:
                            if on>>e&1:
                                a,b=p.EDGES[e]
                                w=a^b^v
                                if w not in seen:
                                    seen.add(w)
                                    todo.append(w)
                    if all((vmasks[v]&on).bit_count()==2 for v in seen):
                        if seen != active:
                            return
                        closed = True
                        break
                    remaining -= seen
                if closed and (on|off)!=full:
                    off=full^on
                    continue
            break
        if on|off==full:
            if on and (not connected or p.valid_loop(on)):
                solutions.append(on)
            return
        candidates = [mask & ~(on|off) for mask,_ in groups if mask & ~(on|off)]
        narrow = min(candidates,key=int.bit_count)
        edges = [e for e in range(p.N) if narrow>>e&1]
        edge = max(edges,key=lambda e:(weights[e],-e if reverse else e))
        bit = 1<<edge
        values = (1,0) if reverse else (0,1)
        if exclude is not None:
            first = 1-(exclude>>edge&1)
            values = (first,1-first)
        for value in values:
            visit(on|bit,off) if value else visit(on,off|bit)
            if len(solutions)>=limit:
                break
    visit(0,0)
    return solutions,nodes

def load_graph(data):
    p.POINTS,p.FACES = data['vertices'],data['faces']
    p.EDGES,p.FACE_EDGES = data['edges'],data['face_edges']
    p.INCIDENT = [[e for e,ends in enumerate(p.EDGES) if v in ends] for v in range(len(p.POINTS))]
    p.FMASK = [sum(1<<e for e in es) for es in p.FACE_EDGES]
    p.N=len(p.EDGES)
    p.PAIR_CACHE.clear()
