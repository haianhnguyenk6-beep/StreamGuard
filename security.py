"""Password hashing with stdlib PBKDF2-HMAC-SHA256 and constant-time verification."""
import base64
import binascii
import hashlib
import hmac
import secrets

ROUNDS=310_000

def generate_password_hash(password):
    if not isinstance(password,str) or len(password)<10:raise ValueError('Password too short')
    salt=secrets.token_bytes(16)
    value=hashlib.pbkdf2_hmac('sha256',password.encode(),salt,ROUNDS)
    return 'pbkdf2_sha256$%d$%s$%s'%(ROUNDS,base64.urlsafe_b64encode(salt).decode(),base64.urlsafe_b64encode(value).decode())

def check_password_hash(stored,password):
    try:
        method,rounds,salt,digest=stored.split('$')
        if method!='pbkdf2_sha256' or not 100000<=int(rounds)<=1_000_000:return False
        compare=hashlib.pbkdf2_hmac('sha256',password.encode(),base64.urlsafe_b64decode(salt),int(rounds))
        return hmac.compare_digest(compare,base64.urlsafe_b64decode(digest))
    except (ValueError,TypeError,AttributeError,binascii.Error,UnicodeError,OverflowError):return False
