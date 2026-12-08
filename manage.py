"""Secure first-run admin creation, seller demo, and offline model training."""
import argparse
import getpass
import os
from storage import init_db,create_user,seed_demo
from ml_engine import train_site_model


def main():
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest='cmd',required=True)
    a=sub.add_parser('create-admin');a.add_argument('--email');a.add_argument('--name',default='Administrator')
    s=sub.add_parser('seed-demo');s.add_argument('--password',help='Prefer interactive prompt rather than CLI history')
    t=sub.add_parser('train-shop-model');t.add_argument('--csv',required=True)
    sub.add_parser('init-db')
    args=p.parse_args()
    if args.cmd=='init-db':init_db();print('Database initialized')
    elif args.cmd=='create-admin':
        email=args.email or input('Admin email: ').strip()
        password=getpass.getpass('Admin password (10+ characters): ')
        if password!=getpass.getpass('Confirm password: '):raise SystemExit('Passwords do not match')
        uid=create_user(email,password,args.name,'admin')
        print('Admin created. ID:',uid)
    elif args.cmd=='seed-demo':
        pw=args.password or getpass.getpass('Demo seller password (10+ characters): ')
        os.environ['STREAMGUARD_DEMO_SELLER_PASSWORD']=pw
        print('Sample catalog created' if seed_demo() else 'Sample catalog already exists')
    elif args.cmd=='train-shop-model':print(train_site_model(args.csv))

if __name__=='__main__':main()
