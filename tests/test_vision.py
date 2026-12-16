import io
from unittest.mock import Mock
import numpy as np
from PIL import Image
from fastapi import FastAPI
from fastapi.testclient import TestClient
import vision
from yolo_onnx import nms, COCO_EN, COCO_RU

def test_nms_removes_overlapping_boxes():
    boxes=np.array([[0,0,10,10],[1,1,11,11],[30,30,40,40]])
    assert nms(boxes,np.array([.9,.8,.7])) == [0,2]
    assert len(COCO_EN)==len(COCO_RU)==80

def test_vision_rejects_invalid_and_returns_counts(monkeypatch):
    app=FastAPI();app.include_router(vision.router);client=TestClient(app)
    assert client.post('/api/vision',files={'file':('x.txt',b'x','text/plain')}).status_code==400
    assert client.post('/api/vision',files={'file':('x.png',b'bad','image/png')}).status_code==400
    monkeypatch.setattr(vision.yolo_onnx,'detect',lambda _: {'detections':[],'counts':{'кошка':3}})
    monkeypatch.setattr(vision,'formulate',lambda counts,q:'На фото: кошка — 3.')
    output=io.BytesIO();Image.new('RGB',(32,32)).save(output,format='PNG')
    result=client.post('/api/vision',files={'file':('x.png',output.getvalue(),'image/png')})
    assert result.status_code==200
    assert result.json()['counts']=={'кошка':3}

def test_hallucinated_counts_fall_back(monkeypatch):
    response=Mock();response.json.return_value={'message':{'content':'{"counts":{"кошка":4,"собака":1}}'}}
    session=Mock();session.__enter__=Mock(return_value=session);session.__exit__=Mock(return_value=False)
    session.post.return_value=response
    monkeypatch.setattr(vision.requests,'Session',lambda:session)
    assert vision.formulate({'кошка':3},'Сколько?')=='На фото: кошка — 3.'
