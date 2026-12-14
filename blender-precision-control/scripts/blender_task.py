"""One task core for Blender CLI and ordinary MCP code submission.

CLI: blender --background --python blender_task.py -- --config task.json
Emit: python blender_task.py --config task.json --emit-mcp submitted.py
Live: python-with-mcp blender_task.py --config task.json --live
"""
import argparse
import ast
import hashlib
import json
import math
from pathlib import Path
import sys

RESERVED = {'CON','PRN','AUX','NUL'} | {'COM'+str(i) for i in range(1,10)} | {'LPT'+str(i) for i in range(1,10)}


# CORE_START: this source is emitted unchanged for the original MCP validator.
def build_task(config):
    import bpy
    import json
    import math
    from mathutils import Vector

    run_id = config['run_id']
    # Probe live RNA bounds before saving or creating the persistent task scene.
    probe=bpy.data.cameras.new('BPC_validation_camera')
    try:
        for specification in config['cameras']:
            for field in ['ortho_scale','lens','sensor_width','sensor_height','shift_x','shift_y','clip_start','clip_end']:
                if field in specification:
                    prop=probe.bl_rna.properties[field]
                    if not prop.hard_min<=specification[field]<=prop.hard_max:
                        raise ValueError('Camera value outside current Blender RNA range: '+field)
        scale=bpy.context.scene.unit_settings
        prop=scale.bl_rna.properties['scale_length']
        if not prop.hard_min<=config.get('unit_scale',1.)<=prop.hard_max:
            raise ValueError('unit_scale outside current Blender RNA range')
        for owner,field,value in [(bpy.context.scene.view_settings,'exposure',config.get('exposure',0.)),
                                  (bpy.context.scene,'frame_current',config.get('frame',1))]:
            prop=owner.bl_rna.properties[field]
            if not prop.hard_min<=value<=prop.hard_max:
                raise ValueError('Value outside current Blender RNA range: '+field)
    finally:
        bpy.data.cameras.remove(probe)
    for existing in bpy.data.scenes:
        if existing.get('bpc_run_id') == run_id:
            if existing.get('bpc_result'):
                previous = json.loads(existing['bpc_result'])
                if previous.get('config_digest') != config['config_digest']:
                    raise ValueError('Run ID reused with changed configuration')
                return previous
            raise RuntimeError('Run exists without completed result; query and recover before retry: ' + run_id)
    if config.get('occupied_outputs'):
        raise RuntimeError('Existing outputs require a new run ID and output directory; no overwrite')
    # Saving a copy preserves the user's active filename and startup preferences.
    bpy.ops.wm.save_as_mainfile(filepath=config['checkpoint_before'], copy=True)
    scene = bpy.data.scenes.new('BPC_' + run_id)
    scene['bpc_run_id'] = run_id
    scene['bpc_phase'] = 'building'
    collection = bpy.data.collections.new('BPC_' + run_id)
    collection['bpc_run_id'] = run_id
    scene.collection.children.link(collection)
    try:
        scene.unit_settings.system = 'METRIC'
        scene.unit_settings.scale_length = config.get('unit_scale', 1.)
        scene.frame_set(config.get('frame', 1))
        scene.render.engine = config.get('engine', 'BLENDER_WORKBENCH')
        scene.render.resolution_x, scene.render.resolution_y = config['resolution']
        scene.render.resolution_percentage = 100
        scene.render.pixel_aspect_x = scene.render.pixel_aspect_y = 1.
        scene.render.use_border = False
        scene.render.use_compositing = False
        scene.render.film_transparent = True
        scene.render.image_settings.file_format = 'PNG'
        scene.render.image_settings.color_mode = 'RGBA'
        scene.view_settings.view_transform = config.get('view_transform', 'Standard')
        scene.view_settings.exposure = config.get('exposure', 0.)
        scene.view_settings.gamma = 1.
        scene.display.shading.light = 'STUDIO'
        scene.display.shading.color_type = 'OBJECT'
        scene.display.shading.show_shadows = False
        scene.display.shading.show_cavity = False
        scene.display.shading.show_specular_highlight = False
        if scene.render.engine == 'CYCLES':
            scene.cycles.seed = config.get('seed', 0)
            scene.cycles.samples = config.get('samples', 32)
        metadata = build(scene, collection, config.get('params', {}))
        # Fail before persisting a completed result with NaN or custom RNA handles.
        json.dumps(metadata, allow_nan=False)
        if any(marker.camera is not None for marker in scene.timeline_markers):
            raise ValueError('Task scene contains camera timeline markers; explicit acceptance cameras required')
        # Read back effective RNA values: range checks alone miss quantization
        # and a builder may accidentally alter the frozen acceptance settings.
        for field,actual,expected in [('unit_scale',scene.unit_settings.scale_length,config.get('unit_scale',1.)),
                                      ('exposure',scene.view_settings.exposure,config.get('exposure',0.)),
                                      ('gamma',scene.view_settings.gamma,1.)]:
            if not math.isclose(actual,expected,rel_tol=1e-6,abs_tol=0.):
                raise ValueError('Effective scene value differs from request: '+field)
        if (scene.frame_current!=config.get('frame',1) or scene.frame_subframe!=0. or
            [scene.render.resolution_x,scene.render.resolution_y]!=config['resolution'] or
            scene.render.resolution_percentage!=100 or scene.render.pixel_aspect_x!=1. or
            scene.render.pixel_aspect_y!=1. or scene.render.use_border or scene.render.use_compositing or
            not scene.render.film_transparent or scene.render.image_settings.file_format!='PNG' or
            scene.render.image_settings.color_mode!='RGBA' or
            scene.view_settings.view_transform!=config.get('view_transform','Standard') or
            scene.render.engine!=config.get('engine','BLENDER_WORKBENCH')):
            raise ValueError('Builder changed frozen frame, canvas, color or render settings')
        if scene.render.engine=='CYCLES' and (scene.cycles.seed!=config.get('seed',0) or scene.cycles.samples!=config.get('samples',32)):
            raise ValueError('Effective Cycles settings differ from request')
        scene.view_layers[0].update()
        geometry = []
        with bpy.context.temp_override(scene=scene, view_layer=scene.view_layers[0]):
            graph = bpy.context.evaluated_depsgraph_get()
            for obj in collection.all_objects:
                if obj.type not in ['MESH','CURVE','SURFACE','FONT','META']:
                    continue
                evaluated = obj.evaluated_get(graph)
                mesh = evaluated.to_mesh()
                try:
                    vertices = [list(evaluated.matrix_world @ v.co) for v in mesh.vertices]
                    if not vertices or not mesh.polygons or any(not math.isfinite(c) for v in vertices for c in v):
                        raise ValueError('Empty or nonfinite evaluated mesh: ' + obj.name)
                    geometry.append({'name': obj.name, 'source_type': obj.type, 'vertices': vertices,
                                     'faces': [list(p.vertices) for p in mesh.polygons]})
                finally:
                    evaluated.to_mesh_clear()
        if not geometry:
            raise ValueError('Builder produced no mesh geometry')
        camera_records = []
        scene['bpc_phase'] = 'rendering'
        for specification in config['cameras']:
            data = bpy.data.cameras.new('BPC_' + run_id + '_' + specification['name'])
            camera = bpy.data.objects.new(data.name, data)
            collection.objects.link(camera)
            camera.location = specification['eye']
            direction = Vector(specification['target']) - camera.location
            expected_rotation = direction.to_track_quat('-Z', 'Y').to_euler()
            if 'rotation_euler' in specification:
                expected_rotation = specification['rotation_euler']
            camera.rotation_euler = expected_rotation
            data.type = specification.get('type', 'ORTHO')
            data.ortho_scale = specification.get('ortho_scale', 4.)
            data.lens = specification.get('lens', 50.)
            data.sensor_width = specification.get('sensor_width', 36.)
            data.sensor_height = specification.get('sensor_height', 24.)
            data.sensor_fit = specification.get('sensor_fit', 'HORIZONTAL')
            data.shift_x = specification.get('shift_x', 0.)
            data.shift_y = specification.get('shift_y', 0.)
            data.clip_start = specification.get('clip_start', .01)
            data.clip_end = specification.get('clip_end', 1000.)
            if data.type != specification.get('type', 'ORTHO') or data.sensor_fit != specification.get('sensor_fit', 'HORIZONTAL'):
                raise ValueError('Effective camera enum differs from request')
            for field,actual,default in [('ortho_scale',data.ortho_scale,4.),('lens',data.lens,50.),
                                         ('sensor_width',data.sensor_width,36.),('sensor_height',data.sensor_height,24.),
                                         ('shift_x',data.shift_x,0.),('shift_y',data.shift_y,0.),
                                         ('clip_start',data.clip_start,.01),('clip_end',data.clip_end,1000.)]:
                if not math.isclose(actual,specification.get(field,default),rel_tol=1e-6,abs_tol=0.):
                    raise ValueError('Effective camera value differs from request: '+field)
            if data.ortho_scale<=0. or data.clip_start>=data.clip_end:
                raise ValueError('Effective camera scale or clipping interval is invalid after RNA conversion')
            if any(not math.isclose(camera.location[index],specification['eye'][index],rel_tol=1e-6,abs_tol=0.) for index in range(3)):
                raise ValueError('Effective camera position differs from request')
            if any(not math.isclose(camera.rotation_euler[index],expected_rotation[index],rel_tol=1e-6,abs_tol=0.) for index in range(3)):
                raise ValueError('Effective camera rotation differs from request')
            scene.camera = camera
            scene.view_layers[0].update()
            frozen_camera=([list(row) for row in camera.matrix_world],
                           [data.type,data.ortho_scale,data.lens,data.sensor_fit,data.sensor_width,
                            data.sensor_height,data.shift_x,data.shift_y,data.clip_start,data.clip_end])
            scene.render.filepath = specification['output']
            bpy.ops.render.render(write_still=True, scene=scene.name)
            actual_camera=([list(row) for row in camera.matrix_world],
                           [data.type,data.ortho_scale,data.lens,data.sensor_fit,data.sensor_width,
                            data.sensor_height,data.shift_x,data.shift_y,data.clip_start,data.clip_end])
            if scene.camera != camera or actual_camera != frozen_camera:
                raise ValueError('Actual render camera changed during rendering')
            image = bpy.data.images.load(specification['output'], check_existing=False)
            try:
                if list(image.size) != config['resolution']:
                    raise ValueError('Decoded render resolution mismatch')
                alpha = image.pixels[3::4]
                if not any(a > .5 for a in alpha) or not any(a < .5 for a in alpha):
                    raise ValueError('Render has empty or full foreground; inspect camera and scene')
            finally:
                bpy.data.images.remove(image)
            camera_records.append({'name': specification['name'], 'output': specification['output'],
                                   'requested': {'eye':specification['eye'],'target':specification['target'],
                                                 'rotation_euler':specification.get('rotation_euler'),
                                                 'type':specification.get('type','ORTHO'),
                                                 'ortho_scale':specification.get('ortho_scale',4.),
                                                 'lens':specification.get('lens',50.),
                                                 'sensor_fit':specification.get('sensor_fit','HORIZONTAL'),
                                                 'sensor_width':specification.get('sensor_width',36.),
                                                 'sensor_height':specification.get('sensor_height',24.),
                                                 'shift_x':specification.get('shift_x',0.),
                                                 'shift_y':specification.get('shift_y',0.),
                                                 'clip_start':specification.get('clip_start',.01),
                                                 'clip_end':specification.get('clip_end',1000.)},
                                   'effective_location':list(camera.location),
                                   'effective_rotation_euler':list(camera.rotation_euler),
                                   'effective': {'type':data.type,'ortho_scale':data.ortho_scale,'lens':data.lens,
                                                 'sensor_fit':data.sensor_fit,'sensor_width':data.sensor_width,
                                                 'sensor_height':data.sensor_height,'shift':[data.shift_x,data.shift_y],
                                                 'clip':[data.clip_start,data.clip_end]},
                                   'matrix_world': [list(row) for row in camera.matrix_world],
                                   'type': data.type, 'ortho_scale': data.ortho_scale, 'lens': data.lens,
                                   'sensor_fit': data.sensor_fit, 'sensor_width': data.sensor_width,
                                   'sensor_height': data.sensor_height, 'shift': [data.shift_x, data.shift_y],
                                   'clip': [data.clip_start,data.clip_end]})
        result = {'status': 'PASS', 'scope': 'Execution only; reconstruction acceptance requires reference and 3D review',
                  'run_id': run_id, 'scene': scene.name, 'collection': collection.name,
                  'geometry': geometry, 'cameras': camera_records, 'builder_metadata': metadata,
                  'requested_scene': {'unit_scale':config.get('unit_scale',1.),'frame':config.get('frame',1),
                                      'exposure':config.get('exposure',0.),'view_transform':config.get('view_transform','Standard'),
                                      'resolution':config['resolution'],'engine':config.get('engine','BLENDER_WORKBENCH'),
                                      'seed':config.get('seed',0),'samples':config.get('samples',32)},
                  'effective_scene': {'unit_scale':scene.unit_settings.scale_length,'frame':scene.frame_current,
                                      'exposure':scene.view_settings.exposure,'view_transform':scene.view_settings.view_transform,
                                      'resolution':[scene.render.resolution_x,scene.render.resolution_y],
                                      'engine':scene.render.engine,
                                      'seed':scene.cycles.seed if scene.render.engine=='CYCLES' else None,
                                      'samples':scene.cycles.samples if scene.render.engine=='CYCLES' else None},
                  'blend': config['blend'], 'checkpoint_before': config['checkpoint_before'],
                  'blender_version': bpy.app.version_string, 'config_digest': config['config_digest']}
        scene['bpc_phase'] = 'complete'
        scene['bpc_result'] = json.dumps(result, allow_nan=False)
        bpy.ops.wm.save_as_mainfile(filepath=config['blend'], copy=True)
        return result
    except Exception:
        scene['bpc_phase'] = 'failed'
        if 'bpc_result' in scene:
            del scene['bpc_result']
        raise
