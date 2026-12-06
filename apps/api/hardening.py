import os
from urllib.parse import urlparse
from apps.api.visuals import unicorn_project_id,UNICORN_ORIGINS
from starlette.middleware.trustedhost import TrustedHostMiddleware

def response_headers(path,production):
    headers={'X-Content-Type-Options':'nosniff','X-Frame-Options':'SAMEORIGIN','Referrer-Policy':'same-origin','Permissions-Policy':'camera=(), microphone=(), geolocation=()'}
    if path.startswith('/api/'):headers['Cache-Control']='no-store'
    if production:
        headers['Strict-Transport-Security']='max-age=31536000'
        headers['Content-Security-Policy']="default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; worker-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' blob: data: https://fonts.gstatic.com; img-src 'self' data: blob:; frame-src 'self' blob:; object-src 'self'; connect-src 'self'; base-uri 'self'; frame-ancestors 'self'; form-action 'self'"
        if unicorn_project_id():
            headers['Content-Security-Policy']=headers['Content-Security-Policy'].replace("connect-src 'self'",f"connect-src 'self' {UNICORN_ORIGINS}").replace("img-src 'self' data: blob:",f"img-src 'self' data: blob: {UNICORN_ORIGINS}")
    return headers

def install_hardening(app):
    production=os.environ.get('DOCUPILOT_ENV')=='production'
    if production:
        origins=[v.strip() for v in os.environ.get('ALLOWED_ORIGINS','').split(',') if v.strip()]
        hosts=[v.strip() for v in os.environ.get('ALLOWED_HOSTS','').split(',') if v.strip()]
        if os.environ.get('COOKIE_SECURE')!='1' or not origins or not hosts:
            raise RuntimeError('Production requires COOKIE_SECURE=1, ALLOWED_ORIGINS and ALLOWED_HOSTS')
        if any(urlparse(o).scheme!='https' or not urlparse(o).netloc for o in origins) or '*' in hosts:
            raise RuntimeError('Production requires explicit HTTPS origins and hostnames')
        app.add_middleware(TrustedHostMiddleware,allowed_hosts=hosts)
        if os.environ.get('OBJECT_STORAGE','local')=='s3':
            endpoint=os.environ.get('S3_ENDPOINT_URL','https://s3.amazonaws.com')
            if urlparse(endpoint).scheme!='https' or not os.environ.get('S3_BUCKET'):
                raise RuntimeError('Production S3 storage requires a private bucket and HTTPS endpoint')

    from apps.api.observability import install_observability
    install_observability(app,production)
