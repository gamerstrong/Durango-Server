"""python3 extract.py LOG_FILE > samples.jsonl  (one plain job log per invocation)"""
import base64,json,re,sys,zlib
records={}
for line in open(sys.argv[1]):
    m=re.search(r'\bCAP6 (\d+) (\d+) ([a-zA-Z0-9+/=]+)',line)
    if m:
        n,i,b=m.groups()
        assert int(i)*4000==len(records.setdefault(n,'')), 'incomplete chunks'
        records[n]+=b
for n,b in records.items():
    row=json.loads(zlib.decompress(base64.b64decode(b)))
    assert int(n)==row['n']
    print(json.dumps(row,separators=(',',':')))