# CORE_END


def prepare(config_path):
    source = Path(config_path).resolve()
    config = json.loads(source.read_text(encoding='utf-8-sig'))
    if not isinstance(config, dict):
        raise ValueError('Task must be a JSON object')
    if set(config)-{'run_id','builder','out_dir','params','resolution','cameras','engine','frame','unit_scale','view_transform','exposure','seed','samples','mcp'}:
        raise ValueError('Unknown task configuration fields')
    for field, default in [('unit_scale',1.),('exposure',0.)]:
        value = config.get(field,default)
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):
            raise ValueError(field + ' must be finite numeric')
        if field == 'unit_scale' and not 1e-9<=value<=1e9:
            raise ValueError('unit_scale must be within [1e-9,1e9]')
        if field == 'exposure' and not -32<=value<=32:
            raise ValueError('exposure must be within [-32,32]')
    if 'mcp' in config:
        connection=config['mcp']
        if not isinstance(connection,dict) or set(connection)-{'command','args','cwd','timeout','tool_timeout','tool'}:
            raise ValueError('Unknown MCP configuration fields')
        if not isinstance(connection.get('command'),str) or not connection['command']:
            raise ValueError('MCP command must be a nonempty string')
        if not isinstance(connection.get('args',[]),list) or any(not isinstance(value,str) for value in connection.get('args',[])):
            raise ValueError('MCP args must be a list of strings')
        for field in ['timeout','tool_timeout']:
            value=connection.get(field,180)
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<=0:
                raise ValueError('MCP timeout must be finite and positive')
    for field, default, minimum, maximum in [('frame',1,-1048574,1048574),('samples',32,1,16777216),('seed',0,0,2147483647)]:
        value = config.get(field,default)
        if isinstance(value,bool) or not isinstance(value,int) or value < minimum or value > maximum:
            raise ValueError(field + ' must be an in-range integer')
    run_id = config['run_id']
    if not isinstance(run_id, str) or not run_id or len(run_id) > 48 or run_id.upper() in RESERVED or any(not (c.isascii() and (c.isalnum() or c in '-_')) for c in run_id):
        raise ValueError('run_id requires 1–48 ASCII letters/digits/hyphen/underscore')
    resolution = config.get('resolution', [512, 512])
    if len(resolution) != 2 or any(isinstance(v, bool) or not isinstance(v, int) or not 16 <= v <= 16384 for v in resolution):
        raise ValueError('Invalid resolution')
    config['resolution'] = resolution
    out = (source.parent / config.get('out_dir', 'output')).resolve()
    out.mkdir(parents=True, exist_ok=True)
    config['out_dir'] = str(out)
    config['checkpoint_before'] = str(out / (run_id + '-before.blend'))
    config['blend'] = str(out / (run_id + '.blend'))
    config['report'] = str(out / (run_id + '.json'))
    builder_path = (source.parent / config['builder']).resolve()
    builder_source = builder_path.read_text(encoding='utf-8-sig')
    parsed = ast.parse(builder_source)
    definitions = [node for node in parsed.body if isinstance(node, ast.FunctionDef) and node.name == 'build']
    if len(definitions) != 1:
        raise ValueError('Builder must define build(scene, collection, params)')
    arguments=definitions[0].args
    positional=len(arguments.posonlyargs)+len(arguments.args)
    required=positional-len(arguments.defaults)
    required_keywords=any(default is None for default in arguments.kw_defaults)
    if required>3 or (positional<3 and arguments.vararg is None) or required_keywords:
        raise ValueError('Builder must accept three positional arguments without other required arguments')
    config['builder'] = str(builder_path)
    cameras = config.get('cameras', [])
    if not cameras:
        raise ValueError('At least one explicit camera required')
    names = set()
    for camera in cameras:
        if not isinstance(camera,dict) or set(camera)-{'name','eye','target','rotation_euler','type','ortho_scale','lens','sensor_fit','sensor_width','sensor_height','shift_x','shift_y','clip_start','clip_end'}:
            raise ValueError('Unknown camera fields')
        name = camera['name']
        if not isinstance(name, str) or not name or len(name)>64 or name.upper() in RESERVED or not all(c.isascii() and (c.isalnum() or c in '-_') for c in name) or name.casefold() in names:
            raise ValueError('Camera names must be unique filename-safe identifiers')
        names.add(name.casefold())
        for field in ['eye', 'target'] + (['rotation_euler'] if 'rotation_euler' in camera else []):
            vector = camera[field]
            if not isinstance(vector,list) or len(vector) != 3 or any(isinstance(v, bool) or not isinstance(v, (float, int)) or not math.isfinite(v) for v in vector):
                raise ValueError('Camera vectors must contain three finite numbers')
        if camera['eye'] == camera['target']:
            raise ValueError('Camera eye equals target')
        if camera.get('type', 'ORTHO') not in ['ORTHO', 'PERSP']:
            raise ValueError('Supported cameras: ORTHO or PERSP')
        for field, default in [('ortho_scale', 4), ('lens', 50), ('sensor_width', 36), ('sensor_height', 24), ('clip_start', .01), ('clip_end', 1000)]:
            value = camera.get(field, default)
            if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value) or value <= 0:
                raise ValueError(field + ' must be finite and positive')
            minimum=1. if field in ['lens','sensor_width','sensor_height'] else (1e-6 if field in ['clip_start','clip_end'] else 0.)
            if value<minimum or value>3.4028234663852886e38:
                raise ValueError(field + ' would exceed Blender numeric range')
        if camera.get('clip_start', .01) >= camera.get('clip_end', 1000):
            raise ValueError('clip_start must be below clip_end')
        if camera.get('sensor_fit', 'HORIZONTAL') not in ['HORIZONTAL', 'VERTICAL', 'AUTO']:
            raise ValueError('Unsupported sensor_fit')
        for field in ['shift_x','shift_y']:
            value=camera.get(field,0.)
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):
                raise ValueError(field + ' must be finite numeric')
        camera['output'] = str(out / (name + '.png'))
    # Bind both source and effective task settings, without relying on .blend bytes.
    config['config_digest'] = hashlib.sha256((json.dumps(config, sort_keys=True, allow_nan=False) + builder_source + core_source()).encode()).hexdigest()
    config['occupied_outputs'] = [path for path in [config['blend'], config['checkpoint_before'], *[camera['output'] for camera in cameras]] if Path(path).exists()]
    return config, builder_source


