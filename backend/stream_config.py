import os
import psycopg
from psycopg.rows import dict_row

def profile():
    name = os.getenv('RETAIL_STREAM_ENV','development')
    if name not in ('development','testing','production'):
        raise ValueError('Unknown stream environment')
    if os.getenv('APP_ENV')=='production' and name!='production':
        raise ValueError('Production stream profile required')
    return name

def db(role, **options):
    dsn=os.environ['RETAIL_STREAM_'+role.upper()+'_DSN']
    config=psycopg.conninfo.conninfo_to_dict(dsn)
    if role=='reader' and '-pooler.' in config.get('host','').lower():
        raise ValueError('LISTEN requires a direct session endpoint')
    if profile()=='testing' and (config.get('host')!='127.0.0.1' or config.get('dbname')!='retail_stream_test'
                                 or config.get('port')!='55432' or 'hostaddr' in config or 'service' in config):
        raise ValueError('Local test database required')
    if config.get('host') not in ('127.0.0.1','localhost') and config.get('sslmode')!='verify-full':
        raise ValueError('Remote stream connections require verified TLS')
    return psycopg.connect(dsn, connect_timeout=5, row_factory=dict_row,
                           options='-c timezone=UTC -c statement_timeout=15000 -c search_path=pg_catalog,retail_stream',**options)

def prefix():
    if profile()=='development' and os.getenv('APP_ENV')=='test' and os.getenv('AUDIT_STREAM')=='true':
        return 'test.studio.'
    return 'test.' if profile()=='testing' else ''

def kafka():
    options={'bootstrap.servers':os.getenv('RETAIL_KAFKA_BROKERS','127.0.0.1:9092'),'log_level':0}
    if profile()=='production':
        options.update({'security.protocol':'SSL','ssl.ca.location':os.environ['RETAIL_KAFKA_CA'],
                        'ssl.certificate.location':os.environ['RETAIL_KAFKA_CERT'],
                        'ssl.key.location':os.environ['RETAIL_KAFKA_KEY']})
    return options
