import os
import re
import tempfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
import pytest

TMP = tempfile.TemporaryDirectory()
os.environ['REDLINE_DATA'] = TMP.name
os.environ['REDLINE_SECRET'] = 'test-only-secret-not-for-deployment'
import app as redline


def token(client, path='/'):
    r = client.get(path)
    return re.search(r'name="token" value="([^"]+)"', r.text)[1]


def account(c, name):
    pw='demo-password-123'
    r=c.post('/register', data={'username':name,'password':pw,'token':token(c,'/register')},follow_redirects=False)
    assert r.status_code==303 and r.headers['location'].startswith('/login')
    r=c.post('/login',data={'username':name,'password':pw,'token':token(c,'/login')})
    assert r.status_code==200 and 'My files' in r.text


def upload(c, name='hello.txt', payload=b'hello'):
    return c.post('/upload',data={'token':token(c)},files={'file':(name,payload)},follow_redirects=False)


def test_full_workflow():
    with TestClient(redline.app) as a, TestClient(redline.app) as b:
        assert a.get('/health').json()['status']=='ok'
        assert a.get('/',follow_redirects=False).headers['location']=='/login'
        account(a,'alice'); account(b,'bob')
        assert upload(a).status_code==303
        page=a.get('/').text
        assert 'hello.txt' in page and '5 B' in page
        fid=re.search(r'/download/([a-f0-9]+)',page)[1]
        assert a.get('/download/'+fid).content==b'hello'
        assert b.get('/download/'+fid).status_code==404
        assert 'hello.txt' not in b.get('/').text
        assert b.post('/delete/'+fid,data={'token':token(b)}).status_code==404
        assert a.post('/delete/'+fid,data={'token':'wrong'}).status_code==403
        assert a.post('/delete/'+fid,data={'token':token(a)}).status_code==200
        assert a.get('/download/'+fid).status_code==404
        assert a.post('/logout',data={'token':token(a)}).status_code==200
        assert a.get('/',follow_redirects=False).headers['location']=='/login'


def test_persistence_and_limits(monkeypatch):
    with TestClient(redline.app) as a:
        account(a,'persistent')
        assert upload(a,'persist.txt',b'abc').status_code==303
    with TestClient(redline.app) as a:
        a.post('/login',data={'username':'persistent','password':'demo-password-123','token':token(a,'/login')})
        assert 'persist.txt' in a.get('/').text
        monkeypatch.setattr(redline,'MAX_FILE',4)
        assert 'exceeds' in upload(a,'too-big.txt',b'12345').headers['location']
        monkeypatch.setattr(redline,'QUOTA',4)
        assert 'quota' in upload(a,'too-much.txt',b'12').headers['location']
        assert 'too-big.txt' not in a.get('/').text
        assert 'too-much.txt' not in a.get('/').text


def test_multiple_clients_and_filename():
    with TestClient(redline.app) as a, TestClient(redline.app) as b:
        account(a,'parallel1'); account(b,'parallel2')
        with ThreadPoolExecutor(max_workers=2) as executor:
            ra=executor.submit(upload,a,'../first.txt',b'1')
            rb=executor.submit(upload,b,'second.txt',b'2')
            assert ra.result().status_code==303 and rb.result().status_code==303
        assert 'first.txt' in a.get('/').text and 'second.txt' not in a.get('/').text
        assert 'second.txt' in b.get('/').text
        assert not (Path(TMP.name)/'first.txt').exists()