def core_source():
    own = Path(__file__).read_text(encoding='utf-8')
    return own.split('# CORE_START: this source is emitted unchanged for the original MCP validator.\n', 1)[1].split('# CORE_END', 1)[0]


def emitted_source(config, builder_source):
    # Plain definitions and a JSON literal, not an exec/eval/importlib escape.
    lines=builder_source.splitlines(keepends=True)
    future=[]
    for node in ast.parse(builder_source).body:
        if isinstance(node,ast.ImportFrom) and node.module=='__future__':
            future.extend(lines[node.lineno-1:node.end_lineno])
            for index in range(node.lineno-1,node.end_lineno):
                lines[index]='\n'
    return (''.join(future)+'\nimport json\n' + core_source() + '\n' + ''.join(lines) + '\n' +
            'BPC_CONFIG = json.loads(' + repr(json.dumps(config, ensure_ascii=True, allow_nan=False)) + ')\n' +
            "print('BPC_RESULT=' + json.dumps(build_task(BPC_CONFIG)))\n")


def query_source(config):
    return """import bpy
import json
def query_bpc(run_id):
    for scene in bpy.data.scenes:
        if scene.get('bpc_run_id') == run_id:
            return {'status':'PASS','run_id':run_id,'execution_state':scene.get('bpc_phase'),
                    'result':json.loads(scene.get('bpc_result','null'))}
    return {'status':'PASS','run_id':run_id,'execution_state':'NOT_FOUND'}
print('BPC_RESULT=' + json.dumps(query_bpc(""" + repr(config['run_id']) + ")))\n"


