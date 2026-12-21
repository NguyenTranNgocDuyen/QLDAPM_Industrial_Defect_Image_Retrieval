"""Start with: python -m keyboard_vision.keyboard_api --port 8001."""
import argparse, json, os, re, socket, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
import cv2, numpy as np
from io import BytesIO
from PIL import Image, ImageOps
from .config import CONFIG
from .pipeline import ContourKeyDetector, cluster_rows, draw_grid_debug, infer_geometry_defects, key_states, quality, validate_grid
from .perspective import KeyboardPerspectiveError, detect_and_rectify, rectify_from_key_clusters, rectified_bbox_to_source
ROOT=Path(os.environ.get('KEYBOARD_OUTPUT_DIR', Path(__file__).resolve().parents[1] / 'outputs' / 'keyboard-inspections'))
def model_state():
    weights=os.environ.get('KEYBOARD_DEFECT_WEIGHTS')
    return {'keyDetector': 'opencv_contour_baseline', 'keyboardDefectDetector': 'not_configured' if not weights else ('weights_present_not_loaded' if Path(weights).is_file() else 'weights_missing'), 'specificDefectLabels': 'geometry_heuristic_only'}
class Server(ThreadingHTTPServer):
    allow_reuse_address=os.name!='nt'
    def server_bind(self):
        if os.name=='nt': self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        super().server_bind()
def result(inspection_id, image, status='insufficient_evidence', reasons=None, keyboard=None, defects=None, key_states_result=None, assets=None, elapsed=0):
    h,w=image.shape[:2]; reasons=reasons or []; keyboard=keyboard or {'detected':False,'confidence':0.0,'layoutType':'unknown','rowsDetected':0,'keysExpected':None,'keysDetected':0,'referenceMode':'none','quality':quality(image)}
    defects=defects or []
    return {'inspectionId':inspection_id,'success':status!='processing_error','status':status,'hasDefect':bool(defects) if status=='completed' else False,'sourceImage':{'url':f'/api/keyboard-assets/{inspection_id}/source.png','width':w,'height':h,'coordinateSpace':'source'},'displayImage':{'url':f'/api/keyboard-assets/{inspection_id}/annotated.png','width':w,'height':h,'coordinateSpace':'processed'},'keyboard':keyboard,'defects':defects,'keyStates':key_states_result or [],'summary':{'defectCount':len(defects),'needsReview':status!='completed','reasons':reasons},'processing':{'preprocessingMs':0,'inferenceMs':0,'postprocessingMs':0,'totalMs':round(elapsed,2)},'assets':assets or {'annotatedImage':f'/api/keyboard-assets/{inspection_id}/annotated.png','rectifiedKeyboardImage':None,'keyGridDebugImage':None}}

def _source_states(rows, defects, inverse_matrix):
    """Return every state in source-image coordinates, including empty slots."""
    states = key_states(rows)
    for state in states:
        state['bbox'] = rectified_bbox_to_source(state['bbox'], inverse_matrix)
    for defect in defects:
        if defect['type'] == 'missing_key':
            states.append({'state':'key_missing','confidence':defect['confidence'],
                           'row':defect['row'],'column':defect['column'],
                           'keyLabel':defect['keyLabel'],'bbox':defect['bbox']})
    return states
def decode_keyboard_image(body):
    """Decode locally so this worker never imports phone-damage code."""
    try:
        with Image.open(BytesIO(body)) as opened:
            if opened.format not in {'JPEG', 'PNG', 'WEBP'}:
                raise ValueError('unsupported image format')
            rgb = np.asarray(ImageOps.exif_transpose(opened).convert('RGB'))
    except (OSError, ValueError) as exc:
        raise ValueError('Tệp tải lên không phải ảnh JPEG, PNG hoặc WebP hợp lệ.') from exc
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

