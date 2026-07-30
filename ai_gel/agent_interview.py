"""Deterministic requirements gate before costly CAD/CAE execution."""
from __future__ import annotations
from pydantic import BaseModel
class Question(BaseModel): id:str; question:str; options:list[dict]; reason:str
class Readiness(BaseModel): score:int; level:str; missing:list[str]; questions:list[Question]

def clarify(brief:str, fields:dict)->Readiness:
    rules=[('material','Материал изделия?',[('pla','PLA — помещение'),('petg','PETG — влажность/умеренное тепло'),('metal','Металл')],'Прочность, температура и технология зависят от материала.'),('load_n','Максимальная рабочая нагрузка?',[('50','до 50 Н'),('100','50–100 Н'),('custom','Ввести значение')],'Без нагрузки расчёт прочности недостоверен.'),('mounting','Как изделие закреплено?',[('bolts','Болты'),('clamp','Зажим'),('adhesive','Клей')],'Опоры определяют граничные условия FEA.'),('environment','Условия эксплуатации?',[('indoor','Помещение'),('outdoor','Улица'),('harsh','Агрессивная среда')],'Влияет на материал, IP-защиту и допуски.'),('manufacturing','Технология изготовления?',[('fdm','FDM-печать'),('cnc','ЧПУ'),('molding','Литьё')],'Определяет DFM-ограничения.')]
    missing=[];qs=[]
    for key,q,opts,reason in rules:
        if fields.get(key) in (None,'',0): missing.append(key);qs.append(Question(id=key,question=q,options=[{'id':a,'label':b} for a,b in opts],reason=reason))
    score=round(100*(len(rules)-len(missing))/len(rules)); return Readiness(score=score,level='green' if score>=80 else 'amber' if score>=50 else 'red',missing=missing,questions=qs[:5])
