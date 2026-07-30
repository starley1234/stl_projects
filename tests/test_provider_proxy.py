import os
from ai_gel.providers.service import ProviderService

def test_proxy_url_is_passed_to_httpx(monkeypatch):
 captured={}
 class FakeClient:
  def __init__(self,**kwargs):captured.update(kwargs)
  def __enter__(self):return self
  def __exit__(self,*args):pass
 monkeypatch.setattr('ai_gel.providers.service.httpx.Client',FakeClient)
 with ProviderService()._client({'proxy_url':'http://proxy.local:8080','proxy_env':None},10):pass
 assert captured['proxy']=='http://proxy.local:8080'

def test_proxy_env_has_priority(monkeypatch):
 captured={}; monkeypatch.setenv('CORP_PROXY','http://secret-proxy:3128')
 class FakeClient:
  def __init__(self,**kwargs):captured.update(kwargs)
  def __enter__(self):return self
  def __exit__(self,*args):pass
 monkeypatch.setattr('ai_gel.providers.service.httpx.Client',FakeClient)
 with ProviderService()._client({'proxy_url':'http://ignored:8080','proxy_env':'CORP_PROXY'},10):pass
 assert captured['proxy']=='http://secret-proxy:3128'