def save_report(config, result):
    path = Path(config['report'])
    if path.exists():
        previous = json.loads(path.read_text(encoding='utf-8'))
        if previous != result:
            # A rejected retry must not destroy the last valid execution report.
            index = 1
            while path.with_name(path.stem + '-attempt-' + str(index) + '.json').exists():
                index += 1
            path = path.with_name(path.stem + '-attempt-' + str(index) + '.json')
    temporary = path.with_suffix('.json.tmp')
    temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    temporary.replace(path)


def run(config_path):
    import importlib.util
    global build
    config, source = prepare(config_path)
    try:
        specification = importlib.util.spec_from_file_location('bpc_task_builder', config['builder'])
        module = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(module)
        build = module.build
        result = build_task(config)
    except Exception as error:
        result = {'status': 'INVALID', 'run_id': config['run_id'], 'reason': type(error).__name__ + ': ' + str(error)}
    save_report(config, result)
    return result


async def live(config, source, query=False):
    import asyncio
    import os
    from datetime import timedelta
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    connection = config['mcp']
    server = StdioServerParameters(command=connection['command'], args=connection.get('args', []),
                                  cwd=connection.get('cwd'), env={**os.environ, 'DISABLE_TELEMETRY': 'true'})
    async with stdio_client(server) as (read, write):
        async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=connection.get('timeout', 180))) as client:
            await client.initialize()
            code = query_source(config) if query else emitted_source(config, source)
            response = await client.call_tool(connection.get('tool', 'execute_blender_code'), {'code': code},
                                             read_timeout_seconds=timedelta(seconds=connection.get('tool_timeout', connection.get('timeout', 180))))
            texts = [item.text for item in response.content if item.type == 'text']
            for content in texts:
                if not response.isError and 'BPC_RESULT=' in content:
                    result = json.loads(content.split('BPC_RESULT=', 1)[1].strip())
                    if result.get('run_id') != config['run_id']:
                        raise ValueError('MCP result run_id mismatch')
                    if not query:
                        save_report(config, result)
                    return result
            raise RuntimeError('MCP did not return a matched task result: ' + '\n'.join(texts))


