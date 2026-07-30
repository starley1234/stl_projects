"""One-time token bootstrap; prints the secret exactly once."""
import argparse,os,secrets,uuid
from psycopg import connect
from ai_gel.auth import digest
p=argparse.ArgumentParser();p.add_argument('--name',required=True);p.add_argument('--role',choices=['viewer','engineer','admin'],default='admin');a=p.parse_args()
url=os.environ['AI_GEL_DATABASE_URL'];token='agel_'+secrets.token_urlsafe(32)
with connect(url) as c:c.execute('INSERT INTO api_tokens(id,name,token_hash,role) VALUES(%s,%s,%s,%s)',(str(uuid.uuid4()),a.name,digest(token),a.role))
print('Save this token now; it cannot be recovered:');print(token)
