from fastapi.testclient import TestClient
import server

def test_model_mode_bypasses_retrieval(monkeypatch):
    monkeypatch.setattr(server.rag,'rag_answer',lambda _: (_ for _ in ()).throw(AssertionError('RAG called')))
    monkeypatch.setattr(server.ollama_client,'chat',lambda system,user:'Обычный ответ')
    response=TestClient(server.app).post('/api/chat',json={'message':'Привет','mode':'model'})
    assert response.status_code==200
    assert response.json()['answer']=='Обычный ответ'
    assert response.json()['sources']==[]
    assert response.json()['mode']=='model'

def test_default_mode_is_rag(monkeypatch):
    monkeypatch.setattr(server.rag,'rag_answer',lambda _: {'answer':'Из базы','sources':[], 'refused':False,'timings':{'total':0}})
    assert TestClient(server.app).post('/api/chat',json={'message':'Вопрос'}).json()['mode']=='rag'
    assert TestClient(server.app).post('/api/chat',json={'message':'Вопрос','mode':'bad'}).status_code==422


def test_new_chat_returns_service_unavailable_when_database_is_down(monkeypatch):
    def unavailable():
        raise server.db.DatabaseUnavailable("PostgreSQL недоступен")

    monkeypatch.setattr(server.db, "connect", unavailable)
    response = TestClient(server.app).post("/api/chats", json={"kind": "text"})
    assert response.status_code == 503
    assert response.json() == {"detail": "PostgreSQL недоступен"}