def analyze(body):
    started=time.perf_counter(); image=decode_keyboard_image(body)
    iid=str(uuid.uuid4()); folder=ROOT/iid; folder.mkdir(parents=True,exist_ok=False); cv2.imwrite(str(folder/'source.png'),image)
    q=quality(image)
    if q['status']!='acceptable':
        cv2.imwrite(str(folder/'annotated.png'),image); return result(iid,image,reasons=q['reasons'],elapsed=(time.perf_counter()-started)*1000)
    detector=ContourKeyDetector()
    def keyboard_evidence(candidate):
        candidate_rows=cluster_rows(detector.detect(candidate))
        valid, _, score=validate_grid(candidate_rows)
        return score if valid else None
    try:
        perspective=detect_and_rectify(image, evidence=keyboard_evidence)
    except KeyboardPerspectiveError:
        # A clean keyboard may have no closed outer contour.  Use only a
        # connected cluster of already-filtered key-like regions as fallback.
        source_keys=detector.detect(image)
        median_size=float(np.median([max(key.w,key.h) for key in source_keys])) if source_keys else 0.0
        fallback=CONFIG['roi_fallback']
        dilation=int(np.clip(round(median_size * fallback['cluster_dilation_factor']),
                              fallback['min_dilation_px'], fallback['max_dilation_px']))
        try:
            perspective=rectify_from_key_clusters(image, source_keys, evidence=keyboard_evidence,
                                                   min_cluster_keys=fallback['min_cluster_keys'], dilation_px=dilation)
        except KeyboardPerspectiveError as exc:
            cv2.imwrite(str(folder/'annotated.png'),image); return result(iid,image,reasons=[str(exc)],elapsed=(time.perf_counter()-started)*1000)
    roi, confidence, origin=perspective.image, perspective.score, (0,0)
    keys=detector.detect(roi); rows=cluster_rows(keys)
    grid_valid, grid_reasons, _=validate_grid(rows)
    if not grid_valid:
        cv2.imwrite(str(folder/'annotated.png'),image); return result(iid,image,reasons=grid_reasons,keyboard={'detected':True,'confidence':confidence,'layoutType':'unknown','rowsDetected':len(rows),'keysExpected':None,'keysDetected':len(keys),'referenceMode':'none','quality':q},elapsed=(time.perf_counter()-started)*1000)
    defects, _=infer_geometry_defects(rows, origin)
    for defect in defects: defect['bbox']=rectified_bbox_to_source(defect['bbox'], perspective.inverse_matrix)
    states=_source_states(rows, defects, perspective.inverse_matrix)
    annotated=image.copy()
    for d in defects:
        b=d['bbox']
        cv2.rectangle(annotated,(b['x1'],b['y1']),(b['x2'],b['y2']),(0,0,255),2)
    cv2.imwrite(str(folder/'annotated.png'),annotated); cv2.imwrite(str(folder/'rectified.png'),roi); cv2.imwrite(str(folder/'key_grid_debug.png'),draw_grid_debug(roi,rows))
    q['perspectiveScore']=round(perspective.score,2)
    keyboard={'detected':True,'confidence':round(confidence,2),'layoutType':'custom','rowsDetected':len(rows),'keysExpected':None,'keysDetected':len(keys),'referenceMode':'none','quality':q}
    return result(iid,image,'completed',keyboard=keyboard,defects=defects,key_states_result=states,assets={'annotatedImage':f'/api/keyboard-assets/{iid}/annotated.png','rectifiedKeyboardImage':f'/api/keyboard-assets/{iid}/rectified.png','keyGridDebugImage':f'/api/keyboard-assets/{iid}/key_grid_debug.png'},elapsed=(time.perf_counter()-started)*1000)
def handler():
 class H(BaseHTTPRequestHandler):
  def json(self,code,value):
   data=json.dumps(value,ensure_ascii=False,allow_nan=False).encode(); self.send_response(code); self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Content-Length',str(len(data))); self.end_headers(); self.wfile.write(data)
  def do_GET(self):
   path=urlparse(self.path).path
   if path=='/health': return self.json(200,{'status':'ready','configVersion':CONFIG['version'],'models':model_state()})
   match=re.fullmatch(r'/api/keyboard-assets/([0-9a-f-]{36})/([a-z_]+\.png)',path)
   if match and (file:=ROOT/match[1]/match[2]).is_file():
    data=file.read_bytes(); self.send_response(200); self.send_header('Content-Type','image/png'); self.send_header('Content-Length',str(len(data))); self.end_headers(); return self.wfile.write(data)
   self.json(404,{'error':'not_found'})
  def do_POST(self):
   if urlparse(self.path).path!='/analyze': return self.json(404,{'error':'not_found'})
   try:
    length=int(self.headers.get('Content-Length','0'))
    if not 0<length<=CONFIG['max_upload_bytes']: return self.json(413,{'error':'invalid_upload_size'})
    self.json(200,analyze(self.rfile.read(length)))
   except ValueError as e: self.json(422,{'status':'insufficient_evidence','error':str(e)})
   except Exception as e: self.json(500,{'status':'processing_error','error':'Keyboard worker processing failed.'})
 return H
def main():
 p=argparse.ArgumentParser(); p.add_argument('--host',default='127.0.0.1');p.add_argument('--port',type=int,default=8001);a=p.parse_args();Server((a.host,a.port),handler()).serve_forever()
if __name__=='__main__': main()
