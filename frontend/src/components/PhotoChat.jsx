import { useEffect, useRef, useState } from 'react'
import { api, uid } from '../api.js'
import Message from './Message.jsx'
export default function PhotoChat({ chatId, onChatCreated, onChatTouched }) {
  const [messages,setMessages]=useState([]),[file,setFile]=useState(null),[preview,setPreview]=useState('')
  const [question,setQuestion]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false)
  const current=useRef(chatId),skip=useRef(null),list=useRef(null)
  useEffect(()=>{current.current=chatId;if(skip.current===chatId&&chatId){skip.current=null;return}
    let cancelled=false;setMessages([]);setError('')
    if(chatId)api.getChat(chatId).then(c=>{if(!cancelled)setMessages(c.messages)}).catch(e=>{if(!cancelled)setError(e.message)})
    return()=>{cancelled=true}
  },[chatId])
  useEffect(()=>{if(!file){setPreview('');return}const url=URL.createObjectURL(file);setPreview(url);return()=>URL.revokeObjectURL(url)},[file])
  useEffect(()=>{if(list.current)list.current.scrollTop=list.current.scrollHeight},[messages])
  function choose(f){if(!f)return;if(!f.type.startsWith('image/')){setError('Выберите изображение');return}if(f.size>15*1024*1024){setError('Изображение больше 15 МБ');return}setFile(f);setError('')}
  async function send(e){e.preventDefault();if(!file||busy)return;setBusy(true);setError('');let id=chatId
    const temp=uid(),text=question.trim()||'Что на этой картинке?'
    setMessages(m=>[...m,{id:temp,role:'user',text,pending:true}])
    try{if(!id){const c=await api.createChat('photo');if(current.current!==id)return;id=c.id;skip.current=id;current.current=id;onChatCreated(c)}
      const result=await api.vision(file,text,id)
      if(current.current===id){setMessages(m=>[...m.filter(x=>x.id!==temp),result.userMessage,result.assistantMessage]);setFile(null);setQuestion('')}
      onChatTouched(id,text)
    }catch(e){if(current.current===id){setError(e.message);setMessages(m=>m.map(x=>x.id===temp?{...x,pending:false}:x))}}finally{setBusy(false)}
  }
  return <div className="chat" onDragOver={e=>e.preventDefault()} onDrop={e=>{e.preventDefault();choose(e.dataTransfer.files[0])}} onPaste={e=>{const f=Array.from(e.clipboardData.items).find(x=>x.type.startsWith('image/'))?.getAsFile();if(f){e.preventDefault();choose(f)}}}>
    <div className="messages" ref={list} aria-live="polite">{messages.length===0&&<div className="welcome"><h2>Что на фотографии?</h2><p>Загрузите, перетащите или вставьте изображение. Детектор распознаёт 80 категорий объектов.</p></div>}{messages.map(m=><Message key={m.id} message={m}/>)}</div>
    <form className="composer" onSubmit={send}>{error&&<p role="alert" className="error-text">{error}</p>}{preview&&<img src={preview} alt="Предпросмотр" style={{maxHeight:150,maxWidth:'100%'}}/>}
      <label>Изображение <input type="file" accept="image/*" disabled={busy} onChange={e=>choose(e.target.files[0])}/></label>
      <div className="composer-box"><textarea aria-label="Вопрос по фото" placeholder="Вопрос по фото (необязательно)" value={question} maxLength={500} onChange={e=>setQuestion(e.target.value)}/><button disabled={!file||busy} type="submit">{busy?'Распознаю…':'Отправить'}</button></div>
    </form></div>
}
