"""Compare annotated silhouettes in native pixel coordinates; never register or resize."""
import argparse
import hashlib
import json
import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

EXIT = {'PASS': 0, 'FAIL': 1, 'INVALID': 2, 'UNOBSERVABLE': 3}
DEFAULTS = {'iou_min': .97, 'boundary_p95_max': .005, 'landmark_max': .01}


def aggregate_checks(records):
    if not isinstance(records,list) or not records:
        raise ValueError('Acceptance requires a nonempty list of predeclared checks')
    named_entries({'checks':records},'checks')
    required=[]
    for row in records:
        if row.get('status') not in EXIT or not isinstance(row.get('required',True),bool):
            raise ValueError('Invalid acceptance status or required flag')
        if row.get('required',True):
            required.append(row)
    if not required:
        raise ValueError('At least one required acceptance check is needed')
    states={row['status'] for row in required}
    status=next((value for value in ['INVALID','FAIL','UNOBSERVABLE'] if value in states),'PASS')
    return {'status':status,'scope':'All predeclared required checks; no metric averaging',
            'checks':records,'required_count':len(required),
            'passed_required_count':sum(row['status']=='PASS' for row in required),
            'unobservable':[row['name'] for row in records if row['status']=='UNOBSERVABLE']}


def load_bundle(path):
    path=Path(path).resolve()
    manifest=json.loads(path.read_text(encoding='utf-8-sig'))
    run_id=manifest.get('run_id')
    if not isinstance(run_id,str) or not run_id:
        raise ValueError('Bundle requires a candidate run_id')
    records=[]
    for entry in named_entries(manifest,'checks'):
        source=(path.parent/entry['report']).resolve()
        report=json.loads(source.read_text(encoding='utf-8-sig'))
        if report.get('run_id')!=run_id:
            raise ValueError('Cannot combine different or unbound candidate reports')
        records.append({'name':entry['name'],'required':entry.get('required',True),'status':report['status'],
                        'report':str(source),'sha256':hashlib.sha256(source.read_bytes()).hexdigest()})
    result=aggregate_checks(records)
    result.update({'run_id':run_id,'manifest_sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
    return result


def number(value, name, minimum=0, maximum=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(name + ' must be finite numeric')
    if value < minimum or (maximum is not None and value > maximum):
        raise ValueError(name + ' out of range')
    return float(value)


def load_mask(path, mode, threshold, foreground=True):
    with Image.open(path) as original:
        image = ImageOps.exif_transpose(original)
        if mode == 'alpha':
            if 'A' not in image.getbands():
                raise ValueError('Explicit alpha mode requires an alpha channel: ' + str(path))
            data = np.asarray(image.getchannel('A'))
        else:
            data = np.asarray(image.convert('L'))
        mask = data > threshold
    if foreground and (not mask.any() or mask.all()):
        raise ValueError('Empty or full foreground is not a measurable default mask: ' + str(path))
    return mask


def named_entries(contract, field):
    entries = contract.get(field, [])
    if not isinstance(entries, list):
        raise ValueError(field + ' must be a list')
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError(field + ' entries must be objects')
        name = entry.get('name')
        if not isinstance(name, str) or not name.strip() or name in seen:
            raise ValueError(field + ' names must be nonempty and unique')
        seen.add(name)
    return entries


def boundary(mask):
    eroded = cv2.erode(mask.astype(np.uint8), np.ones((3, 3), np.uint8),
                       borderType=cv2.BORDER_CONSTANT, borderValue=0)
    return mask & ~eroded.astype(bool)


def mask_metrics(reference, render, diagonal):
    union = int(np.count_nonzero(reference | render))
    intersection = int(np.count_nonzero(reference & render))
    a, b = boundary(reference), boundary(render)
    # Distance to every boundary, including interior holes; both directions count.
    distance_a = cv2.distanceTransform((~a).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    distance_b = cv2.distanceTransform((~b).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    forward, reverse = distance_b[a], distance_a[b]
    distances = np.concatenate((forward, reverse))
    p95 = float(np.percentile(distances, 95, method='linear'))
    return {'iou': intersection / union if union else 0,
            'boundary_p95_px': p95, 'boundary_p95_normalized': p95 / diagonal,
            'boundary_max_px': float(distances.max()),
            'reference_to_render_samples': int(forward.size), 'render_to_reference_samples': int(reverse.size),
            'reference_to_render_p95_px': float(np.percentile(forward,95,method='linear')),
            'render_to_reference_p95_px': float(np.percentile(reverse,95,method='linear')),
            'intersection_pixels': intersection, 'union_pixels': union}


def hole_count(mask, minimum_area):
    count, labels, stats, _ = cv2.connectedComponentsWithStats((~mask).astype(np.uint8), 8)
    exterior = set(np.unique(np.concatenate((labels[0], labels[-1], labels[:, 0], labels[:, -1]))))
    return sum(1 for i in range(1, count) if i not in exterior and stats[i, cv2.CC_STAT_AREA] >= minimum_area)


def point(value, shape, label):
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError(label + ' requires [x,y]')
    x, y = number(value[0], label), number(value[1], label)
    if x >= shape[1] or y >= shape[0]:
        raise ValueError(label + ' outside canvas')
    return x, y


def compare(reference_path, render_path, reference_mode='luminance', render_mode='luminance', contract=None):
    contract = {} if contract is None else contract
    if not isinstance(contract, dict):
        raise ValueError('Contract must be a JSON object')
    if set(contract)-{'threshold','thresholds','evaluation_mask','regions','landmarks','holes'}:
        raise ValueError('Unknown comparison contract fields; keep reference provenance in a separate document')
    # Validate identities even when coverage later proves unobservable.
    regions_spec = named_entries(contract, 'regions')
    landmarks_spec = named_entries(contract, 'landmarks')
    threshold = number(contract.get('threshold', 127), 'threshold', 0, 254)
    reference = load_mask(reference_path, reference_mode, threshold)
    render = load_mask(render_path, render_mode, threshold)
    if reference.shape != render.shape:
        raise ValueError('Resolution mismatch; resizing is forbidden')
    native_reference = reference.copy()
    if 'evaluation_mask' in contract:
        path = Path(contract['evaluation_mask'])
        evaluation = load_mask(path, 'luminance', threshold, foreground=False)
        if evaluation.shape != reference.shape:
            raise ValueError('Evaluation mask resolution mismatch')
        reference = reference & evaluation
        render = render & evaluation
        if not reference.any():
            return {'status': 'UNOBSERVABLE', 'reason': 'No annotated reference foreground within frozen evaluation mask'}, native_reference, render
        if not render.any():
            return {'status': 'FAIL', 'reason': 'Required foreground absent within evaluation mask'}, native_reference, render
    y, x = np.nonzero(native_reference)
    diagonal = math.hypot(int(x.max() - x.min() + 1), int(y.max() - y.min() + 1))
    limits = dict(DEFAULTS)
    supplied = contract.get('thresholds', {})
    if not isinstance(supplied, dict) or set(supplied) - set(limits):
        raise ValueError('Unknown threshold fields')
    limits.update(supplied)
    for key, value in limits.items():
        number(value, key, 0, 1)
    metrics = mask_metrics(reference, render, diagonal)
    checks = [{'name': 'silhouette_iou', 'pass': metrics['iou'] >= limits['iou_min']},
              {'name': 'symmetric_boundary_p95', 'pass': metrics['boundary_p95_normalized'] <= limits['boundary_p95_max']}]
    regions = []
    for region in regions_spec:
        if set(region)-{'name','box','required','iou_min'}:
            raise ValueError('Unknown region fields')
        if not isinstance(region, dict) or not isinstance(region.get('name'), str):
            raise ValueError('Region requires a name')
        box = region.get('box')
        if not isinstance(box, list) or len(box) != 4 or any(isinstance(v, bool) or not isinstance(v, int) for v in box):
            raise ValueError('Region box must be four integer pixel edges')
        x0, y0, x1, y1 = box
        if not (0 <= x0 < x1 <= reference.shape[1] and 0 <= y0 < y1 <= reference.shape[0]):
            raise ValueError('Region outside canvas')
        a, b = reference[y0:y1, x0:x1], render[y0:y1, x0:x1]
        required = region.get('required', True)
        if not isinstance(required, bool):
            raise ValueError('required must be boolean')
        if not a.any() and required:
            raise ValueError('Required region has no annotated foreground: ' + region['name'])
        union = int(np.count_nonzero(a | b))
        iou = float(np.count_nonzero(a & b) / union) if union else 1.
        minimum = number(region.get('iou_min', .97), 'region iou_min', 0, 1)
        regions.append({'name': region['name'], 'iou': iou, 'required': required, 'pass': iou >= minimum})
        if required:
            checks.append({'name': 'region:' + region['name'], 'pass': iou >= minimum})
    landmarks = []
    for landmark in landmarks_spec:
        if set(landmark)-{'name','reference','render'}:
            raise ValueError('Unknown landmark fields')
        name = landmark['name']
        a = point(landmark['reference'], reference.shape, 'reference landmark')
        if landmark.get('render') is None:
            landmarks.append({'name': name, 'pass': False, 'reason': 'Required rendered landmark missing'})
            checks.append({'name': 'landmark:' + name, 'pass': False})
            continue
        b = point(landmark['render'], render.shape, 'render landmark')
        error = math.dist(a, b) / diagonal
        landmarks.append({'name': name, 'error_normalized': error, 'pass': error <= limits['landmark_max']})
        checks.append({'name': 'landmark:' + name, 'pass': error <= limits['landmark_max']})
    errors = [item['error_normalized'] for item in landmarks if 'error_normalized' in item]
    metrics['landmark_max_normalized'] = max(errors) if errors else None
    holes = None
    if 'holes' in contract:
        specification = contract['holes']
        if not isinstance(specification,dict) or set(specification)-{'expected','minimum_area'}:
            raise ValueError('Unknown hole specification fields')
        expected = specification['expected']
        area = specification.get('minimum_area', 4)
        if isinstance(expected, bool) or not isinstance(expected, int) or expected < 0:
            raise ValueError('holes.expected must be a nonnegative integer')
        number(area, 'minimum_area', 1)
        reference_holes, render_holes = hole_count(reference, area), hole_count(render, area)
        if reference_holes != expected:
            raise ValueError('Reference hole annotation contradicts mask')
        holes = {'expected': expected, 'render': render_holes, 'pass': expected == render_holes}
        checks.append({'name': 'projected_holes', 'pass': holes['pass']})
    return {'status': 'PASS' if all(item['pass'] for item in checks) else 'FAIL',
            'scope': 'Annotated 2D projection only; material and hidden 3D truth require separate checks',
            'metrics': metrics, 'thresholds': limits, 'normalization_diagonal_px': diagonal,
            'checks': checks, 'regions': regions, 'landmarks': landmarks, 'holes': holes}, reference, render


def write_images(reference, render, output):
    rgb = np.zeros((*reference.shape, 3), np.uint8)
    rgb[reference & render] = (190, 190, 190)
    rgb[reference & ~render] = (255, 65, 80)
    rgb[render & ~reference] = (40, 190, 255)
    overlay = output.with_name(output.stem + '-overlay.png')
    difference = output.with_name(output.stem + '-difference.png')
    Image.fromarray(rgb).save(overlay)
    Image.fromarray((reference ^ render).astype(np.uint8) * 255).save(difference)
    return {'overlay': str(overlay), 'difference': str(difference)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference')
    parser.add_argument('--render')
    parser.add_argument('--bundle', help='Predeclared report manifest; aggregate a single candidate')
    parser.add_argument('--run-id', help='Bind this projection report to a candidate')
    parser.add_argument('--reference-mode', choices=['luminance', 'alpha'], default='luminance')
    parser.add_argument('--render-mode', choices=['luminance', 'alpha'], default='luminance')
    parser.add_argument('--contract')
    parser.add_argument('--out', required=True)
    args = parser.parse_args()
    output = Path(args.out).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        if args.bundle:
            if args.reference or args.render or args.contract or args.run_id:
                raise ValueError('Bundle mode cannot be mixed with projection arguments')
            result=load_bundle(args.bundle)
        else:
            if not args.reference or not args.render:
                raise ValueError('Projection mode requires --reference and --render')
            contract = json.loads(Path(args.contract).read_text(encoding='utf-8-sig')) if args.contract else {}
            if 'evaluation_mask' in contract and args.contract:
                contract['evaluation_mask'] = str((Path(args.contract).resolve().parent / contract['evaluation_mask']).resolve())
            result, reference, render = compare(args.reference, args.render, args.reference_mode, args.render_mode, contract)
            result['images'] = write_images(reference, render, output)
            result['inputs'] = {key: {'path': str(Path(path).resolve()), 'sha256': hashlib.sha256(Path(path).read_bytes()).hexdigest()}
                                for key, path in [('reference', args.reference), ('render', args.render)]}
            if args.contract:
                result['contract_sha256'] = hashlib.sha256(Path(args.contract).read_bytes()).hexdigest()
            if args.run_id:
                result['run_id']=args.run_id
    except Exception as error:
        result = {'status': 'INVALID', 'reason': type(error).__name__ + ': ' + str(error)}
        if args.run_id:
            result['run_id']=args.run_id
    temporary = output.with_suffix(output.suffix + '.tmp')
    temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    temporary.replace(output)
    print(json.dumps({'status': result['status'], 'report': str(output)}, ensure_ascii=False))
    return EXIT[result['status']]


if __name__ == '__main__':
    raise SystemExit(main())
