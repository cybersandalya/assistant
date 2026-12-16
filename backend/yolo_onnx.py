import io, threading
from collections import Counter
import numpy as np
from PIL import Image, ImageOps
import config

COCO_EN = 'person,bicycle,car,motorcycle,airplane,bus,train,truck,boat,traffic light,fire hydrant,stop sign,parking meter,bench,bird,cat,dog,horse,sheep,cow,elephant,bear,zebra,giraffe,backpack,umbrella,handbag,tie,suitcase,frisbee,skis,snowboard,sports ball,kite,baseball bat,baseball glove,skateboard,surfboard,tennis racket,bottle,wine glass,cup,fork,knife,spoon,bowl,banana,apple,sandwich,orange,broccoli,carrot,hot dog,pizza,donut,cake,chair,couch,potted plant,bed,dining table,toilet,tv,laptop,mouse,remote,keyboard,cell phone,microwave,oven,toaster,sink,refrigerator,book,clock,vase,scissors,teddy bear,hair drier,toothbrush'.split(',')
COCO_RU = 'человек,велосипед,автомобиль,мотоцикл,самолёт,автобус,поезд,грузовик,лодка,светофор,пожарный гидрант,знак стоп,паркомат,скамейка,птица,кошка,собака,лошадь,овца,корова,слон,медведь,зебра,жираф,рюкзак,зонт,сумка,галстук,чемодан,фрисби,лыжи,сноуборд,мяч,воздушный змей,бейсбольная бита,бейсбольная перчатка,скейтборд,доска для сёрфинга,теннисная ракетка,бутылка,бокал,чашка,вилка,нож,ложка,миска,банан,яблоко,сэндвич,апельсин,брокколи,морковь,хот-дог,пицца,пончик,торт,стул,диван,растение в горшке,кровать,обеденный стол,унитаз,телевизор,ноутбук,мышь,пульт,клавиатура,мобильный телефон,микроволновка,духовка,тостер,раковина,холодильник,книга,часы,ваза,ножницы,плюшевый медведь,фен,зубная щётка'.split(',')
assert len(COCO_EN) == len(COCO_RU) == 80
_session = None
_lock = threading.Lock()

def session():
    global _session
    with _lock:
        if _session is None:
            import onnxruntime as ort
            if not config.YOLO_MODEL_PATH.is_file():
                raise FileNotFoundError('Нет весов YOLO: запустите backend/prepare_vision.py')
            options = ort.SessionOptions()
            options.intra_op_num_threads = 4
            _session = ort.InferenceSession(str(config.YOLO_MODEL_PATH), options, providers=['CPUExecutionProvider'])
    return _session

def nms(boxes, scores, threshold=.5):
    order = scores.argsort()[::-1]
    keep = []
    while order.size:
        i = order[0]; keep.append(int(i)); rest = order[1:]
        low = np.maximum(boxes[i,:2], boxes[rest,:2])
        high = np.minimum(boxes[i,2:], boxes[rest,2:])
        inter = np.maximum(high-low, 0).prod(axis=1)
        areas = np.maximum(boxes[:,2:]-boxes[:,:2], 0).prod(axis=1)
        iou = inter / np.maximum(areas[i]+areas[rest]-inter, 1e-9)
        order = rest[iou <= threshold]
    return keep

def detect(data):
    image = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert('RGB')
    image.thumbnail((1600,1600))
    width,height=image.size
    model=session()
    shape=model.get_inputs()[0].shape
    target_h=shape[2] if isinstance(shape[2],int) else 640
    target_w=shape[3] if isinstance(shape[3],int) else 640
    scale=min(target_w/width,target_h/height)
    size=(round(width*scale),round(height*scale))
    pad=((target_w-size[0])//2,(target_h-size[1])//2)
    canvas=Image.new('RGB',(target_w,target_h),(114,114,114))
    canvas.paste(image.resize(size),pad)
    tensor=np.asarray(canvas,dtype=np.float32).transpose(2,0,1)[None]/255
    model=session()
    rows=np.asarray(model.run(None,{model.get_inputs()[0].name:tensor})[0]).squeeze(0)
    if rows.shape[0]==84: rows=rows.T
    if rows.ndim!=2 or rows.shape[1]!=84: raise ValueError('Нужен сырой YOLO11 ONNX без NMS, выход (1,84,8400)')
    classes=rows[:,4:].argmax(axis=1); scores=rows[:,4:].max(axis=1)
    mask=np.isfinite(rows).all(axis=1)&(scores>=.3)
    rows,classes,scores=rows[mask],classes[mask],scores[mask]
    xywh=rows[:,:4].copy()
    if xywh.size and xywh.max()<=1: xywh*=np.array([target_w,target_h,target_w,target_h])
    boxes=np.column_stack((xywh[:,:2]-xywh[:,2:]/2,xywh[:,:2]+xywh[:,2:]/2))
    keep=[]
    for cls in np.unique(classes):
        indices=np.flatnonzero(classes==cls)
        keep.extend(indices[nms(boxes[indices],scores[indices])])
    keep=sorted(keep,key=lambda i: scores[i],reverse=True)[:30]
    detections=[{'label':COCO_RU[classes[i]],'label_en':COCO_EN[classes[i]],'confidence':round(float(scores[i]),4), 'box':[round(float(v),1) for v in np.clip((boxes[i]-np.array([*pad,*pad]))/scale, [0,0,0,0], [width,height,width,height])]} for i in keep]
    return {'detections':detections,'counts':dict(Counter(d['label'] for d in detections))}