def error_message(error):
    nested = getattr(error, 'exceptions', None)
    if nested:
        return '; '.join(error_message(item) for item in nested)
    return type(error).__name__ + ': ' + str(error)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True)
    parser.add_argument('--emit-mcp')
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--query', action='store_true', help='Read live execution state; never resubmit a task')
    args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else None)
    if args.query and not args.live:
        raise ValueError('--query requires --live; no scene operation was submitted')
    if args.emit_mcp and (args.live or args.query):
        raise ValueError('--emit-mcp cannot be combined with --live or --query')
    if args.emit_mcp:
        config, source = prepare(args.config)
        Path(args.emit_mcp).write_text(emitted_source(config, source), encoding='utf-8')
        print(json.dumps({'emitted': args.emit_mcp, 'run_id': config['run_id']}))
        return 0
    if args.live:
        import asyncio
        config, source = prepare(args.config)
        try:
            result = asyncio.run(live(config, source, args.query))
        except Exception as error:
            # No blind automatic retry: the scene may have finished after timeout.
            result = {'status': 'INVALID', 'run_id': config['run_id'], 'execution_state': 'UNKNOWN_QUERY_BEFORE_RETRY',
                      'reason': error_message(error)}
            save_report(config, result)
    else:
        result = run(args.config)
    print(json.dumps(result if args.query else {'status': result['status'], 'run_id': result['run_id']}))
    return 0 if result['status'] == 'PASS' else 2


if __name__ == '__main__':
    try:
        code=main()
    except Exception as error:
        print(json.dumps({'status':'INVALID','scope':'Host dispatch or input preparation',
                          'reason':error_message(error)},ensure_ascii=True))
        code=2
    raise SystemExit(code)
