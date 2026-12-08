"""Локальные аккаунты, сессии и журнал авторства узла."""
import hashlib
import hmac
import secrets
import sqlite3
import threading
import time
import re


class Auth:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript('''CREATE TABLE IF NOT EXISTS users
            (name TEXT PRIMARY KEY, salt TEXT, password TEXT, role TEXT);
            CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, name TEXT, expires REAL);
            CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, name TEXT, action TEXT, object_id TEXT, at REAL);''')

    def create(self, name, password, role):
        if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_-]{3,40}', name):
            raise ValueError('Логин: 3–40 латинских букв, цифр, _ или -')
        if not isinstance(password, str) or not 10 <= len(password) <= 200 or role not in ('reader','editor','admin'):
            raise ValueError('Пароль: 10–200 символов; роль: reader, editor или admin')
        salt = secrets.token_hex(16)
        digest = hashlib.scrypt(password.encode(), salt=salt.encode(), n=16384, r=8, p=1).hex()
        with self.lock, self.db:
            try:
                self.db.execute('INSERT INTO users VALUES(?,?,?,?)',(name,salt,digest,role))
            except sqlite3.IntegrityError:
                raise ValueError('Логин уже существует') from None

    def login(self, name, password):
        if not isinstance(name,str) or not isinstance(password,str) or len(password)>200:
            return None
        with self.lock:
            row = self.db.execute('SELECT salt,password FROM users WHERE name=?',(name,)).fetchone()
        salt, expected = row or ('invalid', '0'*128)
        actual = hashlib.scrypt(password.encode(),salt=salt.encode(),n=16384,r=8,p=1).hex()
        if not hmac.compare_digest(actual,expected) or not row:
            return None
        token = secrets.token_urlsafe(32)
        with self.lock, self.db:
            self.db.execute('DELETE FROM sessions WHERE expires<?',(time.time(),))
            self.db.execute('INSERT INTO sessions VALUES(?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),name,time.time()+28800))
        return token

    def user(self, token):
        with self.lock:
            row = self.db.execute('SELECT u.name,u.role FROM sessions s JOIN users u ON u.name=s.name WHERE s.token=? AND s.expires>?',
                (hashlib.sha256(token.encode()).hexdigest(),time.time())).fetchone()
        return dict(zip(('name','role'),row)) if row else None

    def logout(self, token):
        with self.lock, self.db:
            self.db.execute('DELETE FROM sessions WHERE token=?',(hashlib.sha256(token.encode()).hexdigest(),))

    def record(self, user, action, key):
        with self.lock, self.db:
            self.db.execute('INSERT INTO audit(name,action,object_id,at) VALUES(?,?,?,?)',(user,action,key,time.time()))

    def history(self):
        with self.lock:
            return [dict(zip(('author','action','id','at'),r)) for r in self.db.execute('SELECT name,action,object_id,at FROM audit ORDER BY id DESC LIMIT 100')]


if __name__ == '__main__':
    import argparse
    import getpass
    parser = argparse.ArgumentParser(description='Создать локального администратора узла')
    parser.add_argument('database')
    parser.add_argument('username')
    args = parser.parse_args()
    password = getpass.getpass('Пароль (не менее 10 символов): ')
    if password != getpass.getpass('Повторите пароль: '):
        parser.error('Пароли не совпадают')
    Auth(args.database).create(args.username,password,'admin')
    print('Администратор создан')
