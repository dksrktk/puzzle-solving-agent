"""Puzzle tools. This module never imports a solver or loads a solution."""
import copy
import json
from pathlib import Path

STATES = {'unknown': -1, 'cross': 0, 'line': 1}
INCREMENTAL_MARK_LIMIT = 8

INCREMENTAL_INSTRUCTION='''Work incrementally: decide a small set of edge changes, mark it, then inspect the feedback before deciding the next set. Do not plan an entire finished board before your first mark.
Each mark call may contain at most 8 edge updates, including erasures and crosses. Larger batches are rejected without changes.
If local violations are reported, repair them before extending the solution elsewhere. Until they are cleared, mark may only edit the returned repair_edges (boundaries or incident edges of currently violated constraints); checkpoint and submit are blocked. You may still observe, write notes, or restore a previously saved board.
Invalid puzzle markings remain on the board for you to repair. A locally valid marking is not guaranteed to be correct.'''

PROGRESS_INSTRUCTION='''Before each tool call, write a public solution record with these labels:
Observation: identify the current working region, its relevant face/edge/vertex IDs, visible clues, markings, and feedback.
Basis: explain the task-relevant evidence and rules supporting the proposed changes, including the premises that make a line or cross forced. Give enough detail for a reader to check the deduction; group changes only when they share the stated justification.
Assumptions: distinguish established deductions from revisable starting marks or tentative choices. Identify the assumptions used by this action and the conflict that would require revising them; say when no new assumption is needed.
Choice: state the current objective and why this region or approach is useful now.
Action: describe the proposed tool action and connect its changes to the stated evidence or assumption.
Update: explain what the preceding feedback changes or supports, naming any earlier assumption or decision being revised and why. Say "initial action" on the first step. State whether local propagation continues, a conflict is being repaired, or the region is finished.
There is no one-sentence limit. Use as many sentences, equations, or short lists as needed to make the public solution record checkable, without padding or inventing explanations. This is a task-facing explanation, not a transcript of private internal deliberation. Write it before seeing the action's result, then use the tool; use the record as working context for subsequent actions. For native subagent requests, put the complete record in the progress field.'''

def integer(value):
    return type(value) is int

class Puzzle:
    def __init__(self, source):
        # Explicit projection: generated JSON also contains private solutions/traces.
        self.vertices = copy.deepcopy(source['vertices'])
        self.edges = copy.deepcopy(source['edges'])
        self.faces = copy.deepcopy(source['faces'])
        self.face_edges = copy.deepcopy(source['face_edges'])
        self.clues = {}
        for key,n in source['clues'].items():
            if str(key).isdigit():
                face = int(key)
            else:
                face = 0
                for c in key:
                    if not 'A'<=c<='Z':
                        raise ValueError('Invalid face label')
                    face = face*26+ord(c)-64
                face -= 1
            self.clues[face] = n
        if not self.edges or len(self.faces)!=len(self.face_edges):
            raise ValueError('Invalid graph')
        canonical = set()
        for ends in self.edges:
            if len(ends)!=2 or any(not integer(v) or not 0<=v<len(self.vertices) for v in ends) or ends[0]==ends[1]:
                raise ValueError('Invalid edge')
            edge=tuple(sorted(ends))
            if edge in canonical:
                raise ValueError('Duplicate edge')
            canonical.add(edge)
        for face,es in zip(self.faces,self.face_edges):
            if len(face)<3 or len(set(face))!=len(face) or len(face)!=len(es):
                raise ValueError('Invalid face')
            for i,e in enumerate(es):
                if not integer(e) or not 0<=e<len(self.edges) or set(self.edges[e])!={face[i],face[(i+1)%len(face)]}:
                    raise ValueError('Invalid face boundary')
        for f,n in self.clues.items():
            if not 0<=f<len(self.faces) or not integer(n) or not 0<=n<=len(self.faces[f]):
                raise ValueError('Invalid clue')
        self.incident = [[e for e,ends in enumerate(self.edges) if v in ends] for v in range(len(self.vertices))]

    @classmethod
    def read(cls,path):
        return cls(json.loads(Path(path).read_text(encoding='utf-8')))

    def public(self):
        return {'vertices':self.vertices,'edges':self.edges,'faces':self.faces,
                'face_edges':self.face_edges,'clues':self.clues}

