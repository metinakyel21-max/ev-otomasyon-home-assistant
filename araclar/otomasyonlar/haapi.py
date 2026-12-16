import json,urllib.request,urllib.error
TOK=open(r".ha_token").read().strip()
B="http://192.168.1.10/api"
def api(path,data=None,method=None,timeout=60):
    req=urllib.request.Request(B+path,data=None if data is None else json.dumps(data).encode(),headers={"Authorization":"Bearer "+TOK,"Content-Type":"application/json"},method=method or ("POST" if data is not None else "GET"))
    try:
        with urllib.request.urlopen(req,timeout=timeout) as r: raw=r.read()
    except urllib.error.HTTPError as e: raw=e.read()
    try: return json.loads(raw)
    except Exception: return raw.decode(errors="replace")
def defaults(form):
    d={}
    for f in form.get("data_schema",[]):
        if "default" in f: d[f["name"]]=f["default"]
        elif isinstance(f.get("description"),dict) and "suggested_value" in f["description"]: d[f["name"]]=f["description"]["suggested_value"]
    return d
def set_opts(entry_id,**chg):
    r=api("/config/config_entries/options/flow",{"handler":entry_id})
    fid=r.get("flow_id")
    if not fid: return {"err":"open",**{k:v for k,v in r.items() if k!="data_schema"}}
    d=defaults(r); d.update(chg)
    r2=api(f"/config/config_entries/options/flow/{fid}",d,timeout=120)
    n=0
    while isinstance(r2,dict) and r2.get("type")=="form" and not r2.get("errors") and n<4:
        n+=1; r2=api(f"/config/config_entries/options/flow/{fid}",defaults(r2),timeout=120)
    if isinstance(r2,dict) and r2.get("type")=="form":
        api(f"/config/config_entries/options/flow/{fid}",method="DELETE")
    return {k:v for k,v in (r2 if isinstance(r2,dict) else {"raw":r2}).items() if k in("type","errors","step_id","raw","reason","description_placeholders")}
