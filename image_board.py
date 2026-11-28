"""Render only public puzzle geometry, clues and the current marks with Pillow."""
import base64
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont

LEGEND='The board is supplied as images. Large black numbers are clues; purple F labels are face IDs; blue E labels are edge IDs; gray V labels are vertex IDs. Use the numeric part of an ID in tools. Green edges are lines; red crosses are unused; gray edges are unknown. observe(null) returns the full board; observe(face_ids) returns an enlarged crop around those faces. Images after mark and restore show the updated full board. No adjacency table is supplied.'

def label_position(poly):
    sides=list(zip(poly,poly[1:]+poly[:1]))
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
    center=(sum(x for x,y in poly)/len(poly),sum(y for x,y in poly)/len(poly))
    if clearance(center)>34**2:
        return center
    candidates=[center]+[(x,y) for x in range(int(min(x for x,y in poly)),int(max(x for x,y in poly)),10)
                         for y in range(int(min(y for x,y in poly)),int(max(y for x,y in poly)),10)]
    return max(candidates,key=clearance)

def render_board(puzzle,state,path,face_ids=None,overview=False):
    scale=90 if overview else 170
    minx=min(x for x,y in puzzle.vertices); miny=min(y for x,y in puzzle.vertices)
    points=[(round((x-minx)*scale+65),round((y-miny)*scale+85)) for x,y in puzzle.vertices]
    image=Image.new('RGB',(max(x for x,y in points)+65,max(y for x,y in points)+65),'white')
    draw=ImageDraw.Draw(image)
    def font(size,bold=False):
        return ImageFont.truetype('C:/Windows/Fonts/'+('arialbd.ttf' if bold else 'arial.ttf'),size)
    def text(point,value,size,color,anchor='mm',bold=False):
        draw.text(point,value,font=font(size,bold),fill=color,anchor=anchor,stroke_width=2,stroke_fill='white')
    text((25,25),'Overview: F labels select a local patch | Green: line | Red x: unused | Clues hidden' if overview else
         'Clue: black number  |  E: edge  F: face  V: vertex  |  Green: line  Red x: unused',18,'#25343c','lt')
    for e,(a,b) in enumerate(puzzle.edges):
        draw.line((points[a],points[b]),fill='#008577' if state[e]==1 else '#9aa8ae',width=7 if state[e]==1 else 2)
    for e,(a,b) in enumerate(puzzle.edges):
        ax,ay=points[a]; bx,by=points[b]
        x,y=(ax+bx)/2,(ay+by)/2
        if state[e]==0:
            draw.line((x-6,y-6,x+6,y+6),fill='#c32b28',width=3)
            draw.line((x-6,y+6,x+6,y-6),fill='#c32b28',width=3)
        length=((bx-ax)**2+(by-ay)**2)**.5
        if not overview:
            text((x-(by-ay)/length*14,y+(bx-ax)/length*14),f'E{e}',14,'#245caa')
    for v,(x,y) in enumerate(points):
        draw.ellipse((x-3,y-3,x+3,y+3),fill='#37454b')
        if not overview:
            text((x+5,y-8),f'V{v}',10,'#717c83','lb')
    for f,face in enumerate(puzzle.faces):
        x,y=label_position([points[v] for v in face])
        if overview:
            text((x,y),f'F{f}',12,'#825b96')
        elif f in puzzle.clues:
            text((x,y-5),str(puzzle.clues[f]),32,'#101419',bold=True)
            text((x,y+23),f'F{f}',13,'#825b96')
        else:
            text((x,y),f'F{f}',13,'#825b96')
    if face_ids:
        selected=[points[v] for f in face_ids for v in puzzle.faces[f]]
        box=(max(0,min(x for x,y in selected)-100),max(0,min(y for x,y in selected)-100),
             min(image.width,max(x for x,y in selected)+100),min(image.height,max(y for x,y in selected)+100))
        image=image.crop(box)
        if max(image.size)<1500:
            image=image.resize((image.width*2,image.height*2),Image.Resampling.LANCZOS)
    image.save(path)
    return Path(path)

def image_part(path):
    return {'type':'input_image','detail':'original','image_url':'data:image/png;base64,'+base64.b64encode(Path(path).read_bytes()).decode('ascii')}