class Environment:
    def __init__(self,puzzle,token_count,note_budget=2048,notes='',incremental=False):
        self.puzzle=puzzle
        self.token_count=token_count
        self.note_budget=note_budget
        self.notes=''
        self.state=[-1]*len(puzzle.edges)
        self.checkpoints={}
        self.solved=False
        self.incremental=incremental
        self.write_notes(notes)

    def repair_context(self):
        violations=self.violations()
        edges=set()
        for violation in violations:
            edges.update(self.puzzle.face_edges[violation['face']] if 'face' in violation
                         else self.puzzle.incident[violation['vertex']])
        return {'repair_required':bool(violations),'repair_edges':sorted(edges),'violations':violations}

    def violations(self):
        result=[]
        for f,n in self.puzzle.clues.items():
            values=[self.state[e] for e in self.puzzle.face_edges[f]]
            lines,unknown=values.count(1),values.count(-1)
            if lines>n:
                result.append({'kind':'face_excess','face':f,'required':n,'lines':lines})
            elif lines+unknown<n:
                result.append({'kind':'face_shortage','face':f,'required':n,'lines':lines,'unknown':unknown})
        for v,edges in enumerate(self.puzzle.incident):
            values=[self.state[e] for e in edges]
            lines,unknown=values.count(1),values.count(-1)
            if lines>2:
                result.append({'kind':'vertex_branch','vertex':v,'lines':lines})
            elif lines==1 and unknown==0:
                result.append({'kind':'vertex_dead_end','vertex':v})
        return result

    def observe(self,face_ids):
        if face_ids is not None and (not isinstance(face_ids,list) or any(not integer(f) or not 0<=f<len(self.puzzle.faces) for f in face_ids)):
            raise ValueError('face_ids must be null or valid face indices')
        faces=list(range(len(self.puzzle.faces))) if face_ids is None else sorted(set(face_ids))
        vertices=sorted({v for f in faces for v in self.puzzle.faces[f]})
        # Include all incident edges so the requested vertices are not misleadingly truncated.
        edges=sorted({e for v in vertices for e in self.puzzle.incident[v]})
        names={v:k for k,v in STATES.items()}
        return {'faces':[{'id':f,'vertices':self.puzzle.faces[f],'edges':self.puzzle.face_edges[f],
                          'clue':self.puzzle.clues.get(f)} for f in faces],
                'vertices':[{'id':v,'position':self.puzzle.vertices[v],'edges':self.puzzle.incident[v]} for v in vertices],
                'edges':[{'id':e,'vertices':self.puzzle.edges[e],'state':names[self.state[e]]} for e in edges],
                'notes':self.notes,'checkpoints':list(self.checkpoints),'violations':self.violations()}

    def mark(self,updates):
        if not isinstance(updates,list):
            raise ValueError('updates must be a list')
        if self.incremental and len(updates)>INCREMENTAL_MARK_LIMIT:
            raise ValueError('At most 8 updates per mark. No changes applied; choose a small batch and inspect feedback.')
        seen=set()
        for item in updates:
            if not isinstance(item,dict) or set(item)!={'edge','state'}:
                raise ValueError('Each update requires edge and state only')
            e=item['edge']
            if not integer(e) or not 0<=e<len(self.state) or e in seen or item['state'] not in STATES:
                raise ValueError('Invalid or duplicate edge, or invalid state')
            seen.add(e)
        if self.incremental:
            repair=self.repair_context()
            if repair['repair_required'] and not seen<=set(repair['repair_edges']):
                raise ValueError('Repair existing violations first. Only repair_edges may be changed; no changes applied.')
        for item in updates:
            self.state[item['edge']]=STATES[item['state']]
        return {'applied':len(updates),'violations':self.violations()}

    def write_notes(self,text):
        if not isinstance(text,str):
            raise ValueError('text must be a string')
        count=self.token_count(text)
        if count>self.note_budget:
            raise ValueError(f'Note exceeds limit: {count} tokens; limit {self.note_budget}. Rewrite it yourself.')
        self.notes=text
        return {'tokens':count,'limit':self.note_budget}

    def checkpoint(self,name):
        if self.incremental and self.violations():
            raise ValueError('Repair existing violations before saving a checkpoint.')
        if not isinstance(name,str) or not 1<=len(name)<=80:
            raise ValueError('Checkpoint name must be 1..80 characters')
        if name in self.checkpoints:
            raise ValueError('Checkpoint already exists; use a new name')
        self.checkpoints[name]=self.state.copy()
        return {'saved':name}

    def restore(self,name):
        if not isinstance(name,str) or name not in self.checkpoints:
            raise ValueError('Unknown checkpoint')
        self.state=self.checkpoints[name].copy()
        return {'restored':name,'state':self.state.copy(),'violations':self.violations()}

    def submit(self):
        if self.incremental and self.violations():
            raise ValueError('Repair existing violations before submitting.')
        # Unmarked and crossed edges are both unused in a submitted loop.
        chosen={e for e,x in enumerate(self.state) if x==1}
        good=bool(chosen) and all(sum(e in chosen for e in self.puzzle.face_edges[f])==n for f,n in self.puzzle.clues.items())
        active={v for v,es in enumerate(self.puzzle.incident) if chosen.intersection(es)}
        good=good and all(len(chosen.intersection(self.puzzle.incident[v]))==2 for v in active)
        if good:
            seen={next(iter(active))}
            todo=list(seen)
            while todo:
                v=todo.pop()
                for e in self.puzzle.incident[v]:
                    if e in chosen:
                        a,b=self.puzzle.edges[e]
                        w=a^b^v
                        if w not in seen:
                            seen.add(w)
                            todo.append(w)
            good=seen==active
        self.solved=bool(good)
        return {'success':self.solved}

    def execute(self,name,args):
        fields={'observe':{'face_ids'},'mark':{'updates'},'write_notes':{'text'},
                'checkpoint':{'name'},'restore':{'name'},'submit':set()}
        try:
            if name not in fields or not isinstance(args,dict) or set(args)!=fields[name]:
                raise ValueError('Unknown tool or invalid argument fields')
            result={'ok':True,**getattr(self,name)(**args)}
        except (ValueError,TypeError) as e:
            result={'ok':False,'error':str(e)}
        if self.incremental:
            result.update(self.repair_context())
        return result

