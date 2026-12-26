#!/usr/bin/env python3
"""Conservative, read-only diff of two small inline OpenAPI JSON contracts."""
from __future__ import annotations
import argparse, json, math, re, sys
from pathlib import Path
MAX_BYTES=2*1024*1024
METHODS=set("get put post delete options head patch trace".split())
MISSING=object()
class ContractError(Exception): pass
def require(condition, message):
    if not condition: raise ContractError(message)
def pairs(items):
    out={}
    for k,v in items:
        require(k not in out,"duplicate JSON member")
        out[k]=v
    return out
def constant(_): raise ContractError("nonfinite JSON number")
def floatval(s):
    v=float(s)
    require(math.isfinite(v),"nonfinite JSON number")
    return v
def obj(value, label):
    require(isinstance(value,dict),label+" must be an object")
    return value
def array(value,label):
    require(isinstance(value,list),label+" must be an array")
    return value
def boolfield(d,key):
    v=d.get(key,False);require(isinstance(v,bool),key+" must be boolean");return v
def strings(v,label):
    a=array(v,label);require(all(isinstance(x,str) for x in a),label+" must contain strings")
    require(len(set(a))==len(a),label+" contains duplicates");return set(a)
def canonical(v):
    return json.dumps(v,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False)
def enum_values(s):
    if "enum" not in s:return None
    a=array(s["enum"],"schema enum")
    out={canonical(v) for v in a}; require(len(out)==len(a) and bool(a),"enum must be nonempty and unique")
    return out
def ensure_schema(s):
    # Boolean schemas, refs and composition are outside this comparison.
    s=obj(s,"schema")
    if "required" in s:strings(s["required"],"schema required")
    enum_values(s)
    for name,sub in obj(s.get("properties",{}),"schema properties").items():ensure_schema(sub)
    if "items" in s and isinstance(s["items"],dict):ensure_schema(s["items"])
    return s
def check_refs(node):
    if isinstance(node,dict):
        require(not any(k in node for k in ("$ref","$dynamicRef","$recursiveRef")),"references unsupported; supply inline contracts")
        for v in node.values():check_refs(v)
    elif isinstance(node,list):
        for v in node:check_refs(v)
def read(path):
    require(path.is_file() and not path.is_symlink(),"input must be a regular nonsymlink file")
    require(path.stat().st_size<=MAX_BYTES,"input exceeds 2 MiB limit")
    with path.open("r",encoding="utf-8-sig") as f: d=json.load(f,object_pairs_hook=pairs,parse_constant=constant,parse_float=floatval)
    d=obj(d,"document")
    v=d.get("openapi")
    require(isinstance(v,str) and bool(re.fullmatch(r"3\.[01]\.\d+",v)),"OpenAPI 3.0.x or 3.1.x JSON required")
    check_refs(d)
    return d
def params(x):
    result={}
    for p in array(x,"parameters"):
        p=obj(p,"parameter"); n=p.get("name"); loc=p.get("in")
        require(isinstance(n,str) and bool(n) and loc in ("path","query","header","cookie"),"invalid parameter name or location")
        # HTTP header field names are case-insensitive.
        k=(loc,n.lower() if loc=="header" else n)
        require(k not in result,"duplicate parameter")
        required=boolfield(p,"required")
        require(loc!="path" or required,"path parameter must be required")
        if "schema" in p:ensure_schema(p["schema"])
        if "content" in p:content(p)
        result[k]=p
    return result
def content(x):
    c=obj(x.get("content",{}),"content")
    for m,v in c.items():
        require(bool(m),"empty media type")
        v=obj(v,"media entry")
        if "schema" in v:ensure_schema(v["schema"])
    return c
