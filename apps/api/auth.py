import hashlib
import hmac
import secrets
import sqlite3
import time
import os
from contextvars import ContextVar
from pathlib import Path
from typing import Literal

from fastapi import HTTPException, Request, Response, Query
from pydantic import BaseModel, Field
from apps.api.database import connect_accounts, is_integrity_error
from apps.api.schema import ensure_scope, at_head
from apps.api.auth_limits import consume,Rule,PROTECTED_ACTIONS,LimitsUnavailable,enforce_identifier
from starlette.concurrency import run_in_threadpool

tenant_path: ContextVar[Path | None] = ContextVar('tenant_path', default=None)
actor_id: ContextVar[str | None] = ContextVar('actor_id', default=None)

def install_auth(app, root, initialize):
    def connect():
        return connect_accounts(root)

    def limit_identifier(action,identity):enforce_identifier(connect,action,identity)

    ensure_scope(root,'accounts')

    class Credentials(BaseModel):
        email: str = Field(min_length=5, max_length=254)
        password: str = Field(min_length=10, max_length=128)
        workspace: str = Field(default='My workspace', min_length=1, max_length=80)
        customer_type: Literal['accounting','distribution','finance'] = 'finance'

    def digest(password, salt):
        return hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 600000).hex()

    def session(response, user_id):
        token = secrets.token_urlsafe(32)
        c = connect()
        try:
            with c: c.execute('INSERT INTO sessions(token,user_id,expires,workspace_id) VALUES(?,?,?,?)', (hashlib.sha256(token.encode()).hexdigest(),user_id,time.time()+43200,user_id))
        finally: c.close()
        response.set_cookie('docupilot_session', token, httponly=True, samesite='strict', secure=os.environ.get('COOKIE_SECURE')=='1', max_age=43200)

    @app.middleware('http')
    async def authenticate(request: Request, call_next):
        if request.url.path.startswith('/api/v1/') and not request.url.path.startswith('/api/v1/health/') and not at_head(root,'accounts'):
            from fastapi.responses import JSONResponse
            return JSONResponse({'detail':'Database maintenance is required. Please contact your administrator.'},status_code=503)
        if request.method not in ('GET','HEAD','OPTIONS'):
            origin=request.headers.get('origin')
            allowed=set(origin.strip() for origin in os.environ.get('ALLOWED_ORIGINS','http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:8000,http://127.0.0.1:8010').split(','))
            if origin and origin not in allowed:
                from fastapi.responses import JSONResponse
                return JSONResponse({'detail':'Untrusted request origin'},status_code=403)
        action=request.url.path.removeprefix('/api/v1/auth/')
        if request.method=='POST' and action in PROTECTED_ACTIONS:
            ip=request.client.host if request.client else 'unknown'
            from fastapi.responses import JSONResponse
            try:decision=await run_in_threadpool(consume,connect,[Rule('ip:'+action,ip,10),Rule('ip:all-auth',ip,60)])
            except LimitsUnavailable as error:return JSONResponse({'detail':str(error)},status_code=503,headers={'Retry-After':'3'})
            if not decision.allowed:return JSONResponse({'detail':'Too many attempts. Try again shortly.'},status_code=429,headers={'Retry-After':str(decision.retry_after)})
        if not request.url.path.startswith('/api/v1/') or request.url.path in ('/api/v1/auth/login','/api/v1/auth/signup','/api/v1/health/live','/api/v1/health/ready','/api/v1/auth/capabilities','/api/v1/auth/forgot-password','/api/v1/auth/reset-password','/api/v1/auth/verify-email'):
            return await call_next(request)
        c = connect()
        try:
            token = hashlib.sha256(request.cookies.get('docupilot_session','').encode()).hexdigest()
            user = c.execute('''SELECT users.id,users.email,users.email_verified,organizations.name AS workspace,organizations.customer_type,sessions.workspace_id,memberships.role
                FROM sessions JOIN users ON users.id=sessions.user_id
                JOIN memberships ON memberships.user_id=users.id AND memberships.workspace_id=sessions.workspace_id
                JOIN organizations ON organizations.id=sessions.workspace_id
                WHERE token=? AND expires>?''',(token,time.time())).fetchone()
        finally: c.close()
        if not user:
            from fastapi.responses import JSONResponse
            return JSONResponse({'detail':'Sign in to continue'},status_code=401)
        request.state.user = dict(user)
        if user['role'] not in ('owner','admin','reviewer','viewer') and not request.url.path.startswith('/api/v1/auth/'):
            from fastapi.responses import JSONResponse
            return JSONResponse({'detail':'Your workspace role is not supported. Contact your workspace administrator.','code':'unsupported_role'},status_code=403)
        expected_workspace=request.headers.get('X-Workspace-ID')
        if request.method not in ('GET','HEAD','OPTIONS') and not request.url.path.startswith('/api/v1/auth/') and expected_workspace and expected_workspace!=user['workspace_id']:
            from fastapi.responses import JSONResponse
            return JSONResponse({'detail':'Your active workspace changed. Refresh before retrying this action.','code':'workspace_changed'},status_code=409)
        if os.environ.get('DOCUPILOT_ENV')=='production' and not user['email_verified'] and request.url.path not in ('/api/v1/auth/me','/api/v1/auth/logout','/api/v1/auth/send-verification','/api/v1/auth/sessions','/api/v1/auth/change-password'):
            from fastapi.responses import JSONResponse
            return JSONResponse({'detail':'Verify your email to access this workspace. Open Account security from your profile menu.'},status_code=403)
        if request.method not in ('GET','HEAD','OPTIONS') and user['role']=='viewer' and not request.url.path.startswith('/api/v1/auth/'):
            from fastapi.responses import JSONResponse
            return JSONResponse({'detail':'Your viewer role cannot change workspace data'},status_code=403)
        if request.method not in ('GET','HEAD','OPTIONS') and request.url.path=='/api/v1/settings' and user['role'] not in ('owner','admin'):
            from fastapi.responses import JSONResponse
            return JSONResponse({'detail':'Only workspace administrators can change settings'},status_code=403)
        if request.method=='POST' and request.url.path.startswith('/api/v1/documents/') and request.url.path.endswith('/purge') and user['role'] not in ('owner','admin'):
            from fastapi.responses import JSONResponse
            return JSONResponse({'detail':'Only workspace administrators can delete documents permanently'},status_code=403)
        path = root / 'workspaces' / user['workspace_id']
        if not request.url.path.startswith('/api/v1/auth/') and not at_head(path,'workspace'):
            from fastapi.responses import JSONResponse
            return JSONResponse({'detail':'This workspace requires database maintenance. Please contact your administrator.'},status_code=503)
        marker = tenant_path.set(path)
        actor_marker=actor_id.set(user['id'])
        try: return await call_next(request)
        finally:
            tenant_path.reset(marker)
            actor_id.reset(actor_marker)

    @app.post('/api/v1/auth/signup')
    def signup(body: Credentials, response: Response):
        email=body.email.strip().lower()
        limit_identifier('signup',email)
        if '@' not in email: raise HTTPException(400,'Enter a valid email')
        if not body.workspace.strip():raise HTTPException(400,'Workspace name cannot be blank')
        user_id=secrets.token_hex(16)
        salt=secrets.token_hex(16)
        c=connect()
        try:
            with c:
                c.execute('INSERT INTO users(id,email,password,salt,workspace) VALUES(?,?,?,?,?)',(user_id,email,digest(body.password,salt),salt,body.workspace))
                c.execute('INSERT INTO organizations VALUES(?,?,?,?,?)',(user_id,body.workspace,body.customer_type,user_id,time.time()))
                c.execute("INSERT INTO memberships VALUES(?,?,'owner')",(user_id,user_id))
                initialize(root / 'workspaces' / user_id)
        except Exception as error:
            if is_integrity_error(error):raise HTTPException(409,'An account with this email already exists')
            raise
        finally: c.close()
        session(response,user_id)
        return {'email':email,'workspace':body.workspace}

    @app.post('/api/v1/auth/login')
    def login(body: Credentials, response: Response):
        limit_identifier('login',body.email)
        c=connect()
        try: user=c.execute('SELECT * FROM users WHERE email=?',(body.email.strip().lower(),)).fetchone()
        finally: c.close()
        salt=user['salt'] if user else '00'*16
        candidate=digest(body.password,salt)
        if not user or not hmac.compare_digest(candidate,user['password']): raise HTTPException(401,'Invalid email or password')
        session(response,user['id'])
        return {'email':user['email'],'workspace':user['workspace']}

    @app.get('/api/v1/auth/me')
    def me(request: Request): return request.state.user

    @app.post('/api/v1/auth/logout')
    def logout(request: Request,response: Response):
        c=connect()
        try:
            with c: c.execute('DELETE FROM sessions WHERE token=?',(hashlib.sha256(request.cookies.get('docupilot_session','').encode()).hexdigest(),))
        finally: c.close()
        response.delete_cookie('docupilot_session')
        return {'ok':True}

    class Invite(BaseModel):
        email: str = Field(min_length=5,max_length=254)
        role: Literal['admin','reviewer','viewer'] = 'reviewer'

    class Switch(BaseModel): workspace_id: str
    class Accept(BaseModel): token: str = Field(min_length=20,max_length=100)

    def administrator(request):
        if request.state.user['role'] not in ('owner','admin'): raise HTTPException(403,'Administrator role required')

    @app.get('/api/v1/auth/workspaces')
    def workspaces(request: Request):
        c=connect()
        try: return [dict(r) for r in c.execute('SELECT workspace_id,role,organizations.name,organizations.customer_type FROM memberships JOIN organizations ON organizations.id=memberships.workspace_id WHERE user_id=?',(request.state.user['id'],))]
        finally: c.close()

    class Organization(BaseModel):
        name: str = Field(min_length=1,max_length=80)
        customer_type: Literal['accounting','distribution','finance'] = 'finance'

    @app.post('/api/v1/auth/workspaces',status_code=201)
    def create_workspace(body: Organization,request: Request):
        name=body.name.strip()
        if not name:raise HTTPException(400,'Workspace name cannot be blank')
        organization_id=secrets.token_hex(16)
        c=connect()
        try:
            with c:
                c.execute('BEGIN IMMEDIATE')
                owned=c.execute('SELECT COUNT(*) FROM organizations WHERE owner_id=?',(request.state.user['id'],)).fetchone()[0]
                if owned>=20:raise HTTPException(400,'You can own up to 20 workspaces')
                initialize(root/'workspaces'/organization_id)
                c.execute('INSERT INTO organizations VALUES(?,?,?,?,?)',(organization_id,name,body.customer_type,request.state.user['id'],time.time()))
                c.execute("INSERT INTO memberships VALUES(?,?,'owner')",(request.state.user['id'],organization_id))
        finally:c.close()
        return {'workspace_id':organization_id,'name':name,'customer_type':body.customer_type,'role':'owner'}

    @app.post('/api/v1/auth/switch')
    def switch(body: Switch,request: Request):
        c=connect()
        try:
            with c:
                if not c.execute('SELECT 1 FROM memberships WHERE user_id=? AND workspace_id=?',(request.state.user['id'],body.workspace_id)).fetchone(): raise HTTPException(403,'Workspace membership required')
                c.execute('UPDATE sessions SET workspace_id=? WHERE token=?',(body.workspace_id,hashlib.sha256(request.cookies.get('docupilot_session','').encode()).hexdigest()))
        finally: c.close()
        return {'ok':True}

    @app.get('/api/v1/organization/members')
    def members(request: Request):
        c=connect()
        try: return [dict(r) for r in c.execute('SELECT users.id,email,role FROM memberships JOIN users ON users.id=memberships.user_id WHERE workspace_id=?',(request.state.user['workspace_id'],))]
        finally: c.close()

    @app.post('/api/v1/organization/invitations')
    def invite(body: Invite,request: Request):
        administrator(request)
        email=body.email.strip().lower()
        if '@' not in email: raise HTTPException(400,'Enter a valid email')
        token=secrets.token_urlsafe(32)
        c=connect()
        try:
            with c: c.execute('INSERT INTO invitations(token,email,workspace_id,role,expires) VALUES(?,?,?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),email,request.state.user['workspace_id'],body.role,time.time()+86400))
        finally: c.close()
        return {'id':hashlib.sha256(token.encode()).hexdigest(),'token':token,'email':email,'expires_in_hours':24}

    @app.get('/api/v1/organization/invitations')
    def pending_invitations(request: Request,limit: int=Query(20,ge=1,le=50),offset: int=Query(0,ge=0,le=10000)):
        administrator(request)
        workspace=request.state.user['workspace_id'];now=time.time();c=connect()
        try:
            total=c.execute('SELECT COUNT(*) FROM invitations WHERE workspace_id=? AND accepted=0 AND expires>?',(workspace,now)).fetchone()[0]
            rows=c.execute('SELECT token AS id,email,role,expires FROM invitations WHERE workspace_id=? AND accepted=0 AND expires>? ORDER BY expires DESC,token ASC LIMIT ? OFFSET ?',(workspace,now,limit,offset)).fetchall()
        finally:c.close()
        # IDs are stored verifiers, never the bearer codes needed to join a workspace.
        return {'workspace_id':workspace,'items':[dict(row) for row in rows],'total':total}

    @app.delete('/api/v1/organization/invitations/{invitation_id}')
    def revoke_invitation(invitation_id: str,request: Request):
        administrator(request)
        if len(invitation_id)!=64 or any(char not in '0123456789abcdef' for char in invitation_id):raise HTTPException(404,'Invitation not found')
        c=connect()
        try:
            with c:
                # Serialize with acceptance so a successful revocation cannot also grant membership.
                c.execute('BEGIN IMMEDIATE')
                row=c.execute('SELECT accepted,expires FROM invitations WHERE token=? AND workspace_id=?',(invitation_id,request.state.user['workspace_id'])).fetchone()
                if not row:raise HTTPException(404,'Invitation not found')
                if row['accepted'] or row['expires']<=time.time():raise HTTPException(409,'This invitation is already used or expired. Refresh the invitation list. Existing members keep their access.')
                c.execute('DELETE FROM invitations WHERE token=? AND workspace_id=?',(invitation_id,request.state.user['workspace_id']))
        finally:c.close()
        return {'ok':True}

    @app.post('/api/v1/auth/accept-invitation')
    def accept(body: Accept,request: Request):
        c=connect()
        try:
            with c:
                c.execute('BEGIN IMMEDIATE')
                hashed=hashlib.sha256(body.token.encode()).hexdigest()
                invitation=c.execute('SELECT * FROM invitations WHERE token=? AND expires>? AND accepted=0',(hashed,time.time())).fetchone()
                if not invitation or invitation['email']!=request.state.user['email']: raise HTTPException(400,'Invitation is expired, used, or belongs to a different email')
                c.execute('INSERT OR IGNORE INTO memberships VALUES(?,?,?)',(request.state.user['id'],invitation['workspace_id'],invitation['role']))
                c.execute('UPDATE invitations SET accepted=1 WHERE token=?',(hashed,))
        finally: c.close()
        return {'ok':True}

    @app.delete('/api/v1/organization/members/{user_id}')
    def remove_member(user_id: str,request: Request):
        administrator(request)
        c=connect()
        try:
            with c:
                member=c.execute('SELECT role FROM memberships WHERE user_id=? AND workspace_id=?',(user_id,request.state.user['workspace_id'])).fetchone()
                if not member: raise HTTPException(404,'Member not found')
                if member['role']=='owner' or (member['role']=='admin' and request.state.user['role']!='owner'): raise HTTPException(403,'Only the owner can remove administrators; owners cannot be removed')
                c.execute('DELETE FROM memberships WHERE user_id=? AND workspace_id=?',(user_id,request.state.user['workspace_id']))
                c.execute('UPDATE sessions SET workspace_id=user_id WHERE user_id=? AND workspace_id=?',(user_id,request.state.user['workspace_id']))
        finally: c.close()
        return {'ok':True}

    from apps.api.account_security import install_account_security
    install_account_security(app,connect,digest,limit_identifier)
