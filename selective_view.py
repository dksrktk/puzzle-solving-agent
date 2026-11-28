"""Global visual overview with explicitly selected local numeric details."""
from harness import Environment, integer

LEGEND='''You receive an overview image of the whole board: gray geometry, green lines, red crosses, and purple F face IDs for navigation. Clue numbers, edge IDs and vertex IDs are hidden in this overview.
Use observe(null) to refresh only the overview. Use observe([face_id]) to inspect one face and all faces sharing an edge with it. The response gives local numeric clues, boundaries, vertices, incident edges and marks, together with the overview. Only one center face may be selected per call; no full detail query is available.
All previous numeric observations and action feedback remain in the conversation. Only the latest overview image is sent, showing the whole geometry and current board. Before marking an edge, inspect a patch that reveals that edge ID. Previously inspected edges remain editable even when you inspect elsewhere. The whole overview refreshes after mark and restore. Local contradiction feedback is unchanged, including references to nearby affected constraints.'''


class SelectiveEnvironment(Environment):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.revealed_edges=set()
        edge_faces=[[] for _ in self.puzzle.edges]
        for f,edges in enumerate(self.puzzle.face_edges):
            for e in edges:
                edge_faces[e].append(f)
        self.patches=[sorted({g for e in edges for g in edge_faces[e]})
                      for edges in self.puzzle.face_edges]

    def observe(self,face_ids):
        if face_ids is None:
            return {'view':'overview','notes':self.notes,'checkpoints':list(self.checkpoints),
                    'violations':self.violations()}
        if (not isinstance(face_ids,list) or len(face_ids)!=1 or not integer(face_ids[0])
                or not 0<=face_ids[0]<len(self.puzzle.faces)):
            raise ValueError('Select exactly one center face: observe([face_id]); null returns only the overview.')
        faces=self.patches[face_ids[0]]
        result=super().observe(faces)
        self.revealed_edges.update(e['id'] for e in result['edges'])
        return {**result,'view':'local_details','focus_face':face_ids[0],'detail_faces':faces}

    def mark(self,updates):
        if isinstance(updates,list):
            for item in updates:
                if isinstance(item,dict) and integer(item.get('edge')) and item['edge'] not in self.revealed_edges:
                    raise ValueError('Inspect a local patch containing this edge before marking it. No changes applied.')
        return super().mark(updates)
