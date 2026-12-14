"""Editable concave 2D profile extruded into a watertight constant-depth solid."""
import math
import bpy
from mathutils import Vector
from mathutils.geometry import tessellate_polygon


def orientation(a,b,c):
    return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])


def segments_touch(a,b,c,d):
    eps=1e-10
    if max(a[0],b[0])+eps<min(c[0],d[0]) or max(c[0],d[0])+eps<min(a[0],b[0]):
        return False
    if max(a[1],b[1])+eps<min(c[1],d[1]) or max(c[1],d[1])+eps<min(a[1],b[1]):
        return False
    return orientation(a,b,c)*orientation(a,b,d)<=eps and orientation(c,d,a)*orientation(c,d,b)<=eps


def build(scene, collection, params):
    profile=params.get('profile',[[-1,0],[1,0],[1,.4],[.3,.4],[.3,1.7],[-.3,1.7],[-.3,.4],[-1,.4]])
    depth=params.get('depth',.4)
    if isinstance(depth,bool) or not isinstance(depth,(int,float)) or not math.isfinite(depth) or depth<=0:
        raise ValueError('depth must be finite and positive')
    if not isinstance(profile,list) or len(profile)<3:
        raise ValueError('profile needs at least three [x,z] vertices')
    points=[]
    for value in profile:
        if not isinstance(value,list) or len(value)!=2 or any(isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x) for x in value):
            raise ValueError('profile vertices must be finite [x,z]')
        points.append((float(value[0]),float(value[1])))
    if len(set(points))!=len(points):
        raise ValueError('Do not repeat vertices, including closing the loop')
    # O(n²), suited to measured control profiles, not dense sampled silhouettes.
    for i in range(len(points)):
        for j in range(i+1,len(points)):
            if j==i+1 or (i==0 and j==len(points)-1):
                continue
            if segments_touch(points[i],points[(i+1)%len(points)],points[j],points[(j+1)%len(points)]):
                raise ValueError('Profile self-intersects or touches a nonadjacent edge')
    area=sum(points[i][0]*points[(i+1)%len(points)][1]-points[(i+1)%len(points)][0]*points[i][1] for i in range(len(points)))
    if abs(area)<1e-10:
        raise ValueError('Degenerate profile')
    if area<0:
        points.reverse()
    loop=[Vector((x,0,z)) for x,z in points]
    lookup={tuple(vertex):index for index,vertex in enumerate(loop)}
    triangles=tessellate_polygon([loop])
    if len(triangles)!=len(points)-2:
        raise ValueError('Profile must be a simple polygon without holes')
    n=len(points)
    vertices=[(x,y,z) for y in [-depth/2,depth/2] for x,z in points]
    faces=[]
    for triangle in triangles:
        # Blender 5.3 returns indices; earlier versions returned Vector triples.
        indices=[v if isinstance(v,int) else lookup[tuple(v)] for v in triangle]
        faces.append(tuple(indices))
        faces.append(tuple(index+n for index in reversed(indices)))
    for index in range(n):
        nxt=(index+1)%n
        faces.append((index,index+n,nxt+n,nxt))
    mesh=bpy.data.meshes.new('MeasuredProfile')
    mesh.from_pydata(vertices,[],faces)
    mesh.update()
    obj=bpy.data.objects.new('MeasuredProfile',mesh)
    collection.objects.link(obj)
    obj.color=(.1,.55,.75,1)
    return {'profile':points,'depth':depth,'assumption':'constant depth; not a claim about hidden reference surfaces'}
