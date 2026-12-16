import io
import json
import requests
import config
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError
import chats
import yolo_onnx
def formulate(counts, question):
    fallback = 'На фото: '+', '.join(f'{label} — {count}' for label,count in counts.items())+'.' if counts else 'Детектор не обнаружил знакомых объектов на фото.'
    if not counts:
        return fallback
    # Принимаем только пары из детектора: свободный текст модели не попадает в ответ.
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.post(config.OLLAMA_URL+'/api/chat', json={
                'model':config.CHAT_MODEL, 'stream':False, 'think':False, 'format':'json',
                'messages':[{'role':'system','content':'Верни JSON объект counts с точными названиями и числами из данных. Ничего не добавляй и не пропускай. Можно менять только порядок объектов с учётом вопроса.'},
                            {'role':'user','content':json.dumps({'question':question,'counts':counts},ensure_ascii=False)}],
                'options':{'num_predict':256,'temperature':0}}, timeout=20)
            response.raise_for_status()
            proposed=json.loads(response.json()['message']['content'])['counts']
            if not isinstance(proposed,dict) or proposed != counts or any(type(v) is not int for v in proposed.values()):
                return fallback
            return 'На фото: '+', '.join(f'{label} — {count}' for label,count in proposed.items())+'.'
    except (requests.RequestException,ValueError,KeyError,TypeError):
        return fallback

router=APIRouter(prefix='/api',tags=['vision'])

@router.post('/vision')
def vision(file: UploadFile=File(...), question: str=Form(''), chatId: str=Form('')):
    if not (file.content_type or '').startswith('image/'):
        raise HTTPException(400,'Нужен файл изображения')
    data=file.file.read(15*1024*1024+1)
    if not data: raise HTTPException(400,'Пустое изображение')
    if len(data)>15*1024*1024: raise HTTPException(413,'Изображение больше 15 МБ')
    question=question.strip()[:500] or 'Что на этой картинке?'
    if chatId:
        chat=chats.get_chat(chatId)
        if not chat or chat['kind']!='photo': raise HTTPException(404,'Чат фотографий не найден')
    try:
        result=yolo_onnx.detect(data)
    except FileNotFoundError as e: raise HTTPException(503,str(e))
    except ValueError as e: raise HTTPException(503,str(e))
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise HTTPException(400,'Не удалось прочитать изображение')
    counts=result['counts']
    answer=formulate(counts,question)
    user=assistant=None
    if chatId:
        # Перекодируем в PNG: сохраняем проверенное изображение, а не произвольный файл.
        image=ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert('RGB'); image.thumbnail((1600,1600))
        mid=chats.new_id(); folder=chats.chat_dir(chatId); folder.mkdir(parents=True,exist_ok=True)
        name=mid+'.png';image.save(folder/name)
        user=chats.serialize_message(chats.add_message(chatId,'user',question,image_name=name,message_id=mid))
        chats.set_title_from_question(chatId,question)
        assistant=chats.serialize_message(chats.add_message(chatId,'assistant',answer,meta=result))
    return {**result,'answer':answer,'userMessage':user,'assistantMessage':assistant}
