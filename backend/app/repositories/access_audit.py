"""Private local audit store, separate from all research records and Firebase."""
import hashlib
import hmac
import json
import sqlite3


class AuditUnavailable(Exception):
    def __init__(self, code): self.code=code


FIELDS = ('seq','event_id','started','expires','policy_ref','finished','method','stage','action',
          'actor_ref','role','approved','project_ref','job_ref','run_ref','status')


class AuditRepository:
    def __init__(self, path, key): self.path, self.key = path, key

    def mac(self, row):
        value={name:row[name] for name in FIELDS}
        return hmac.new(self.key,json.dumps(value,sort_keys=True,separators=(',',':')).encode(),hashlib.sha256).hexdigest()

    def verified(self, row):
        try:
            if not isinstance(row['mac'],str) or not hmac.compare_digest(row['mac'],self.mac(row)):
                raise AuditUnavailable('INTEGRITY')
        except (IndexError,KeyError,TypeError,ValueError):
            raise AuditUnavailable('INTEGRITY') from None
        return dict(row)

    def connect(self, write=False):
        folder=self.path.parent; root=folder.parent
        for part in (root,folder,self.path,*[self.path.with_name(self.path.name+suffix) for suffix in ('-wal','-shm','-journal')]):
            if part.is_symlink() or getattr(part,'is_junction',lambda:False)(): raise AuditUnavailable('PATH')
        if not write and not self.path.exists(): return None
        if write: folder.mkdir(parents=True,exist_ok=True,mode=0o700)
        connection=sqlite3.connect(str(self.path) if write else self.path.as_uri()+'?mode=ro',uri=not write,timeout=2)
        connection.row_factory=sqlite3.Row
        try:
            if write:
                connection.execute('PRAGMA secure_delete=ON')
                connection.executescript('''
                  CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                  CREATE TABLE IF NOT EXISTS events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT UNIQUE NOT NULL,
                    started INTEGER NOT NULL, expires INTEGER NOT NULL, policy_ref TEXT NOT NULL,
                    finished INTEGER, method TEXT NOT NULL, stage TEXT NOT NULL, action TEXT NOT NULL,
                    actor_ref TEXT, role TEXT, approved INTEGER, project_ref TEXT, job_ref TEXT, run_ref TEXT,
                    status INTEGER, mac TEXT NOT NULL);
                  CREATE INDEX IF NOT EXISTS audit_actor ON events(actor_ref,seq);
                  CREATE INDEX IF NOT EXISTS audit_expiry ON events(expires);
                ''')
                connection.execute('BEGIN IMMEDIATE')
            metadata=connection.execute("SELECT value FROM metadata WHERE key='key_id'").fetchone()
            key_id=hashlib.sha256(self.key).hexdigest()
            if metadata is None and write:
                connection.execute("INSERT INTO metadata VALUES ('key_id',?)",(key_id,))
                connection.commit()
            elif metadata is None or not isinstance(metadata['value'],str) or not hmac.compare_digest(metadata['value'],key_id):
                raise AuditUnavailable('KEY_MISMATCH')
            elif write: connection.commit()
            return connection
        except BaseException:
            connection.close(); raise

    def reserve(self, event_id, timestamp, expires, policy_ref, method, capacity):
        db=self.connect(True)
        try:
            db.execute('BEGIN IMMEDIATE')
            self.prune_rows(db,timestamp)
            if db.execute('SELECT count(*) FROM events').fetchone()[0]>=capacity: raise AuditUnavailable('CAPACITY')
            row={'event_id':event_id,'started':timestamp,'expires':expires,'policy_ref':policy_ref,'finished':None,
                 'method':method,'stage':'STARTED','action':'PENDING','actor_ref':None,'role':None,'approved':None,
                 'project_ref':None,'job_ref':None,'run_ref':None,'status':None}
            names=list(row)
            result=db.execute(f"INSERT INTO events ({','.join(names)},mac) VALUES ({','.join('?' for _ in names)},'')",tuple(row.values()))
            row['seq']=result.lastrowid
            db.execute('UPDATE events SET mac=? WHERE seq=?',(self.mac(row),row['seq']))
            db.commit()
        finally: db.close()

    def update(self, event_id, changes, stage):
        db=self.connect(True)
        try:
            db.execute('BEGIN IMMEDIATE')
            record=db.execute('SELECT * FROM events WHERE event_id=?',(event_id,)).fetchone()
            if record is None: raise AuditUnavailable('MISSING_START')
            current=self.verified(record)
            if current['stage']!='STARTED': return
            row={**current,**changes,'stage':stage}
            names=list(changes)+['stage','mac']; row['mac']=self.mac(row)
            db.execute(f"UPDATE events SET {','.join(name+'=?' for name in names)} WHERE event_id=?",tuple(row[name] for name in names)+(event_id,))
            db.commit()
        finally: db.close()

    def bind(self, event_id, changes): self.update(event_id,changes,'STARTED')

    def finish(self, event_id, changes): self.update(event_id,changes,'HEADERS')

    def prune(self, timestamp):
        if not self.path.exists(): return 0
        db=self.connect(True)
        try:
            db.execute('BEGIN IMMEDIATE')
            count=self.prune_rows(db,timestamp)
            db.commit()
            return count
        finally: db.close()

    def prune_rows(self, db, timestamp):
        rows=db.execute('SELECT * FROM events WHERE expires<=? ORDER BY seq LIMIT 1000',(timestamp,)).fetchall()
        for row in rows: self.verified(row)
        db.executemany('DELETE FROM events WHERE seq=?',[(row['seq'],) for row in rows])
        return len(rows)

    def page(self, actor, anchor, after, view, limit, timestamp):
        db=self.connect()
        if db is None: return [],0
        try:
            if anchor is None: anchor=db.execute('SELECT coalesce(max(seq),0) FROM events').fetchone()[0]
            clauses=['seq<=?','expires>?']; values=[anchor,timestamp]
            if after: clauses.append('seq<?'); values.append(after)
            if actor: clauses.append('actor_ref=?'); values.append(actor)
            extra={'all':'1','denied':'status IN (401,403,404)','errors':'status>=500','pending':"stage='STARTED'"}[view]
            rows=db.execute('SELECT * FROM events WHERE '+' AND '.join(clauses)+' AND '+extra+' ORDER BY seq DESC LIMIT ?',(*values,limit+1)).fetchall()
            return [self.verified(row) for row in rows],anchor
        finally: db.close()
