import sys, yaml
from minio import Minio
c = yaml.safe_load(open('/ragflow-go/lab-conf/service_conf.yaml'))['minio']
m = Minio(c['host'], access_key=c['user'], secret_key=c['password'], secure=False)
if sys.argv[1] == 'ls':
    for o in m.list_objects(c['bucket'], prefix=sys.argv[2], recursive=True):
        print(o.object_name, o.size)
else:
    sys.stdout.buffer.write(m.get_object(c['bucket'], sys.argv[2]).read())