def schema(name,description,properties):
    return {'type':'function','name':name,'description':description,'strict':True,
            'parameters':{'type':'object','properties':properties,'required':list(properties),'additionalProperties':False}}

TOOLS=[
    schema('observe','Read the board or listed faces and their incident edges; null means the whole board.',
           {'face_ids':{'type':['array','null'],'items':{'type':'integer'}}}),
    schema('mark','Apply all changes together, then report visible local rule violations. Changes remain even if invalid.',
           {'updates':{'type':'array','items':{'type':'object','properties':{'edge':{'type':'integer'},
           'state':{'type':'string','enum':list(STATES)}},'required':['edge','state'],'additionalProperties':False}}}),
    schema('write_notes','Replace your free notes. An oversized note is rejected, not truncated.',{'text':{'type':'string'}}),
    schema('checkpoint','Save the current board under a new name.',{'name':{'type':'string'}}),
    schema('restore','Restore only the board. Notes, conversation, feedback and spent budget remain.',{'name':{'type':'string'}}),
    schema('submit','Check whether the selected lines form a correct complete solution. Failure does not end the puzzle.',{})]

INSTRUCTIONS='''Solve the supplied loop puzzle using the available tools, within the stated budget.
Each numbered face must have exactly that many of its boundary edges selected. Blank faces have no count constraint.
Selected edges must form exactly one nonempty closed loop with no branching or self-touching. At each vertex the number
of selected incident edges is zero or two. Edges may be line, cross (unused), or unknown. On submission only line edges
are selected; unknown edges count as unused. All IDs are zero-based indices. Coordinates and face boundary lists describe
the board. Use mark to make any number of simultaneous changes, including erasures. After each batch the environment
reports locally impossible face counts or vertex degrees; these changes are retained for you to edit. It does not tell
you whether a locally valid choice agrees with the hidden solution. You may use the free notes and named board checkpoints.
Restoring a checkpoint changes only the board, not notes, conversation, prior feedback, or the budget.
No calculator, solver, code execution, file access or external information tool is available. Submit your completed loop.
After a successful submission you may update your free notes once, then stop.'''
