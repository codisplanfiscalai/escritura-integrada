"""Administration of local company files and an isolated workspace directory."""
import os
import shutil
from urllib.parse import quote

from fastapi import APIRouter, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from .core import DomainError, audit
from .file_store import CATEGORIES, read_file
from .object_store import configured as minio_configured

ROOT = '/api/local-storage-manager'
UPLOAD_LIMIT = 20 * 1024 * 1024


class Entry(BaseModel):
    path: str = Field(max_length=1200)
    name: str = Field(min_length=1, max_length=255)


def component(value):
    if (not value or value in {'.', '..'} or value.startswith('.') or value.endswith((' ', '.'))
            or any(c in '<>:"/\\|?*' or ord(c)<32 for c in value)
            or value.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*[f'{p}{n}' for p in ('COM','LPT') for n in range(1,10)]}):
        raise DomainError('Nome de arquivo ou pasta inválido.', 422, 'local_path')
    return value


def path_from(root, relative):
    if relative:
        parts = [component(part) for part in relative.split('/')]
        target = root
        for part in parts:
            target = target / part
            if target.is_symlink() or (hasattr(target, 'is_junction') and target.is_junction()):
                raise DomainError('Atalho fora do armazenamento gerenciado.', 422, 'local_path')
        return target
    return root


def register(app, db):
    router = APIRouter(prefix=ROOT)

    def available():
        if minio_configured(db) or app.state.demo:
            raise DomainError('Armazenamento local indisponível nesta instalação.', 409, 'local_unavailable')

    def managed_path(relative=''):
        available()
        root = db.data_dir / 'administrative_files'
        if root.is_symlink() or (hasattr(root, 'is_junction') and root.is_junction()):
            raise DomainError('A pasta administrativa não pode ser um atalho.', 422, 'local_path')
        root.mkdir(exist_ok=True, mode=0o700)
        return path_from(root, relative)

    def record(conn, request, action, path):
        audit(conn, None, request.state.session['user']['username'], action, 'local-storage', path or '/')

    @router.get('/documents')
    def documents(company_id: int | None = None, year: int | None = None, category: str = '',
                  offset: int = Query(default=0, ge=0, le=1000000)):
        available()
        filters, values = ['NOT EXISTS (SELECT 1 FROM stored_file_tombstones t WHERE t.file_id=f.id)'], []
        if category and category not in CATEGORIES:
            raise DomainError('Categoria inválida.', 422, 'local_category')
        for column, value in [('company_id', company_id), ('year', year), ('category', category)]:
            if value:
                filters.append(f'f.{column}=?')
                values.append(value)
        with db.read() as conn:
            rows = conn.execute('''SELECT f.id,f.company_id,c.name AS company,f.year,f.category,
                                          f.filename,f.created_at,length(f.content) AS bytes
                                     FROM stored_files f JOIN companies c ON c.id=f.company_id
                                    WHERE ''' + ' AND '.join(filters) + ' ORDER BY f.id DESC LIMIT 51 OFFSET ?',
                                (*values, offset)).fetchall()
        return {'items': [dict(row) for row in rows[:50]], 'more': len(rows)>50}

    @router.get('/document')
    def download_document(company_id: int, id: int):
        available()
        with db.read() as conn:
            row = read_file(conn, company_id, id)
        return Response(row['content'], media_type='application/octet-stream', headers={
            'Cache-Control':'no-store', 'Content-Disposition':"attachment; filename*=UTF-8''"+quote(row['filename'],safe='')})

    @router.get('/files')
    def files(path: str = Query(default='', max_length=1200)):
        folder = managed_path(path)
        if not folder.is_dir():
            raise DomainError('Pasta não encontrada.', 404, 'local_path')
        items = []
        for item in folder.iterdir():
            try:
                component(item.name)
                if item.is_symlink() or (hasattr(item, 'is_junction') and item.is_junction()):
                    continue
                if not (item.is_file() or item.is_dir()):
                    continue
                info = item.stat()
                items.append({'name':item.name,'directory':item.is_dir(),'bytes':info.st_size,'modified':info.st_mtime})
            except (OSError, DomainError):
                continue
        return {'items':sorted(items,key=lambda item:(not item['directory'],item['name'].casefold())), 'path':path}

    @router.get('/file')
    def download_file(path: str = Query(min_length=1, max_length=1200)):
        file = managed_path(path)
        if not file.is_file():
            raise DomainError('Arquivo não encontrado.', 404, 'local_path')
        return FileResponse(file,filename=file.name,media_type='application/octet-stream',headers={'Cache-Control':'no-store'})

    @router.post('/folder')
    def create_folder(request: Request, entry: Entry):
        name = component(entry.name)
        target = managed_path('/'.join(filter(None,(entry.path,name))))
        with db.transaction() as conn:
            try:
                target.mkdir(mode=0o700)
            except OSError:
                raise DomainError('A pasta já existe ou o destino está indisponível.',409,'local_path') from None
            record(conn,request,'mkdir', '/'.join(filter(None,(entry.path,name))))
        return {'name':name}

    @router.post('/file')
    def upload_file(request: Request, file: UploadFile, path: str = Form(default='', max_length=1200)):
        name = component(file.filename or '')
        target = managed_path('/'.join(filter(None,(path,name))))
        if file.size is None or file.size > UPLOAD_LIMIT:
            raise DomainError('Selecione um arquivo de até 20 MiB.',413,'local_size')
        with db.transaction() as conn:
            try:
                flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
                handle = os.open(target, flags, 0o600)
            except OSError:
                raise DomainError('Já existe uma entrada com esse nome ou o destino está indisponível.',409,'local_path') from None
            try:
                with os.fdopen(handle,'wb') as output:
                    shutil.copyfileobj(file.file,output,1024*1024)
            except BaseException:
                target.unlink(missing_ok=True)
                raise
            record(conn,request,'upload','/'.join(filter(None,(path,name))))
        return {'name':name}

    @router.delete('/file')
    def delete_file(request: Request, path: str = Query(min_length=1, max_length=1200)):
        target = managed_path(path)
        with db.transaction() as conn:
            try:
                if target.is_dir():
                    target.rmdir()
                elif target.is_file():
                    target.unlink()
                else:
                    raise FileNotFoundError()
            except OSError:
                raise DomainError('Entrada ausente ou pasta ainda contém arquivos.',409,'local_path') from None
            record(conn,request,'delete',path)
        return {'deleted':True}

    app.include_router(router)