def operations(d):
    result={}
    for path,pi in obj(d.get("paths"),"paths").items():
        require(path.startswith("/"),"invalid path key")
        pi=obj(pi,"path item")
        pathparams=params(pi.get("parameters",[]))
        for method,op in pi.items():
            if method not in METHODS:continue
            op=obj(op,"operation")
            effective={**pathparams,**params(op.get("parameters",[]))}
            body=op.get("requestBody")
            if body is not None:
                body=obj(body,"requestBody"); boolfield(body,"required"); content(body)
            responses=obj(op.get("responses"),"responses")
            require(bool(responses),"responses must not be empty")
            for status,r in responses.items():
                require(status=="default" or re.fullmatch(r"[1-5](?:[0-9]{2}|XX)",status),"invalid response status")
                content(obj(r,"response"))
            result[(path,method)]=(op,effective,body,responses)
    return result
class Diff:
    def __init__(self):self.findings=[]
    def add(self,severity,code,operation,location):
        self.findings.append(dict(severity=severity,code=code,operation=operation,location=location))
    def schema(self,a,b,op,loc,direction):
        if a is MISSING or b is MISSING:
            if a is not b:self.add("review","schema_presence_changed",op,loc)
            return
        a=ensure_schema(a);b=ensure_schema(b)
        oldtype=a.get("type");newtype=b.get("type")
        if oldtype != newtype:
            self.add("breaking-candidate" if direction=="input" and isinstance(oldtype,str) and isinstance(newtype,str) and {oldtype,newtype}!={"integer","number"} else "review","schema_type_changed",op,loc)
        ae=enum_values(a);be=enum_values(b)
        if ae!=be:
            if direction=="input" and be is not None and (ae is None or ae-be):
                self.add("breaking-candidate","input_enum_narrowed_or_restricted",op,loc)
            elif direction=="output" and (ae is not None and (be is None or be-ae)):
                self.add("review","output_enum_widened_or_unrestricted",op,loc)
            else:self.add("review","schema_enum_changed",op,loc)
        ap=obj(a.get("properties",{}),"schema properties");bp=obj(b.get("properties",{}),"schema properties")
        ar=strings(a.get("required",[]),"schema required");br=strings(b.get("required",[]),"schema required")
        if direction=="input":
            for p in sorted(br-ar):self.add("breaking-candidate","required_input_property_added",op,loc+"/properties/"+p)
        else:
            for p in sorted(ar-br):self.add("review","required_output_property_no_longer_guaranteed",op,loc+"/properties/"+p)
        for p in sorted(ap.keys()-bp.keys()):
            self.add("breaking-candidate" if direction=="output" and p in ar else "review","schema_property_removed",op,loc+"/properties/"+p)
        for p in sorted(ap.keys()&bp.keys()):self.schema(ap[p],bp[p],op,loc+"/properties/"+p,direction)
        if ap.keys()!=bp.keys() and bp.keys()-ap.keys()-br:self.add("review","schema_properties_added",op,loc)
        if "items" in a or "items" in b:
            ia=a.get("items",MISSING);ib=b.get("items",MISSING)
            if isinstance(ia,dict) and isinstance(ib,dict):self.schema(ia,ib,op,loc+"/items",direction)
            elif ia != ib:self.add("review","items_schema_changed",op,loc)
        excluded={"type","enum","properties","required","items","description","title","example","examples"}
        if {k:v for k,v in a.items() if k not in excluded}!={k:v for k,v in b.items() if k not in excluded}:
            self.add("review","other_schema_keywords_changed",op,loc)
    def media(self,a,b,op,loc,direction):
        ac=content(a);bc=content(b)
        for m in sorted(ac.keys()-bc.keys()):self.add("breaking-candidate","media_type_removed",op,loc+"/"+m)
        for m in sorted(ac.keys()&bc.keys()):
            self.schema(ac[m].get("schema",MISSING),bc[m].get("schema",MISSING),op,loc+"/"+m,direction)
            if {k:v for k,v in ac[m].items() if k not in ("schema","example","examples")}!={k:v for k,v in bc[m].items() if k not in ("schema","example","examples")}:
                self.add("review","other_media_fields_changed",op,loc+"/"+m)
        if bc.keys()-ac.keys():self.add("review","media_type_added",op,loc)
    def run(self,old,new):
        ao=operations(old);bo=operations(new)
        for p,m in sorted(ao.keys()-bo.keys()):self.add("breaking-candidate","operation_removed",m.upper()+" "+p,"operation")
        for p,m in sorted(ao.keys()&bo.keys()):
            op=m.upper()+" "+p
            a,ap,ab,ar=ao[(p,m)];b,bp,bb,br=bo[(p,m)]
            for k in sorted(bp.keys()-ap.keys()):
                if boolfield(bp[k],"required"):self.add("breaking-candidate","required_parameter_added",op,"parameter/"+"/".join(k))
            for k in sorted(ap.keys()-bp.keys()):self.add("review","parameter_removed",op,"parameter/"+"/".join(k))
            for k in sorted(ap.keys()&bp.keys()):
                pa,pb=ap[k],bp[k];loc="parameter/"+"/".join(k)
                if not boolfield(pa,"required") and boolfield(pb,"required"):self.add("breaking-candidate","parameter_became_required",op,loc)
                self.schema(pa.get("schema",MISSING),pb.get("schema",MISSING),op,loc,"input")
                if "content" in pa or "content" in pb:self.media(pa,pb,op,loc,"input")
                excluded={"name","in","description","required","schema","content","example","examples"}
                if {k:v for k,v in pa.items() if k not in excluded}!={k:v for k,v in pb.items() if k not in excluded}:self.add("review","parameter_other_fields_changed",op,loc)
            if bb is not None and boolfield(bb,"required") and (ab is None or not boolfield(ab,"required")):
                self.add("breaking-candidate","request_body_became_required",op,"requestBody")
            if ab is not None and bb is None:self.add("review","request_body_removed",op,"requestBody")
            if ab is not None and bb is not None:self.media(ab,bb,op,"requestBody","input")
            for s in sorted(ar.keys()-br.keys()):self.add("breaking-candidate","response_status_removed",op,"responses/"+s)
            for s in sorted(br.keys()-ar.keys()):self.add("review","response_status_added",op,"responses/"+s)
            for s in sorted(ar.keys()&br.keys()):
                self.media(ar[s],br[s],op,"responses/"+s,"output")
                if {k:v for k,v in ar[s].items() if k not in ("content","description")}!={k:v for k,v in br[s].items() if k not in ("content","description")}:self.add("review","response_other_fields_changed",op,"responses/"+s)
            excluded={"parameters","requestBody","responses","summary","description","tags","externalDocs"}
            if {k:v for k,v in a.items() if k not in excluded}!={k:v for k,v in b.items() if k not in excluded}:self.add("review","operation_other_fields_changed",op,"operation")
        if old.get("openapi")!=new.get("openapi"):self.add("review","openapi_version_changed","document","openapi")
        for k in sorted((set(old)|set(new))-{"openapi","paths","info","tags","externalDocs"}):
            if old.get(k,MISSING)!=new.get(k,MISSING):self.add("review","document_other_field_changed","document",k)
        self.findings.sort(key=lambda f:(f["severity"],f["operation"],f["location"],f["code"]))
        n=sum(f["severity"]=="breaking-candidate" for f in self.findings)
        return {"scope":"limited-inline-openapi-screening","compatibility_proven":False,"baseline_operations":len(ao),"candidate_operations":len(bo),"added_operations":len(bo.keys()-ao.keys()),"breaking_candidates":n,"review_findings":len(self.findings)-n,"findings":self.findings}
def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("baseline",type=Path);p.add_argument("candidate",type=Path);p.add_argument("--output",type=Path)
    a=p.parse_args(argv)
    try:
        result=Diff().run(read(a.baseline),read(a.candidate))
        payload=json.dumps(result,indent=2,sort_keys=True,ensure_ascii=True)+"\n"
        if a.output:
            with a.output.open("x",encoding="utf-8",newline="\n") as f:f.write(payload)
        else:sys.stdout.write(payload)
        return 1 if result["breaking_candidates"] else 3 if result["review_findings"] else 0
    except ContractError as e:print("Cannot compare: "+str(e),file=sys.stderr)
    except (OSError,ValueError,TypeError,RecursionError,KeyError,OverflowError):
        print("Cannot compare: invalid, malformed or unreadable input/output",file=sys.stderr)
    return 2
if __name__=="__main__":sys.exit(main())
