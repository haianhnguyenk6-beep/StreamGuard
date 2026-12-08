"""Local Flask/SQLite web mode, bound to loopback only (no public exposure)."""
from app import app
from waitress import serve

if __name__=='__main__':
    serve(app,host='127.0.0.1',port=5000,threads=4)
