import hashlib
import hmac
import secrets
import time
import os
from fastapi import HTTPException,Request
from pydantic import BaseModel,Field
from apps.api import mail
from apps.api.visuals import unicorn_project_id

def install_account_security(app,connect,digest,limit_identifier):
    class Email(BaseModel):email:str=Field(min_length=5,max_length=254)
    class Token(BaseModel):token:str=Field(min_length=20,max_length=100)
    class Reset(Token):password:str=Field(min_length=10,max_length=128)
    class Password(BaseModel):
        current_password:str=Field(min_length=1,max_length=128)
        new_password:str=Field(min_length=10,max_length=128)

    def send_token(user,purpose):
        token=secrets.token_urlsafe(32)
        hashed=hashlib.sha256(token.encode()).hexdigest()
        c=connect()
        try:
            with c:
                c.execute('UPDATE account_tokens SET used=1 WHERE user_id=? AND purpose=?',(user['id'],purpose))
                c.execute('INSERT INTO account_tokens(hash,user_id,purpose,expires) VALUES(?,?,?,?)',(hashed,user['id'],purpose,time.time()+1800))
            try:mail.send_account_email(user['email'],purpose,token)
            except Exception:
                with c:c.execute('DELETE FROM account_tokens WHERE hash=?',(hashed,))
                raise HTTPException(503,'Email delivery is unavailable. Try again later.')
        finally:c.close()

    @app.get('/api/v1/auth/capabilities')
    def capabilities():return {'unicorn_project_id':unicorn_project_id(),'email_delivery':mail.configured(),'verification_required':os.environ.get('DOCUPILOT_ENV')=='production','environment':os.environ.get('DOCUPILOT_ENV','development')}

    @app.post('/api/v1/auth/forgot-password')
    def forgot(body:Email):
        limit_identifier('forgot-password',body.email)
        if not mail.configured():raise HTTPException(503,'Email delivery is not configured. Contact the workspace operator.')
        c=connect()
        try:user=c.execute('SELECT id,email FROM users WHERE email=?',(body.email.strip().lower(),)).fetchone()
        finally:c.close()
        if user:send_token(user,'reset')
        return {'message':'If this email has an account, a recovery link has been sent.'}

    @app.post('/api/v1/auth/send-verification')
    def send_verification(request:Request):
        limit_identifier('send-verification',request.state.user['id'])
        if not mail.configured():raise HTTPException(503,'Email delivery is not configured. Contact the workspace operator.')
        if not request.state.user['email_verified']:send_token(request.state.user,'verify')
        return {'message':'Check your inbox for the verification link.'}

    def consume(c,token,purpose):
        hashed=hashlib.sha256(token.encode()).hexdigest()
        row=c.execute('SELECT * FROM account_tokens WHERE hash=? AND purpose=? AND used=0 AND expires>?',(hashed,purpose,time.time())).fetchone()
        if not row:raise HTTPException(400,'This link is invalid, expired, or already used. Request a new link.')
        c.execute('UPDATE account_tokens SET used=1 WHERE hash=?',(hashed,))
        return row['user_id']

    @app.post('/api/v1/auth/verify-email')
    def verify(body:Token):
        c=connect()
        try:
            with c:
                c.execute('BEGIN IMMEDIATE')
                user_id=consume(c,body.token,'verify')
                c.execute('UPDATE users SET email_verified=1 WHERE id=?',(user_id,))
        finally:c.close()
        return {'message':'Email verified. You can return to your workspace.'}

    @app.post('/api/v1/auth/reset-password')
    def reset(body:Reset):
        salt=secrets.token_hex(16)
        hashed=digest(body.password,salt)
        c=connect()
        try:
            with c:
                c.execute('BEGIN IMMEDIATE')
                user_id=consume(c,body.token,'reset')
                c.execute('UPDATE users SET password=?,salt=? WHERE id=?',(hashed,salt,user_id))
                c.execute('DELETE FROM sessions WHERE user_id=?',(user_id,))
                c.execute("UPDATE account_tokens SET used=1 WHERE user_id=? AND purpose='reset'",(user_id,))
        finally:c.close()
        return {'message':'Password reset. Sign in with your new password.'}

    @app.post('/api/v1/auth/change-password')
    def change(body:Password,request:Request):
        limit_identifier('change-password',request.state.user['id'])
        c=connect()
        try:
            with c:
                c.execute('BEGIN IMMEDIATE')
                user=c.execute('SELECT * FROM users WHERE id=?',(request.state.user['id'],)).fetchone()
                if not hmac.compare_digest(digest(body.current_password,user['salt']),user['password']):raise HTTPException(400,'Current password is incorrect')
                salt=secrets.token_hex(16)
                c.execute('UPDATE users SET password=?,salt=? WHERE id=?',(digest(body.new_password,salt),salt,user['id']))
                current=hashlib.sha256(request.cookies.get('docupilot_session','').encode()).hexdigest()
                c.execute('DELETE FROM sessions WHERE user_id=? AND token!=?',(user['id'],current))
                c.execute("UPDATE account_tokens SET used=1 WHERE user_id=? AND purpose='reset'",(user['id'],))
        finally:c.close()
        return {'message':'Password updated. Other sessions have been signed out.'}

    @app.get('/api/v1/auth/sessions')
    def sessions(request:Request):
        current=hashlib.sha256(request.cookies.get('docupilot_session','').encode()).hexdigest()
        c=connect()
        try:return [{'id':r['token'][:16],'expires':r['expires'],'current':r['token']==current} for r in c.execute('SELECT token,expires FROM sessions WHERE user_id=? AND expires>? ORDER BY expires DESC',(request.state.user['id'],time.time()))]
        finally:c.close()

    @app.delete('/api/v1/auth/sessions/{session_id}')
    def revoke(session_id:str,request:Request):
        if len(session_id)!=16:raise HTTPException(400,'Invalid session')
        c=connect()
        try:
            with c:
                cur=c.execute('DELETE FROM sessions WHERE user_id=? AND substr(token,1,16)=?',(request.state.user['id'],session_id))
                if not cur.rowcount:raise HTTPException(404,'Session not found')
        finally:c.close()
        return {'ok':True}
