"""Minimal editable solid; task agents replace geometry using reference measurements."""
import bpy


def build(scene, collection, params):
    width, depth, height = params['size']
    if min(width, depth, height) <= 0:
        raise ValueError('All solid dimensions must be positive')
    mesh = bpy.data.meshes.new('example_solid')
    mesh.from_pydata([(x*width/2,y*depth/2,z*height/2) for x,y,z in
                     [(-1,-1,-1),(1,-1,-1),(1,1,-1),(-1,1,-1),(-1,-1,1),(1,-1,1),(1,1,1),(-1,1,1)]],
                    [], [(0,3,2,1),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)])
    mesh.update()
    obj = bpy.data.objects.new('example_solid', mesh)
    collection.objects.link(obj)
    obj.color = (.15,.5,.8,1)
    return {'dimensions': [width,depth,height], 'hidden_structure': 'explicit demonstration solid'}
